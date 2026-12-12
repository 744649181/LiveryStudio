"""Single-file Windows recycle operation. Never fall back to a permanent delete."""
import ctypes as c
import os
from pathlib import Path
from uuid import UUID

from studio_preferences import tr


def recycle_file(path: Path) -> None:
    if (os.name != "nt" or c.sizeof(c.c_void_p) != 8 or not path.is_absolute()
            or not path.is_file() or path.resolve() != path
            or c.windll.kernel32.GetDriveTypeW(path.anchor) != 3):  # DRIVE_FIXED
        raise ValueError(tr("仅支持本机固定磁盘上的普通文件。", "Only files on local fixed drives can be recycled."))
    shell = c.oledll.shell32
    ole = c.oledll.ole32
    ptr = c.c_void_p
    operation, item = ptr(), ptr()
    aborted = c.c_int()
    recycled = False

    # IFileOperationProgressSink. PreDeleteItem must veto a non-recyclable item.
    unknown = UUID("00000000-0000-0000-c000-000000000046").bytes_le
    progress = UUID("04b0f1a7-9490-44bc-96e1-4296a31252e2").bytes_le

    @c.WINFUNCTYPE(c.c_long, ptr, ptr, c.POINTER(ptr))
    def query(this, iid, result):
        if c.string_at(iid, 16) not in (unknown, progress):
            result[0] = None
            return -2147467262  # E_NOINTERFACE
        result[0] = this
        return 0

    @c.WINFUNCTYPE(c.c_long, ptr, c.c_uint, ptr)
    def pre_delete(this, flags, source):
        return 0 if flags & 0x80 else -2147467260  # TSF_DELETE_RECYCLE_IF_POSSIBLE or E_ABORT

    @c.WINFUNCTYPE(c.c_long, ptr, c.c_uint, ptr, c.c_long, ptr)
    def post_delete(this, flags, source, result, destination):
        nonlocal recycled
        recycled = result >= 0 and bool(destination)
        return 0

    # Win64 uses one calling convention. The synchronous operation owns these
    # callbacks until both COM objects have been released.
    noop = c.WINFUNCTYPE(c.c_long)(lambda: 0)
    retain = c.WINFUNCTYPE(c.c_long)(lambda: 1)
    methods = [query, retain, retain, *([noop] * 8), pre_delete, post_delete, *([noop] * 6)]
    table = (ptr * len(methods))(*(c.cast(method, ptr) for method in methods))
    sink = ptr(c.addressof(table))
    release = c.WINFUNCTYPE(c.c_ulong)(2, "Release")
    try:
        ole.CoInitializeEx(None, 2)  # COINIT_APARTMENTTHREADED
        try:
            ole.CoCreateInstance(UUID("3ad05575-8857-4850-9277-11b85bdb8e09").bytes_le, None, 1,
                                 UUID("947aab5f-0a5c-4c13-b4d6-4bf7836fc9f8").bytes_le, c.byref(operation))
            shell.SHCreateItemFromParsingName(str(path), None, UUID("43826d1e-e718-42ee-bc55-a1e261c37bfe").bytes_le,
                                              c.byref(item))
            # Recycle on delete, no associated files, abort on error, no automatic Yes.
            flags = 0x00080000 | 0x2000 | 0x00100000 | 0x400 | 0x40 | 0x4
            c.WINFUNCTYPE(c.HRESULT, c.c_uint)(5, "SetOperationFlags")(operation, flags)
            c.WINFUNCTYPE(c.HRESULT, ptr, ptr)(18, "DeleteItem")(operation, item, c.byref(sink))
            c.WINFUNCTYPE(c.HRESULT)(21, "PerformOperations")(operation)
            c.WINFUNCTYPE(c.HRESULT, ptr)(22, "GetAnyOperationsAborted")(operation, c.byref(aborted))
        finally:
            if item:
                release(item)
            if operation:
                release(operation)
            ole.CoUninitialize()
    except OSError as exc:
        raise ValueError(tr("回收站不可用或操作已取消。", "Recycle Bin unavailable or operation cancelled.")) from exc
    if aborted.value or not recycled or path.exists():
        raise ValueError(tr("未确认文件已回收，请检查原目录和回收站。", "Check the original folder and Recycle Bin."))
