"""Authenticated JSON for same-user livery windows. Only Tk's poll calls the handler."""
import concurrent.futures
import hashlib
import hmac
import json
import os
from pathlib import Path
import queue
import re
import secrets
import socket
import socketserver
import tempfile
import threading
import time
import uuid


LIMIT = 8 * 1024 * 1024
TIMEOUT = 15


def _directory():
    override = os.environ.get("LIVERY_STUDIO_SESSION_DIR")
    return Path(override) if override else Path(os.getenv("LOCALAPPDATA") or Path.home()) / "LiveryStudio/sessions"


def _record(session_id):
    if not isinstance(session_id, str) or not re.fullmatch(r"[0-9a-f]{32}", session_id):
        raise ValueError("请选择 list_sessions 返回的确切 session_id")
    return _directory() / (session_id + ".json")


def _line(stream):
    data = stream.readline(LIMIT + 1)
    if not data.endswith(b"\n") or len(data) > LIMIT:
        raise ValueError("会话消息不完整或过大")
    return data[:-1]


def _json(value):
    data = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    if len(data) + 66 > LIMIT:
        raise ValueError("会话消息过大")
    return data


def _mac(key, data):
    return hmac.new(key, data, hashlib.sha256).hexdigest().encode("ascii")


def _exchange(record, action, params, timeout):
    key = bytes.fromhex(record["key"])
    expires = time.time() + timeout
    body = _json({"action": action, "params": params, "expires": expires})
    # The registry supplies only the port. The caller never connects to a remote address.
    with socket.create_connection(("127.0.0.1", record["port"]), timeout=timeout) as sock, sock.makefile("rb") as stream:
        nonce, proof = _line(stream).split(b" ", 1)
        if len(nonce) != 32 or not hmac.compare_digest(proof, _mac(key, b"server:" + nonce)):
            raise PermissionError("会话身份验证失败")
        sock.sendall(_mac(key, b"client:" + nonce + body) + b" " + body + b"\n")
        sock.settimeout(max(0.01, expires - time.time()))
        response = json.loads(_line(stream))
    if not response["ok"]:
        if response.get("expired"):
            raise TimeoutError(response["error"])
        raise ValueError(response["error"])
    return response["result"]


def call_session(session_id, action, params, *, timeout=TIMEOUT):
    if not isinstance(action, str) or not action or not isinstance(params, dict):
        raise ValueError("action 须为操作名，params 须为 JSON 对象")
    if not 0 < timeout <= 120:
        raise ValueError("timeout 需大于零且不超过 120 秒")
    record = json.loads(_record(session_id).read_bytes())
    return _exchange(record, action, params, timeout)


def _process_gone(pid):
    if type(pid) is not int or pid < 1:
        raise ValueError("无效的窗口进程 ID")
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return ctypes.get_last_error() == 87  # ERROR_INVALID_PARAMETER: no such PID
        try:
            return kernel.WaitForSingleObject(handle, 0) == 0
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        pass
    return False


def list_sessions():
    sessions = []
    for path in sorted(_directory().glob("*.json")):
        if not re.fullmatch(r"[0-9a-f]{32}", path.stem):
            continue
        try:
            record = json.loads(path.read_bytes())
            if _process_gone(record["pid"]):
                path.unlink(missing_ok=True)
                continue
            _exchange(record, "_ping", {}, .5)
            sessions.append({key: record[key] for key in ("session_id", "pid", "title", "vehicle", "project")})
        except ConnectionRefusedError:
            path.unlink(missing_ok=True)  # The OS released the port after the window process died.
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return sessions


class _Request(socketserver.StreamRequestHandler):
    def handle(self):
        endpoint = self.server.endpoint
        try:
            self.connection.settimeout(2)
            nonce = secrets.token_hex(16).encode("ascii")
            self.wfile.write(nonce + b" " + _mac(endpoint._key, b"server:" + nonce) + b"\n")
            tag, body = _line(self.rfile).split(b" ", 1)
            if not hmac.compare_digest(tag, _mac(endpoint._key, b"client:" + nonce + body)):
                return
            request = json.loads(body)
            action, params = request["action"], request["params"]
            if not isinstance(action, str) or not isinstance(params, dict):
                raise ValueError("无效会话请求")
            remaining = min(request["expires"] - time.time(), 120)
            if remaining <= 0:
                raise TimeoutError("窗口请求已过期")
            if action == "_ping":
                result = {}
            else:
                future = concurrent.futures.Future()
                endpoint._queue.put_nowait((time.monotonic() + remaining, future, action, params))
                try:
                    result = future.result(timeout=remaining)
                except TimeoutError:
                    future.cancel()
                    raise TimeoutError("等待窗口超时，请刷新现场状态再决定是否重试")
            reply = _json({"ok": True, "result": result})
        except Exception as error:
            reply = _json({"ok": False, "error": str(error)[:2048] or type(error).__name__,
                           "expired": isinstance(error, TimeoutError)})
        try:
            self.wfile.write(reply + b"\n")
        except OSError:
            pass


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True

    def process_request(self, request, address):
        if self.slots.acquire(blocking=False):
            super().process_request(request, address)
        else:
            self.shutdown_request(request)

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()


class LiveEndpoint:
    def __init__(self, handler):
        self.session_id = uuid.uuid4().hex
        self._path = _record(self.session_id)
        self._path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._handler = handler
        self._key = secrets.token_bytes(32)
        self._queue = queue.Queue(maxsize=16)
        self._server = _Server(("127.0.0.1", 0), _Request)
        self._server.endpoint = self
        self._server.slots = threading.BoundedSemaphore(16)
        self._info = {"session_id": self.session_id, "key": self._key.hex(), "pid": os.getpid(),
                      "port": self._server.server_address[1], "title": "", "vehicle": "", "project": ""}
        self._closed = False
        threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": .05}, daemon=True).start()
        try:
            self.set_info()
        except Exception:
            self.close()
            raise

    def set_info(self, **fields):
        if self._closed or fields.keys() - {"title", "vehicle", "project"}:
            raise ValueError("无效的窗口注册信息")
        changes = {key: str(value) if value is not None else "" for key, value in fields.items()}
        if fields and all(self._info[key] == value for key, value in changes.items()):
            return
        self._info.update(changes)
        with tempfile.NamedTemporaryFile(dir=self._path.parent, delete=False) as tmp:
            stage = Path(tmp.name)
            tmp.write(_json(self._info))
        try:
            stage.replace(self._path)
        finally:
            stage.unlink(missing_ok=True)

    def poll(self):
        try:
            deadline, future, action, params = self._queue.get_nowait()
        except queue.Empty:
            return
        if time.monotonic() >= deadline:
            future.cancel()
        if not future.set_running_or_notify_cancel():
            return
        try:
            result = self._handler(action, params)
            if not isinstance(result, dict):
                raise ValueError("窗口操作必须返回 JSON 对象")
            future.set_result(result)
        except Exception as error:
            future.set_exception(error)

    def close(self):
        if self._closed:
            return
        self._closed = True
        self._path.unlink(missing_ok=True)
        self._server.shutdown()
        self._server.server_close()
        while not self._queue.empty():
            _, future, _, _ = self._queue.get_nowait()
            future.cancel()
