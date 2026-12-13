"""Local HTTP, binary data and live Agent service for the WebGL2 workbench."""
from __future__ import annotations

import base64
import concurrent.futures
import copy
import gzip
import hashlib
from http import HTTPStatus
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import mimetypes
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any
from urllib.parse import parse_qs, urlparse
import uuid

import numpy as np
from PIL import Image

import agent_regions
from dds_texture import open_texture, save_dds, texture_size
import delivery_v3
from extract_white_model import backend_command, detect_game, is_game
import gpu_baker
import livery_templates
from live_transport import LiveEndpoint
import ops_v3
import parametric_art
import placement_score
import project_v3
import studio_autodesign
import studio_image_gen
import studio_model
from studio_version import VERSION
from projection import CANVAS, ROOT, VIEWS, Model, Vehicle, block_union, camera_axes
from studio_game_actions import prepare_community_skin
from studio_preferences import (
    get_game_path,
    get_language,
    get_language_preference,
    get_personal_assets_dir,
    hidden_personal_assets,
    save_settings,
    set_personal_asset_hidden,
    tr,
)
from studio_recycle import recycle_file

if (ROOT / "work/studio_lib").is_dir() and str(ROOT / "work/studio_lib") not in sys.path:
    sys.path.append(str(ROOT / "work/studio_lib"))
import moderngl as gl


class GPUThreadRunner:
    """Serialize all ModernGL operations onto a single OpenGL-owning thread."""

    def __init__(self) -> None:
        self._tasks: queue.Queue[tuple[Any, concurrent.futures.Future[Any]]] = queue.Queue()
        self._ctx: gl.Context | None = None
        self._thread = threading.Thread(target=self._loop, name="LiveryGPUWorker", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while True:
            fn, fut = self._tasks.get()
            if fn is None:
                break
            try:
                if self._ctx is None:
                    self._ctx = gl.create_standalone_context(require=330)
                    self._ctx.gc_mode = "auto"
                fut.set_result(fn(self._ctx))
            except Exception as exc:
                fut.set_exception(exc)

    def submit(self, fn: Any) -> Any:
        fut: concurrent.futures.Future[Any] = concurrent.futures.Future()
        self._tasks.put((fn, fut))
        return fut.result()


class EngineState:
    """Authoritative runtime session state for one workbench instance."""

    def __init__(self, initial_vehicle: str | None = None, initial_project: str | Path | None = None) -> None:
        self.lock = threading.RLock()
        self.gpu = GPUThreadRunner()
        self.bundle_dir: Path | None = None
        self.project_path: Path | None = None
        self.proof_overlays: dict[str, Image.Image] = {}
        self.parametric_cache: dict[str, bytes] = {}
        self.geometry_gzip_cache: bytes | None = None
        self.blocks_gzip_cache: bytes | None = None

        # Live selection & viewport state synced from Frontend for MCP Agent collaboration
        self.live_scope: Any = ""
        self.live_draft: list[str] | None = None
        self.live_selected_node: str | None = None
        self.live_view: str = "右前斜视"
        self.live_camera: list[float] = []
        self.latest_capture_b64: str | None = None

        # Live Agent proposal state
        self.pending_proposal: dict[str, Any] | None = None
        self.last_proposal: dict[str, Any] | None = None
        self.proposal_records: dict[str, dict[str, Any]] = {}
        self.proposal_requests: dict[str, tuple[str, str]] = {}
        self.model_request_in_flight = False
        self.design_job: dict[str, str] | None = None
        self.design_proof: str | None = None
        self.version = 0

        if initial_project:
            proj, bdir, _ = project_v3.load_project_v3(initial_project)
            self.project = proj
            self.bundle_dir = bdir
            self.project_path = Path(initial_project).resolve()
        else:
            self.project = project_v3.create_empty_v3(initial_vehicle or "plz05", tr("未命名涂装", "Untitled livery"))

        self.model = Model(Vehicle(self.project["vehicle"]))
        self.live_camera = [float(x) for x in self.model.fitted("右前斜视")]

        # Start local LiveEndpoint for Codex / Claude Code MCP discovery
        try:
            self.endpoint: LiveEndpoint | None = LiveEndpoint(self._handle_live_rpc)
            self.session_id = self.endpoint.session_id
            self._sync_endpoint_meta()
            self._poll_thread = threading.Thread(target=self._poll_live_loop, daemon=True)
            self._poll_thread.start()
        except OSError:
            self.endpoint = None
            self.session_id = uuid.uuid4().hex

    def _poll_live_loop(self) -> None:
        import time

        while self.endpoint is not None:
            try:
                with self.lock:
                    self._expire_stale_proposal()
                    self.endpoint.poll()
            except Exception:
                pass
            time.sleep(0.1)

    def _sync_endpoint_meta(self) -> None:
        if self.endpoint is not None:
            title = f"{self.project.get('name', '未命名涂装')} · {self.model.vehicle.name} · 智能涂装工作台 {VERSION}"
            self.endpoint.set_info(
                title=title,
                vehicle=self.model.vehicle.name,
                project=str(self.bundle_dir or self.project_path or ""),
            )

    def revision(self) -> str:
        with self.lock:
            payload = {
                "v": self.version,
                "vehicle": self.project.get("vehicle"),
                "name": self.project.get("name"),
                "bake_res": self.project.get("bake_resolution"),
                "texture_format": self.project.get("texture_format", "tga"),
                "groups": self.project.get("groups"),
                "nodes": self.project.get("nodes"),
                "scope": self.live_draft if self.live_draft is not None else self.live_scope,
            }
            return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()

    def _expire_stale_proposal(self) -> bool:
        if self.pending_proposal and self.pending_proposal["expected_revision"] != self.revision():
            self.pending_proposal.update(status="stale", message="当前工程或选区已变化，旧提议自动失效。")
            self.last_proposal = self.pending_proposal
            self.pending_proposal = None
            self.design_proof = None
            return True
        return False

    def switch_model_and_project(self, project: dict[str, Any], bundle_dir: Path | None = None,
                                 project_path: Path | None = None) -> None:
        with self.lock:
            validated = project_v3.validate_v3(project)
            new_veh = Vehicle(validated["vehicle"])
            if new_veh.config != self.model.vehicle.config:
                self.model = Model(new_veh)
                self.geometry_gzip_cache = None
                self.blocks_gzip_cache = None
            self.project = validated
            self.bundle_dir = bundle_dir
            self.project_path = project_path
            self.live_scope = ""
            self.live_draft = None
            self.live_selected_node = None
            self.live_view = "右前斜视"
            self.latest_capture_b64 = None
            self.proof_overlays.clear()
            self.live_camera = [float(x) for x in self.model.fitted("右前斜视")]
            self.version += 1
            self._expire_stale_proposal()
            self._sync_endpoint_meta()

    def vehicle_metadata(self) -> dict[str, Any]:
        m = self.model
        v = m.vehicle
        part_infos = []
        for slot, part in enumerate(v.parts):
            filename = next(name for name in v.files if Path(name).stem == part)
            w, h = v.size(part)
            has_normal = gpu_baker._find_normal_map_source(v, part) is not None
            part_infos.append({
                "slot": slot,
                "name": part,
                "filename": filename,
                "width": w,
                "height": h,
                "is_replace": part in v.replace_parts,
                "is_tiled_cutout": slot == v.tiled_cutout_slot,
                "has_normal_map": has_normal,
            })
        low = m.xyz.min((0, 1)).tolist()
        high = m.xyz.max((0, 1)).tolist()
        presets = {name: [float(x) for x in m.fitted(name)] for name in VIEWS}
        return {
            "name": v.name,
            "name_en": v.config.get("name_en") or v.name,
            "blk_stem": v.blk.stem,
            "midline": v.midline,
            "community_base": v.config.get("community_base"),
            "face_count": int(len(m.part)),
            "meshes": m.meshes,
            "parts": part_infos,
            "bbox": {"min": low, "max": high},
            "preset_cameras": presets,
        }

    def geometry_gzip(self) -> bytes:
        with self.lock:
            if self.geometry_gzip_cache is None:
                m = self.model
                n_faces = len(m.part)
                # 11 floats per vertex: [x,y,z, nx,ny,nz, u,v, slot, mesh_group, face_id_plus_1]
                buf = np.empty((n_faces, 3, 11), dtype=np.float32)
                buf[:, :, 0:3] = m.xyz
                buf[:, :, 3:6] = m.normal[:, None, :]
                buf[:, :, 6:8] = m.uv
                buf[:, :, 8] = m.part[:, None]
                buf[:, :, 9] = m.group[:, None]
                buf[:, :, 10] = (np.arange(1, n_faces + 1, dtype=np.float32))[:, None]
                self.geometry_gzip_cache = gzip.compress(np.ascontiguousarray(buf).tobytes(), compresslevel=5)
            return self.geometry_gzip_cache

    def blocks_gzip(self) -> bytes:
        with self.lock:
            if self.blocks_gzip_cache is None:
                ids = np.ascontiguousarray(self.model.blocks.ids, dtype=np.int32)
                self.blocks_gzip_cache = gzip.compress(ids.tobytes(), compresslevel=5)
            return self.blocks_gzip_cache

    def _stage_proposal(self, revision, reason, ops, preview, touched, members):
        pid = uuid.uuid4().hex
        rec = {"id": pid, "status": "pending", "reason": reason, "expected_revision": revision,
               "operations": ops, "preview_project": preview, "touched_nodes": touched,
               "highlight_members": members}
        self.proposal_records[pid] = self.pending_proposal = rec
        return rec

    def _check_model_request(self, expected_revision):
        self._expire_stale_proposal()
        revision = self.revision()
        if expected_revision is not None and expected_revision != revision:
            raise ValueError("工程或选区已变化，请重新发送要求。")
        if self.pending_proposal or self.model_request_in_flight:
            raise ValueError("已有提案正在生成或等待确认，请先处理当前提案。")
        return revision

    def request_design(self, body):
        with self.lock:
            revision = self._check_model_request(body.get("expected_revision"))
            if body.get("expected_revision") != revision:
                raise ValueError("请从当前工程发起自主创作。")
            scope = self.live_draft if self.live_draft is not None else self.live_scope
            snapshot = dict(project=copy.deepcopy(self.project), model=self.model, bundle_dir=self.bundle_dir,
                            gpu=self.gpu, scope=copy.deepcopy(scope), view=self.live_view, language=get_language())
            self.design_job = {"id": uuid.uuid4().hex, "phase": "observe"}
            self.model_request_in_flight = True

        def checkpoint(phase):
            with self.lock:
                if self.design_job["phase"] == "cancelled":
                    raise ValueError("已停止自主创作，未应用草稿。")
                if self.revision() != revision or self.pending_proposal:
                    raise ValueError("工程或选区已变化，已停止自主创作。")
                self.design_job["phase"] = phase

        try:
            preview, reason, report, proof = studio_autodesign.design(body, **snapshot, checkpoint=checkpoint)
            with self.lock:
                checkpoint("ready")
                folder = preview["nodes"][-1]
                ops = [{"op": "add_node", "id": n["id"], "kind": n["kind"]} for n in folder["children"]]
                rec = self._stage_proposal(revision, reason, ops, preview, [folder["id"]], [])
                rec["design"] = report
                self.design_proof = proof
                return {"proposal": rec}
        finally:
            with self.lock:
                self.design_job = None
                self.model_request_in_flight = False

    def request_model_proposal(self, prompt: str, expected_revision: str | None) -> dict[str, Any]:
        with self.lock:
            revision = self._check_model_request(expected_revision)
            project = self.project
            view = self.live_view
            if view not in VIEWS:
                direction = camera_axes(*self.live_camera[:2])[2]
                view = max(VIEWS, key=lambda name: np.dot(direction, VIEWS[name]) / np.linalg.norm(VIEWS[name]))
            # Only the metadata needed to design a proposal goes to the chosen provider.
            context = {
                "vehicle": self.model.vehicle.name,
                "view": view,
                "scope": copy.deepcopy(self.live_draft if self.live_draft is not None else self.live_scope),
                "selected_node": self.live_selected_node,
                "groups": list(project["groups"]),
                "layers": [{key: node[key] for key in ("id", "name", "kind")}
                           for node, _, _ in project_v3.iter_nodes(project["nodes"])],
                "assets": [{"id": aid, "name": Path(asset["name"]).name}
                           for aid, asset in project["assets"].items()],
            }
            self.model_request_in_flight = True

        try:
            result = studio_model.generate_proposal(prompt, context)
            with self.lock:
                if self.revision() != revision:
                    raise ValueError("模型回复期间工程或选区已变化，请在当前选区重新生成提案。")
                self._handle_live_rpc("propose_batch", {
                    "expected_revision": revision,
                    "reason": result["summary"],
                    "operations": result["operations"],
                })
                return {"proposal": self.pending_proposal}
        finally:
            with self.lock:
                self.model_request_in_flight = False

    def _handle_live_rpc(self, action: str, params: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self._expire_stale_proposal()
            if action == "state":
                v = self.model.vehicle
                scope = self.live_draft if self.live_draft is not None else self.live_scope
                return {
                    "session_id": self.session_id,
                    "revision": self.revision(),
                    "vehicle_name": v.name,
                    "vehicle": dict(v.config, model=str(v.model), template=str(v.template), blk=str(v.blk)),
                    "scope": scope,
                    "selection": {
                        "draft": self.live_draft,
                        "selected_node": self.live_selected_node,
                        "active_group": self.project.get("active_group"),
                    },
                    "project_v3": self.project,
                    "groups": self.project.get("groups", {}),
                    "project": str(self.bundle_dir or self.project_path or ""),
                    "view": self.live_view,
                    "camera": self.live_camera,
                    "pending": self.pending_proposal,
                    "last_proposal": self.last_proposal,
                }

            if action == "proposal_status":
                pid = params.get("id") or params.get("proposal_id")
                if pid not in self.proposal_records:
                    raise ValueError("找不到该提议记录")
                return self.proposal_records[pid]

            if action == "capture":
                if self.latest_capture_b64:
                    return {"png_base64": self.latest_capture_b64}
                # Render instant GPU proof fallback if frontend hasn't pushed a screenshot yet
                def _snap(ctx: gl.Context) -> str:
                    baker = gpu_baker.GPUBaker(self.model, ctx)
                    with tempfile.TemporaryDirectory() as td:
                        overlays = baker.bake_v3(self.project, Path(td) / "skin", bundle_dir=self.bundle_dir)
                    img = self.model.proof(tuple(self.live_camera) if self.live_camera else "右前斜视", overlays)
                    buf = io.BytesIO()
                    img.save(buf, format="PNG")
                    return base64.b64encode(buf.getvalue()).decode("ascii")

                return {"png_base64": self.gpu.submit(_snap)}

            if action in ("propose", "propose_batch"):
                req_id = params.get("request_id")
                fp = hashlib.sha256(json.dumps(params, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
                if req_id and req_id in self.proposal_requests:
                    prev_fp, prev_pid = self.proposal_requests[req_id]
                    if prev_fp != fp:
                        raise ValueError("此 request_id 已用于不同内容的提议")
                    return self.proposal_records[prev_pid]
                if params.get("expected_revision") != self.revision():
                    raise ValueError("窗口工程或选区已变化，请重新读取 live_selection")
                if self.pending_proposal or self.design_job:
                    raise ValueError("当前窗口已有待确认提议，请等待用户确认或拒绝")

                if action == "propose":
                    # Backward-compatible conversion from 0.3.0 single group + decal proposal into v3 batch ops!
                    gname = str(params.get("name", "")).strip()
                    members = list(block_union(params.get("members", [])))
                    ops: list[dict[str, Any]] = []
                    if gname not in self.project.get("groups", {}):
                        ops.append({"op": "create_group", "name": gname, "members": members})
                    decal = params.get("decal")
                    if decal:
                        ops.append({
                            "op": "add_decal",
                            "group": gname,
                            "asset": decal["asset"],
                            "view": decal.get("view", "右侧"),
                            "width": int(decal.get("width", 200)),
                            "angle": float(decal.get("angle", 0.0)),
                        })
                else:
                    ops = params.get("operations", [])
                    members = []

                # Dry-run validate operations against current project & model before showing banner!
                preview_proj, touched = ops_v3.apply_v3_operations(
                    self.project, ops, self.model, bundle_dir=self.bundle_dir
                )
                rec = self._stage_proposal(params["expected_revision"], str(params.get("reason", "")),
                                           ops, preview_proj, touched, members)
                if req_id:
                    self.proposal_requests[req_id] = (fp, rec["id"])
                return {k: v for k, v in rec.items() if k != "preview_project"}

            raise ValueError(f"未知的实时动作：{action}")


_IMAGE_EXTS = (".png", ".webp", ".jpg", ".jpeg", ".tga", ".bmp", ".dds")


def _list_personal_assets(*, removed: bool = False) -> tuple[str, list[dict[str, Any]]]:
    pdir = get_personal_assets_dir()
    pdir.mkdir(parents=True, exist_ok=True)
    root = pdir.resolve()
    hidden = hidden_personal_assets(root)
    items: list[dict[str, Any]] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in _IMAGE_EXTS:
            continue
        rel = path.relative_to(root).as_posix()
        if (rel in hidden) != removed or path.resolve() != path:
            continue
        parent = path.parent.relative_to(root).as_posix()
        category = "个人素材" if parent in ("", ".") else parent
        stem_lower = path.stem.lower()
        is_tile = path.stem.startswith("底纹") or "tile" in stem_lower or "pattern" in stem_lower
        try:
            w, h = texture_size(path)
        except (OSError, ValueError, Image.DecompressionBombError):
            continue
        items.append({
            "id": f"personal:{rel}",
            "name": path.stem,
            "filename": path.name,
            "category": category,
            "rel_path": rel,
            "path": str(path),
            "is_tile": is_tile,
            "width": w,
            "height": h,
        })
    return str(root), items


def _copy_to_personal_library(src_file: Path, *, category: str = "", preferred_name: str | None = None) -> Path:
    pdir = get_personal_assets_dir().resolve()
    sub = () if category in ("个人素材", "Personal") else Path(category).parts
    dest_dir = pdir.joinpath(*(project_v3.sanitize_filename(part, "") for part in sub))
    if not dest_dir.resolve().is_relative_to(pdir):
        raise ValueError(tr("素材分类路径无效。", "Invalid asset category path."))
    dest_dir.mkdir(parents=True, exist_ok=True)
    raw_name = preferred_name or src_file.name
    suffix = Path(raw_name).suffix or src_file.suffix or ".png"
    if suffix.lower() not in _IMAGE_EXTS:
        raise ValueError(tr("请选择图片文件。", "Choose an image file."))
    if suffix.lower() == ".dds":
        if src_file.suffix.lower() != ".dds":
            raise ValueError(tr("请选择 DDS 贴图。", "Choose a DDS texture."))
        texture_size(src_file)
    clean_name = project_v3.sanitize_filename(Path(raw_name).stem, "asset") + suffix
    dest = dest_dir / clean_name
    if src_file.resolve().is_relative_to(pdir):
        dest = src_file.resolve()
    else:
        stem, suf = dest.stem, dest.suffix
        idx = 0
        while True:
            try:
                with src_file.open("rb") as src, dest.open("xb") as out:
                    shutil.copyfileobj(src, out)
                break
            except FileExistsError:
                idx += 1
                dest = dest_dir / f"{stem}_{idx}{suf}"
    rel = dest.relative_to(pdir).as_posix()
    if rel in hidden_personal_assets(pdir):
        set_personal_asset_hidden(pdir, rel, False)
    return dest


def _personal_asset_target(body: dict[str, Any]) -> tuple[Path, Path]:
    root = get_personal_assets_dir().resolve()
    rel = Path(str(body.get("rel_path") or ""))
    target = root / rel
    if (rel.anchor or ".." in rel.parts or ":" in str(rel) or target.resolve() != target
            or not target.is_file() or target.suffix.lower() not in _IMAGE_EXTS
            or body.get("path", str(target)) != str(target)):
        raise ValueError(tr("素材位置已变更或无效，请刷新素材库。", "Invalid or changed file location. Refresh your library."))
    return root, target


def _import_batch(state, body: dict[str, Any], *, scan: bool) -> dict[str, Any]:
    folder = Path(body["folder"]).expanduser().resolve() if body.get("folder") else None
    if (scan and not folder) or (folder and not folder.is_dir()):
        raise ValueError(tr("请选择有效的图片素材文件夹。", "Choose a valid image folder."))
    if scan:
        paths = sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in _IMAGE_EXTS)
    else:
        paths = [Path(p).expanduser() for p in body.get("paths", [])]
    limit = max(1, int(body.get("batch_size") or len(paths)))
    imported, failures = [], []
    for path in paths[:limit]:
        try:
            if not path.is_file() or path.suffix.lower() not in _IMAGE_EXTS:
                raise ValueError(tr("文件不存在或格式不支持。", "Missing or unsupported image."))
            category = str(body.get("category") or "")
            if folder:
                parent = path.parent.relative_to(folder).as_posix()
                category = folder.name if parent == "." else parent
            aid = project_v3.register_asset_file(
                state.project, path, bundle_dir=state.bundle_dir, copy_to_bundle=state.bundle_dir is not None
            )
            imported.append(state.project["assets"][aid])
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            failures.append({"path": str(path), "reason": str(error)})
            continue
        if body.get("save_to_personal"):
            try:
                _copy_to_personal_library(path, category=category)
            except (OSError, ValueError) as error:
                reason = tr("已导入工程，但收藏失败。", "Imported into the project but not added to the library. ")
                failures.append({"path": str(path), "reason": reason + str(error)})
    if imported:
        state.version += 1
    pdir, pitems = _list_personal_assets()
    return {
        "assets": imported, "count": len(imported), "total": len(paths),
        "remaining": [str(path) for path in paths[limit:]], "failures": failures,
        "project": state.project, "revision": state.revision(),
        "personal_assets_dir": pdir, "personal_assets": pitems,
    }


def _reveal_file(target: Path) -> None:
    """Use the shell item ID so spaces and commas are part of the filename."""
    import ctypes

    ole = ctypes.oledll.ole32
    shell = ctypes.oledll.shell32
    item = ctypes.c_void_p()
    ole.CoInitializeEx(None, 2)
    try:
        shell.SHParseDisplayName(str(target), None, ctypes.byref(item), 0, None)
        shell.SHOpenFolderAndSelectItems(item, 0, None, 0)
    finally:
        ole.CoTaskMemFree(item)
        ole.CoUninitialize()


def _run_native_dialog(kind: str, params: dict[str, Any]) -> str | list[str] | None:
    """Open a native Win32/Tkinter file or directory dialog on a dedicated thread."""
    result: queue.Queue[str | list[str] | None] = queue.Queue()

    def _dialog() -> None:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            init_dir = params.get("initial_dir") or str(ROOT)
            title = params.get("title") or "选择文件"
            if kind == "folder":
                chosen: Any = filedialog.askdirectory(parent=root, title=title, initialdir=init_dir)
                result.put(chosen or None)
            elif kind == "open_many":
                patterns = " ".join("*" + ext for ext in _IMAGE_EXTS)
                ftypes = [(t[0], t[1]) for t in params.get("filetypes", [("图像素材", patterns)])]
                chosen = filedialog.askopenfilenames(parent=root, title=title, initialdir=init_dir, filetypes=ftypes)
                result.put(list(chosen) if chosen else [])
            elif kind == "save":
                ext = params.get("default_ext", ".zip")
                ftypes = [(t[0], t[1]) for t in params.get("filetypes", [("所有文件", "*.*")])]
                chosen = filedialog.asksaveasfilename(
                    parent=root,
                    title=title,
                    initialdir=init_dir,
                    initialfile=params.get("initial_file", ""),
                    defaultextension=ext,
                    filetypes=ftypes,
                )
                result.put(chosen or None)
            else:
                ftypes = [(t[0], t[1]) for t in params.get("filetypes", [("图像与工程", "*.*")])]
                chosen = filedialog.askopenfilename(parent=root, title=title, initialdir=init_dir, filetypes=ftypes)
                result.put(chosen or None)
        finally:
            root.destroy()

    t = threading.Thread(target=_dialog, daemon=True)
    t.start()
    t.join()
    return result.get()


def make_handler(state: EngineState, web_dist: Path | None, desktop=None):
    model_routes = {
        "/api/agent/settings",
        "/api/agent/test",
        "/api/agent/propose",
        "/api/agent/design",
        "/api/agent/design/cancel",
        "/api/image_gen/settings",
        "/api/image_gen/generate",
    }
    local_routes = model_routes | {"/api/live/respond", "/api/asset/export_dds"}

    class WorkbenchHandler(BaseHTTPRequestHandler):
        timeout = 5  # Bound idle browser preconnections when the window closes.

        def log_message(self, format: str, *args: Any) -> None:
            pass  # Keep stdio clean

        def _trusted_studio_request(self) -> bool:
            port = self.server.server_port
            hosts = {f"{name}:{port}" for name in ("127.0.0.1", "localhost", "[::1]")}
            if port == 80:
                hosts.update(("127.0.0.1", "localhost", "[::1]"))
            if self.headers.get("Host", "").lower() not in hosts:
                return False
            origin = self.headers.get("Origin")
            if origin is None:  # Includes native callers and same-origin GET.
                return True
            origins = {f"http://{host}" for host in hosts}
            origins.update(("http://tauri.localhost", "https://tauri.localhost", "tauri://localhost"))
            if not getattr(sys, "frozen", False):
                origins.update(("http://127.0.0.1:5173", "http://localhost:5173"))
            return origin in origins

        def _send_cors(self) -> None:
            if urlparse(self.path).path in local_routes:
                self.send_header("Cache-Control", "no-store")
                self.send_header("Vary", "Origin")
                if self.headers.get("Origin") and self._trusted_studio_request():
                    self.send_header("Access-Control-Allow-Origin", self.headers["Origin"])
            else:
                self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")

        def do_OPTIONS(self) -> None:
            if urlparse(self.path).path in local_routes and not self._trusted_studio_request():
                return self._send_json({"error": "请从本机工作台发起请求。"}, status=403)
            self.send_response(HTTPStatus.NO_CONTENT)
            self._send_cors()
            self.end_headers()

        def _send_json(self, payload: Any, status: int = 200) -> None:
            body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
            self.send_response(status)
            self._send_cors()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self._write_body(body)

        def _send_bytes(self, data: bytes, content_type: str, *, gzipped: bool = False,
                        extra_headers: dict[str, str] | None = None) -> None:
            self.send_response(HTTPStatus.OK)
            self._send_cors()
            self.send_header("Content-Type", content_type)
            if gzipped:
                self.send_header("Content-Encoding", "gzip")
            if urlparse(self.path).path not in local_routes:
                self.send_header("Cache-Control", "no-cache")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self._write_body(data)

        def _write_body(self, data: bytes) -> None:
            self.send_header("Content-Length", str(len(data)))
            try:
                self.end_headers()
                self.wfile.write(data)
            except (ConnectionError, TimeoutError):
                # Closing a window cancels geometry transfers. Do not try to
                # send a second JSON error over the disconnected socket.
                self.close_connection = True

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            return json.loads(raw.decode("utf-8"))

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            route = parsed.path
            query = parse_qs(parsed.query)

            try:
                if route == "/api/agent/design":
                    if not self._trusted_studio_request():
                        return self._send_json({"error": "请从本机工作台查看创作状态。"}, status=403)
                    with state.lock:
                        if "proposal_id" in query:
                            state._expire_stale_proposal()
                            if (not state.pending_proposal or state.pending_proposal["id"] != query["proposal_id"][0]
                                    or not state.design_proof):
                                return self._send_json({"error": "校样已过期。"}, status=404)
                            return self._send_bytes(base64.b64decode(state.design_proof), "image/png")
                        return self._send_json({"job": state.design_job})
                if route == "/api/agent/settings":
                    if not self._trusted_studio_request():
                        return self._send_json({"error": "请从本机工作台读取模型设置。"}, status=403)
                    return self._send_json(studio_model.get_settings())

                if route == "/api/health":
                    return self._send_json({"ok": True, "version": VERSION})

                if route == "/api/bootstrap":
                    if desktop and self._trusted_studio_request():
                        desktop.attach(self.server.server_port)
                    with state.lock:
                        configs = sorted((ROOT / "vehicles").glob("*.json"))
                        configs += sorted((ROOT / "work/white_model_cache/vehicles").glob("*/vehicle.json"))
                        prepared_vehicles = []
                        for cp in configs:
                            try:
                                d = json.loads(cp.read_text(encoding="utf-8"))
                                prepared_vehicles.append({
                                    "name": d.get("name", cp.stem),
                                    "name_en": d.get("name_en") or d.get("name", cp.stem),
                                    "path": str(cp.resolve()),
                                })
                            except Exception:
                                pass
                        personal_dir, personal_assets = _list_personal_assets()
                        return self._send_json({
                            "version": VERSION,
                            "session_id": state.session_id,
                            "revision": state.revision(),
                            "language": get_language(),
                            "language_preference": get_language_preference(),
                            "game_path": str(get_game_path() or detect_game() or ""),
                            "personal_assets_dir": personal_dir,
                            "personal_assets": personal_assets,
                            "fonts": parametric_art.list_available_fonts(),
                            "builtin_elements": parametric_art.list_builtin_elements(),
                            "livery_templates": livery_templates.LIVERY_TEMPLATES,
                            "art_style_presets": studio_image_gen.ART_STYLE_PRESETS,
                            "prepared_vehicles": prepared_vehicles,
                            "bundle_dir": str(state.bundle_dir) if state.bundle_dir else None,
                            "project": state.project,
                            "vehicle_meta": state.vehicle_metadata(),
                            "pending_proposal": (
                                {k: v for k, v in state.pending_proposal.items()}
                                if state.pending_proposal else None
                            ),
                        })

                if route == "/api/model/geometry.bin":
                    accept_gz = "gzip" in (self.headers.get("Accept-Encoding") or "")
                    gz = state.geometry_gzip()
                    raw = gz if accept_gz else gzip.decompress(gz)
                    return self._send_bytes(raw, "application/octet-stream", gzipped=accept_gz)

                if route == "/api/model/blocks.bin":
                    accept_gz = "gzip" in (self.headers.get("Accept-Encoding") or "")
                    gz = state.blocks_gzip()
                    raw = gz if accept_gz else gzip.decompress(gz)
                    return self._send_bytes(raw, "application/octet-stream", gzipped=accept_gz)

                if route.startswith("/api/texture/template/"):
                    slot = int(route.rsplit("/", 1)[-1])
                    with state.lock:
                        v = state.model.vehicle
                        part = v.parts[slot]
                        filename = next(name for name in v.files if Path(name).stem == part)
                        with Image.open(v.template / filename) as img:
                            rgba = img.convert("RGBA")
                            orig_alpha_zero = rgba.getchannel("A").getextrema() == (0, 0)
                            if orig_alpha_zero:
                                rgba.putalpha(255)
                            buf = io.BytesIO()
                            rgba.save(buf, format="PNG")
                    return self._send_bytes(
                        buf.getvalue(),
                        "image/png",
                        extra_headers={"X-Orig-Alpha-Zero": "1" if orig_alpha_zero else "0"},
                    )

                if route.startswith("/api/texture/detail/"):
                    slot = int(route.rsplit("/", 1)[-1])
                    with state.lock:
                        v = state.model.vehicle
                        part = v.parts[slot]
                        filename = next(name for name in v.files if Path(name).stem == part)
                        with Image.open(v.template / filename) as img:
                            ratio = gpu_baker.compute_base_detail_map(img.convert("RGBA"))
                            encoded = np.rint(np.clip(ratio * 128.0, 0.0, 255.0)).astype(np.uint8)
                            buf = io.BytesIO()
                            Image.fromarray(encoded, "L").save(buf, format="PNG")
                    return self._send_bytes(buf.getvalue(), "image/png")

                if route.startswith("/api/texture/normal/"):
                    slot = int(route.rsplit("/", 1)[-1])
                    with state.lock:
                        v = state.model.vehicle
                        part = v.parts[slot]
                        nsrc = gpu_baker._find_normal_map_source(v, part)
                        if nsrc is None:
                            return self._send_json({"error": "no normal map"}, status=404)
                        with open_texture(nsrc[0]) as img:
                            buf = io.BytesIO()
                            img.convert("RGBA").save(buf, format="PNG")
                    return self._send_bytes(buf.getvalue(), "image/png")

                if route.startswith("/api/texture/proof/"):
                    slot = int(route.rsplit("/", 1)[-1])
                    with state.lock:
                        part = state.model.vehicle.parts[slot]
                        if part not in state.proof_overlays:
                            return self._send_json({"error": "proof not ready"}, status=404)
                        buf = io.BytesIO()
                        state.proof_overlays[part].save(buf, format="PNG")
                    return self._send_bytes(buf.getvalue(), "image/png")

                if route.startswith("/api/texture/asset/"):
                    asset_id = route.rsplit("/", 1)[-1]
                    with state.lock:
                        img = project_v3.resolve_asset_image(state.project, asset_id, state.bundle_dir)
                        if query.get("thumb") == ["1"]:
                            img = img.copy()
                            img.thumbnail((144, 144))
                        buf = io.BytesIO()
                        img.save(buf, format="PNG")
                    return self._send_bytes(buf.getvalue(), "image/png")

                if route == "/api/personal_assets":
                    pdir, pitems = _list_personal_assets(removed=query.get("removed") == ["1"])
                    return self._send_json({"dir": pdir, "items": pitems})

                if route == "/api/image_gen/settings":
                    return self._send_json(studio_image_gen.get_image_settings())

                if route == "/api/templates/list":
                    return self._send_json({"templates": livery_templates.LIVERY_TEMPLATES})

                if route == "/api/texture/personal":
                    rel = (query.get("path") or [""])[0]
                    pdir = get_personal_assets_dir().resolve()
                    target = (pdir / rel).resolve()
                    if not target.is_relative_to(pdir) or not target.is_file():
                        return self._send_json({"error": "invalid personal asset path"}, status=403)
                    if target.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                        ctype, _ = mimetypes.guess_type(str(target))
                        return self._send_bytes(target.read_bytes(), ctype or "image/png")
                    with open_texture(target) as img:
                        if query.get("thumb") == ["1"]:
                            img.thumbnail((144, 144))
                        buf = io.BytesIO()
                        img.convert("RGBA").save(buf, format="PNG")
                    return self._send_bytes(buf.getvalue(), "image/png")

                if route == "/api/texture/builtin":
                    rel = (query.get("path") or [""])[0]
                    target = (ROOT / rel).resolve()
                    if not target.is_relative_to((ROOT / "assets").resolve()) or not target.is_file():
                        return self._send_json({"error": "invalid builtin path"}, status=403)
                    return self._send_bytes(target.read_bytes(), "image/png")

                if route.startswith("/api/parametric/image/"):
                    digest = route.rsplit("/", 1)[-1]
                    with state.lock:
                        png = state.parametric_cache.get(digest)
                    if not png:
                        return self._send_json({"error": "not cached"}, status=404)
                    return self._send_bytes(png, "image/png")

                if route == "/api/live/poll":
                    if desktop and self._trusted_studio_request():
                        desktop.last_contact = time.monotonic()
                    with state.lock:
                        state._expire_stale_proposal()
                        return self._send_json({
                            "session_id": state.session_id,
                            "revision": state.revision(),
                            "pending_proposal": state.pending_proposal,
                            "last_proposal": state.last_proposal,
                        })

                # Static Web UI serving when web_dist is available
                if web_dist and web_dist.is_dir():
                    clean_rel = route.lstrip("/") or "index.html"
                    file_path = (web_dist / clean_rel).resolve()
                    if not file_path.is_relative_to(web_dist.resolve()) or not file_path.is_file():
                        file_path = web_dist / "index.html"
                    if file_path.is_file():
                        ctype, _ = mimetypes.guess_type(str(file_path))
                        return self._send_bytes(file_path.read_bytes(), ctype or "application/octet-stream")

                return self._send_json({"error": f"Unknown route: {route}"}, status=404)
            except Exception as exc:
                return self._send_json({"error": str(exc)}, status=400)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            route = parsed.path
            try:
                if route in local_routes:
                    if not self._trusted_studio_request():
                        return self._send_json({"error": "请从本机工作台发起请求。"}, status=403)
                    if self.headers.get_content_type() != "application/json":
                        return self._send_json({"error": "需要 JSON 请求。"}, status=415)
                    if int(self.headers.get("Content-Length", 0)) > 65536:
                        return self._send_json({"error": "请求内容过长。"}, status=413)
                binary_upload = route == "/api/asset/upload" and self.headers.get_content_type() == "application/octet-stream"
                if binary_upload:
                    if not self._trusted_studio_request():
                        return self._send_json({"error": "请从本机工作台发起请求。"}, status=403)
                    length = int(self.headers.get("Content-Length", 0))
                    if not 0 < length <= 512 * 1024**2:
                        return self._send_json({"error": tr("图片为空或超过 512 MB。", "Empty image or file larger than 512 MB.")}, status=413)
                    body = {"name": parse_qs(parsed.query).get("name", ["upload.png"])[0]}
                else:
                    body = self._read_json()

                if route == "/api/agent/settings":
                    return self._send_json(studio_model.save_settings(body))
                if route == "/api/agent/test":
                    return self._send_json(studio_model.test_connection(body))
                if route == "/api/agent/propose":
                    return self._send_json(state.request_model_proposal(body.get("prompt", ""), body.get("expected_revision")))
                if route == "/api/agent/design":
                    return self._send_json(state.request_design(body))
                if route == "/api/agent/design/cancel":
                    with state.lock:
                        if not state.design_job or state.design_job["id"] != body.get("id"):
                            return self._send_json({"error": "任务已结束。"}, status=409)
                        state.design_job["phase"] = "cancelled"
                        return self._send_json({"ok": True})
                if route == "/api/image_gen/settings":
                    return self._send_json(studio_image_gen.save_image_settings(body))
                if route == "/api/image_gen/generate":
                    img, palette = studio_image_gen.generate_livery_art(
                        body.get("prompt", ""),
                        style_id=str(body.get("style_id") or "itasha_character"),
                        size=str(body.get("size") or "1024x1024"),
                        auto_cutout=bool(body.get("auto_cutout", True)),
                        outline_width=int(body.get("outline_width") or 0),
                        outline_color=str(body.get("outline_color") or "#FFFFFF"),
                    )
                    label = project_v3.sanitize_filename(str(body.get("name") or body.get("prompt") or "ai_art")[:28], "ai_art")
                    with state.lock:
                        staging_dir = state.bundle_dir / "assets" if state.bundle_dir else ROOT / "work/uploaded_assets"
                        staging_dir.mkdir(parents=True, exist_ok=True)
                        saved_file = staging_dir / f"{uuid.uuid4().hex[:8]}_{label}.png"
                        img.save(saved_file, format="PNG")
                        aid = project_v3.register_asset_file(
                            state.project, saved_file, bundle_dir=state.bundle_dir, copy_to_bundle=state.bundle_dir is not None
                        )
                        state.version += 1
                        if body.get("save_to_personal", True):
                            _copy_to_personal_library(
                                saved_file,
                                category=str(body.get("category") or "AI立绘"),
                                preferred_name=f"{label}.png",
                            )
                        pdir, pitems = _list_personal_assets()
                        return self._send_json({
                            "asset": state.project["assets"][aid],
                            "project": state.project,
                            "revision": state.revision(),
                            "palette": palette,
                            "personal_assets_dir": pdir,
                            "personal_assets": pitems,
                        })

                if route == "/api/parametric/render":
                    kind = body.get("kind", "text")
                    spec = body.get("spec", {})
                    img = parametric_art.render_text_layer(spec) if kind == "text" else parametric_art.render_shape_layer(spec)
                    digest = parametric_art.parametric_digest(kind, spec)
                    buf = io.BytesIO()
                    img.save(buf, format="PNG")
                    with state.lock:
                        state.parametric_cache[digest] = buf.getvalue()
                    return self._send_json({
                        "digest": digest,
                        "width": img.width,
                        "height": img.height,
                        "url": f"/api/parametric/image/{digest}",
                    })

                if route == "/api/model/face_info":
                    face = int(body["face"])
                    with state.lock:
                        m = state.model
                        if not 0 <= face < len(m.part):
                            raise ValueError("三角面序号越界")
                        slot = int(m.part[face])
                        mesh_name = m.meshes[int(m.group[face])]
                        if slot < 0:
                            return self._send_json({"paintable": False, "face": face, "mesh": mesh_name})
                        part_name = m.vehicle.parts[slot]
                        panel_scope = m.blocks.at(face, "面板")
                        island_scope = m.blocks.at(face, "UV岛")
                        panel_id, island_id = (int(v) for v in m.blocks.ids[face])
                        twin_panel = m.blocks.counterpart(panel_scope) if panel_scope else None
                        facts = agent_regions.describe_region(m, panel_scope) if panel_scope else {}
                        return self._send_json({
                            "paintable": True,
                            "face": face,
                            "slot": slot,
                            "part": part_name,
                            "mesh": mesh_name,
                            "panel_id": panel_id,
                            "island_id": island_id,
                            "panel_scope": panel_scope,
                            "island_scope": island_scope,
                            "mirror_panel": twin_panel,
                            "uv_coverage": facts.get("uv_coverage", {}),
                            "adjacent_count": len(facts.get("adjacent_panels", [])),
                        })

                if route == "/api/model/smart_select":
                    face = int(body["face"])
                    with state.lock:
                        res = agent_regions.smart_select_face(
                            state.model, face, state.project.get("groups", {})
                        )
                        return self._send_json(res)

                if route == "/api/model/scope_mask":
                    scope_chain = body.get("scope_chain", [])
                    include_uv_masks = bool(body.get("include_uv_masks", True))
                    with state.lock:
                        faces, protect_shared = project_v3.resolve_scope_chain_faces(
                            state.model, scope_chain, state.project.get("groups", {})
                        )
                        face_mask = np.zeros(len(state.model.part), dtype=np.uint8)
                        face_mask[faces] = 1
                        uv_masks_b64: dict[str, str] = {}
                        if protect_shared and include_uv_masks:
                            uv_masks = project_v3.effective_scope_masks(
                                state.model, scope_chain, state.project.get("groups", {})
                            )
                            for p_name, p_bool in uv_masks.items():
                                mbuf = io.BytesIO()
                                Image.fromarray(p_bool.astype(np.uint8) * 255, "L").save(mbuf, format="PNG")
                                uv_masks_b64[p_name] = base64.b64encode(mbuf.getvalue()).decode("ascii")
                        return self._send_json({
                            "face_count": int(len(faces)),
                            "protect_shared": protect_shared,
                            "face_mask_b64": base64.b64encode(gzip.compress(face_mask.tobytes(), compresslevel=4)).decode("ascii"),
                            "protected_uv_masks": uv_masks_b64,
                        })

                if route == "/api/project/sync":
                    if body.get("session_id", state.session_id) != state.session_id:
                        return self._send_json({"error": "工作台会话已更换，未同步旧窗口的内容。"}, status=409)
                    with state.lock:
                        changed = False
                        if "project" in body:
                            project = project_v3.validate_v3(body["project"])
                            if state.project != project:
                                state.project = project
                                state.proof_overlays.clear()
                                changed = True
                        selection = {key: body[key] for key in ("scope", "draft", "selected_node", "view") if key in body}
                        if "camera" in body and isinstance(body["camera"], list) and len(body["camera"]) == 6:
                            selection["camera"] = [float(x) for x in body["camera"]]
                        for key, value in selection.items():
                            attr = "live_" + key
                            if getattr(state, attr) != value:
                                setattr(state, attr, value)
                                # Orbiting a whole-vehicle preview does not edit its design or selection.
                                if key in ("view", "camera") and (state.design_job or (state.pending_proposal or {}).get("design")):
                                    continue
                                changed = True
                        if changed:
                            state.version += 1
                            state._expire_stale_proposal()
                            state._sync_endpoint_meta()
                        return self._send_json({"ok": True, "revision": state.revision()})

                if route == "/api/project/new":
                    veh = body.get("vehicle", "plz05")
                    name = body.get("name", tr("未命名涂装", "Untitled livery"))
                    proj = project_v3.create_empty_v3(veh, name=name)
                    state.switch_model_and_project(proj, bundle_dir=None, project_path=None)
                    return self._send_json({
                        "project": state.project,
                        "vehicle_meta": state.vehicle_metadata(),
                        "revision": state.revision(),
                    })

                if route == "/api/project/load":
                    path = body["path"]
                    if path == "builtin:daylight":
                        path = ROOT / "preview/projection/明昼试验机.json"
                    proj, bdir, _ = project_v3.load_project_v3(path)
                    state.switch_model_and_project(proj, bundle_dir=bdir, project_path=Path(path).resolve())
                    return self._send_json({
                        "project": state.project,
                        "bundle_dir": str(bdir) if bdir else None,
                        "vehicle_meta": state.vehicle_metadata(),
                        "revision": state.revision(),
                    })

                if route == "/api/project/save":
                    with state.lock:
                        if "project" in body:
                            state.project = project_v3.validate_v3(body["project"])
                        dest = body.get("path") or state.bundle_dir
                        if not dest:
                            raise ValueError("请指定工程保存位置")
                        bdir, _ = project_v3.save_project_v3(
                            state.project, dest, source_bundle=state.bundle_dir, allow_existing=False
                        )
                        # Reload normalized asset bundle_paths
                        reloaded, _, _ = project_v3.load_project_v3(bdir)
                        state.project = reloaded
                        state.bundle_dir = bdir
                        state._sync_endpoint_meta()
                        return self._send_json({
                            "bundle_dir": str(bdir),
                            "project": state.project,
                            "revision": state.revision(),
                        })

                if route == "/api/project/export_bundle_zip":
                    with state.lock:
                        snapshot = body.get("project", state.project)
                        zip_dest = Path(body["zip_path"]).resolve()
                        if zip_dest.suffix.lower() != ".zip":
                            raise ValueError("请选择 ZIP 文件作为便携工程的导出位置。")
                        with tempfile.TemporaryDirectory() as td:
                            tmp_bdir, _ = project_v3.save_project_v3(
                                snapshot, Path(td) / f"{project_v3.sanitize_filename(snapshot['name'], 'skin')}.livery",
                                source_bundle=state.bundle_dir,
                            )
                            out_zip = project_v3.export_portable_bundle_zip(tmp_bdir, zip_dest)
                        return self._send_json({"zip_path": str(out_zip)})

                if route == "/api/asset/import_path":
                    with state.lock:
                        aid = project_v3.register_asset_file(
                            state.project, body["path"], bundle_dir=state.bundle_dir,
                            copy_to_bundle=state.bundle_dir is not None, allow_missing=False,
                        )
                        state.version += 1
                        return self._send_json({
                            "asset": state.project["assets"][aid],
                            "project": state.project,
                            "revision": state.revision(),
                        })

                if route == "/api/asset/upload":
                    # Stream browser files as bytes. Older clients send base64 JSON.
                    name = Path(str(body.get("name") or "upload.png"))
                    suffix = name.suffix or ".png"
                    if suffix.lower() not in _IMAGE_EXTS:
                        raise ValueError(tr("请选择图片文件。", "Choose an image file."))
                    filename = project_v3.sanitize_filename(name.stem, "upload") + suffix
                    raw_bytes = self.rfile.read(length) if binary_upload else base64.b64decode(body["data_base64"], validate=True)
                    with state.lock:
                        aid = project_v3.register_asset_bytes(state.project, raw_bytes, filename, bundle_dir=state.bundle_dir)
                        state.version += 1
                        return self._send_json({
                            "asset": state.project["assets"][aid],
                            "project": state.project,
                            "revision": state.revision(),
                        })

                if route == "/api/asset/relink":
                    with state.lock:
                        rec = project_v3.relink_asset(
                            state.project, body["asset_id"], body["path"], bundle_dir=state.bundle_dir
                        )
                        state.version += 1
                        return self._send_json({"asset": rec, "project": state.project, "revision": state.revision()})

                if route in ("/api/asset/import_many", "/api/asset/import_folder"):
                    with state.lock:
                        result = _import_batch(state, body, scan=route == "/api/asset/import_folder")
                        return self._send_json(result)

                if route == "/api/personal_assets/save":
                    category = str(body.get("category") or "")
                    with state.lock:
                        if body.get("asset_id"):
                            aid = str(body["asset_id"])
                            rec = state.project["assets"].get(aid)
                            if not rec:
                                raise ValueError("找不到指定工程素材。")
                            if Path(rec["name"]).suffix.lower() == ".dds":
                                source = next(project_v3.asset_files(rec, state.bundle_dir), None)
                                if source is None:
                                    raise ValueError(tr("请先重新链接丢失的素材。", "Relink the missing asset first."))
                                _copy_to_personal_library(source, category=category, preferred_name=rec["name"])
                            else:
                                img = project_v3.resolve_asset_image(state.project, aid, state.bundle_dir)
                                with tempfile.TemporaryDirectory() as td:
                                    tmp_png = Path(td) / (Path(rec["name"]).stem + ".png")
                                    img.save(tmp_png, format="PNG")
                                    _copy_to_personal_library(tmp_png, category=category, preferred_name=tmp_png.name)
                        elif body.get("paths"):
                            for fp in body["paths"]:
                                p = Path(str(fp))
                                if p.is_file() and p.suffix.lower() in _IMAGE_EXTS:
                                    _copy_to_personal_library(p, category=category)
                        elif body.get("path"):
                            p = Path(str(body["path"]))
                            if not p.is_file():
                                raise ValueError("素材文件不存在。")
                            _copy_to_personal_library(p, category=category)
                    pdir, pitems = _list_personal_assets()
                    return self._send_json({"dir": pdir, "items": pitems})

                if route in ("/api/personal_assets/delete", "/api/personal_assets/restore",
                             "/api/personal_assets/reveal", "/api/personal_assets/recycle"):
                    if not self._trusted_studio_request():
                        return self._send_json({"error": "请从本机工作台管理素材。"}, status=403)
                    root, target = _personal_asset_target(body)
                    action = route.rsplit("/", 1)[1]
                    if action == "reveal":
                        if os.name != "nt":
                            raise ValueError(str(target.parent))
                        _reveal_file(target)
                        return self._send_json({"ok": True})
                    if action == "recycle":
                        if body.get("confirm") is not True or body.get("path") != str(target):
                            raise ValueError(tr("请确认回收文件的完整路径。", "Confirm the exact file path first."))
                        with state.lock:
                            for rec in state.project.get("assets", {}).values():
                                current = next(project_v3.asset_files(rec, state.bundle_dir), None)
                                if target == current:
                                    raise ValueError(tr("当前工程仍在使用此文件，请先另存工程或重新链接素材。",
                                                        "The project still uses this file. Save As or relink the asset first."))
                            recycle_file(target)
                    else:
                        # Legacy /delete callers also hide the item, never touch the file.
                        set_personal_asset_hidden(root, target.relative_to(root).as_posix(), action == "delete")
                    pdir_str, pitems = _list_personal_assets()
                    return self._send_json({"dir": pdir_str, "items": pitems})

                if route == "/api/asset/palette":
                    aid = str(body["asset_id"])
                    with state.lock:
                        img = project_v3.resolve_asset_image(state.project, aid, state.bundle_dir)
                    palette = studio_image_gen.extract_harmony_palette(img, count=5)
                    return self._send_json({"palette": palette})

                if route in ("/api/asset/refine_preview", "/api/asset/refine_apply", "/api/asset/export_dds"):
                    aid = str(body["asset_id"])
                    with state.lock:
                        rec = state.project["assets"].get(aid)
                        if not rec:
                            raise ValueError("找不到指定工程素材。")
                        src_img = project_v3.resolve_asset_image(state.project, aid, state.bundle_dir)
                        if rec.get("missing"):
                            raise ValueError(tr("请先重新链接丢失的素材。", "Relink the missing asset first."))
                        if route == "/api/asset/refine_preview" and max(src_img.size) > 768:
                            scale = 768 / max(src_img.size)
                            size = tuple(max(1, round(n * scale)) for n in src_img.size)
                            src_img = gpu_baker._resize_channels_independent(src_img, size, Image.Resampling.LANCZOS)
                        refined, palette = studio_image_gen.refine_asset_image(
                            src_img,
                            alpha_mode=body.get("alpha_mode", "keep"),
                            remove_bg=bool(body.get("remove_bg", False)),
                            bg_tolerance=float(body.get("bg_tolerance", 28)),
                            bg_feather=float(body.get("bg_feather", 1.2)),
                            bg_mode=str(body.get("bg_mode") or "auto"),
                            bg_color=body.get("bg_color"),
                            auto_trim=bool(body.get("auto_trim", False)),
                            outline_width=int(body.get("outline_width", 0)),
                            outline_color=str(body.get("outline_color") or "#FFFFFF"),
                        )
                        if route == "/api/asset/refine_preview":
                            if body.get("channel") == "rgb":
                                refined = refined.convert("RGB")
                            elif body.get("channel") == "alpha":
                                refined = refined.getchannel("A")
                            buf = io.BytesIO()
                            refined.save(buf, format="PNG")
                            return self._send_json({
                                "preview_b64": base64.b64encode(buf.getvalue()).decode("ascii"),
                                "width": refined.width, "height": refined.height, "palette": palette,
                            })
                        if route == "/api/asset/export_dds":
                            dest = Path(body["destination"]).resolve()
                            if dest.suffix.lower() != ".dds" or not dest.parent.is_dir():
                                raise ValueError(tr("请选择有效的 .dds 保存位置。", "Choose a valid .dds destination."))
                            if any(dest in project_v3.asset_files(a, state.bundle_dir) for a in state.project["assets"].values()):
                                raise ValueError(tr("请另选文件名，避免覆盖工程素材。", "Choose a different name to preserve the source asset."))
                            with tempfile.TemporaryDirectory(dir=dest.parent) as td:
                                staged = Path(td) / "texture.dds"
                                save_dds(refined, staged)
                                os.replace(staged, dest)
                            return self._send_json({"path": str(dest), "width": refined.width, "height": refined.height})

                        stem = project_v3.sanitize_filename(Path(rec["name"]).stem, "refined")
                        suffix = ".dds" if Path(rec["name"]).suffix.lower() == ".dds" else ".png"
                        buf = io.BytesIO()
                        refined.save(buf, format=suffix[1:].upper())
                        new_aid = project_v3.register_asset_bytes(
                            state.project, buf.getvalue(), f"{stem}_refined{suffix}",
                            bundle_dir=state.bundle_dir, replace_id=aid if body.get("replace") else None,
                        )
                        new_rec = state.project["assets"][new_aid]
                        if body.get("save_to_personal"):
                            out_file = next(project_v3.asset_files(new_rec, state.bundle_dir))
                            _copy_to_personal_library(out_file, category="精修素材", preferred_name=f"{stem}_精修{suffix}")
                        state.version += 1
                        pdir, pitems = _list_personal_assets()
                        return self._send_json({
                            "asset": new_rec,
                            "project": state.project,
                            "revision": state.revision(),
                            "palette": palette,
                            "personal_assets_dir": pdir,
                            "personal_assets": pitems,
                        })

                if route == "/api/templates/apply":
                    replace_nodes = bool(body.get("replace", False))
                    with state.lock:
                        folder_name, new_nodes = livery_templates.build_template_nodes(
                            state.model,
                            state.project,
                            body,
                            language=get_language(),
                        )
                        if replace_nodes:
                            state.project["nodes"] = new_nodes
                        else:
                            state.project["nodes"].extend(new_nodes)
                        state.version += 1
                        state._expire_stale_proposal()
                        return self._send_json({
                            "project": state.project,
                            "revision": state.revision(),
                            "folder_name": folder_name,
                            "created_id": new_nodes[0]["id"],
                        })

                if route == "/api/placement/recommend":
                    with state.lock:
                        spot = livery_templates.find_best_clean_spot(
                            state.model,
                            body["camera"] if body.get("camera") is not None else (body.get("view") or "右侧"),
                            width=float(body.get("width", 220)),
                            height=float(body.get("height", 180)),
                            scope=body.get("scope") or "",
                            groups=state.project.get("groups", {}),
                        )
                        return self._send_json({"recommendations": [spot] if spot else []})

                if route in ("/api/dialog/open", "/api/dialog/open_many", "/api/dialog/save", "/api/dialog/folder"):
                    kind = route.rsplit("/", 1)[-1]
                    chosen = _run_native_dialog(kind, body)
                    if kind == "open_many":
                        return self._send_json({"paths": chosen or []})
                    return self._send_json({"path": chosen})

                if route == "/api/vehicle/import_community":
                    src = body["path"]
                    with state.lock:
                        imported_veh = prepare_community_skin(state.model.vehicle, src)
                        new_proj = project_v3.create_empty_v3(imported_veh.config, f"{Path(src).stem}_改装")
                        state.switch_model_and_project(new_proj)
                        return self._send_json({
                            "project": state.project,
                            "vehicle_meta": state.vehicle_metadata(),
                            "revision": state.revision(),
                        })

                if route == "/api/vehicle/scan_game":
                    game_dir = body.get("game_dir") or str(get_game_path() or detect_game() or "")
                    if not game_dir or not is_game(Path(game_dir)):
                        raise ValueError("未找到有效的 War Thunder 游戏根目录")
                    proc = subprocess.run(
                        [*backend_command(), "--game-dir", game_dir, "--catalog"],
                        capture_output=True,
                        encoding="utf-8",
                        errors="replace",
                        check=True,
                    )
                    save_settings(game_path=Path(game_dir))
                    return self._send_json({"game_dir": game_dir, "vehicles": json.loads(proc.stdout)})

                if route == "/api/vehicle/prepare_game":
                    game_dir = body.get("game_dir") or str(get_game_path() or detect_game() or "")
                    vid = body["vehicle_id"]
                    proc = subprocess.run(
                        [*backend_command(), "--game-dir", game_dir, "--prepare", vid],
                        capture_output=True,
                        encoding="utf-8",
                        errors="replace",
                        check=True,
                    )
                    cfg_path = Path(proc.stdout.strip())
                    proj = project_v3.create_empty_v3(cfg_path, f"{vid}_涂装")
                    state.switch_model_and_project(proj)
                    return self._send_json({
                        "project": state.project,
                        "vehicle_meta": state.vehicle_metadata(),
                        "revision": state.revision(),
                    })

                if route == "/api/settings/update":
                    save_settings(
                        language=body.get("language"),
                        game_path=body.get("game_path"),
                        personal_assets_dir=body.get("personal_assets_dir"),
                    )
                    pdir, pitems = _list_personal_assets()
                    return self._send_json({
                        "language": get_language(),
                        "language_preference": get_language_preference(),
                        "game_path": str(get_game_path() or ""),
                        "personal_assets_dir": pdir,
                        "personal_assets": pitems,
                    })

                if route == "/api/color/eyedropper":
                    with state.lock:
                        if "u" in body and "v" in body and "part" in body:
                            sampled = gpu_baker.sample_template_color(
                                state.model, body["part"], float(body["u"]), float(body["v"])
                            )
                            hex_col = sampled["hex"]
                        else:
                            sampled = None
                            hex_col = body["sample_color"]
                        stats = gpu_baker.preview_eyedropper_stats(
                            state.model,
                            body.get("scope_chain", []),
                            state.project.get("groups", {}),
                            hex_col,
                            float(body.get("tolerance", 12.0)),
                        )
                        return self._send_json({"sampled": sampled, "stats": stats})

                if route == "/api/bake/proof":
                    with state.lock:
                        if "project" in body:
                            state.project = project_v3.validate_v3(body["project"])
                        proj_copy = copy.deepcopy(state.project)
                        bdir = state.bundle_dir

                    def _do_proof(ctx: gl.Context) -> dict[str, Image.Image]:
                        baker = gpu_baker.GPUBaker(state.model, ctx)
                        with tempfile.TemporaryDirectory() as td:
                            return baker.bake_v3(proj_copy, Path(td) / "skin", bundle_dir=bdir)

                    overlays = state.gpu.submit(_do_proof)
                    with state.lock:
                        state.proof_overlays = overlays
                    return self._send_json({"ok": True, "parts": list(overlays.keys())})

                if route == "/api/bake/install_hot_reload":
                    with state.lock:
                        if "project" in body:
                            state.project = project_v3.validate_v3(body["project"])
                        proj_copy = copy.deepcopy(state.project)
                        bdir = state.bundle_dir
                    game_dir = body.get("game_dir") or str(get_game_path() or detect_game() or "")
                    if not game_dir:
                        raise ValueError("请先在设置中配置《战争雷霆》游戏根目录")

                    def _do_install(ctx: gl.Context) -> dict[str, Any]:
                        baker = gpu_baker.GPUBaker(state.model, ctx)
                        return delivery_v3.install_skin_hot_reload(
                            state.model,
                            proj_copy,
                            game_dir,
                            bundle_dir=bdir,
                            install_name=body.get("install_name"),
                            baker=baker,
                        )

                    res = state.gpu.submit(_do_install)
                    return self._send_json(res)

                if route == "/api/bake/export_package":
                    with state.lock:
                        if "project" in body:
                            state.project = project_v3.validate_v3(body["project"])
                        proj_copy = copy.deepcopy(state.project)
                        bdir = state.bundle_dir
                    dest = body["destination"]
                    zip_only = bool(body.get("zip_only", False))
                    inc_showcase = bool(body.get("include_showcase", False))
                    inc_proofs = bool(body.get("include_proofs", inc_showcase))

                    def _do_export(ctx: gl.Context) -> dict[str, Any]:
                        baker = gpu_baker.GPUBaker(state.model, ctx)
                        return delivery_v3.export_skin_package(
                            state.model,
                            proj_copy,
                            dest,
                            bundle_dir=bdir,
                            zip_only=zip_only,
                            include_proofs=inc_proofs,
                            include_showcase=inc_showcase,
                            baker=baker,
                        )

                    res = state.gpu.submit(_do_export)
                    return self._send_json(res)

                if route == "/api/agent/score_placement":
                    with state.lock:
                        report = placement_score.score_placement(
                            state.model,
                            scope=body.get("scope", ""),
                            groups=state.project.get("groups", {}),
                            view=body.get("view", "右侧"),
                            camera=body.get("camera"),
                            x=body.get("x"),
                            y=body.get("y"),
                            width=float(body.get("width", 240.0)),
                            height=float(body.get("height", 240.0)),
                            angle=float(body.get("angle", 0.0)),
                            focus_box=tuple(body.get("focus_box", [0.25, 0.10, 0.75, 0.48])),
                            bake_resolution=state.project.get("bake_resolution", "native"),
                        )
                        return self._send_json(report)

                if route == "/api/agent/recommend_placements":
                    with state.lock:
                        report = placement_score.recommend_clean_placements(
                            state.model,
                            direction=body.get("direction", "右侧面"),
                            material=body.get("material"),
                            mesh=body.get("mesh"),
                            width=float(body.get("width", 240.0)),
                            height=float(body.get("height", 240.0)),
                            bake_resolution=state.project.get("bake_resolution", "native"),
                            top_k=int(body.get("top_k", 5)),
                        )
                        return self._send_json(report)

                if route == "/api/live/respond":
                    decision = body.get("decision")
                    pid = body.get("proposal_id")
                    with state.lock:
                        state._expire_stale_proposal()
                        if not state.pending_proposal or state.pending_proposal["id"] != pid:
                            raise ValueError("该提议已不存在或已过期")
                        if decision == "accept":
                            state.project = state.pending_proposal["preview_project"]
                            state.proof_overlays.clear()
                            state.pending_proposal.update(status="applied", message="已接受并应用 Agent 批次提议")
                        else:
                            state.pending_proposal.update(status="rejected", message="用户已拒绝 Agent 提议")
                        state.last_proposal = state.pending_proposal
                        state.pending_proposal = None
                        state.design_proof = None
                        state.version += 1
                        return self._send_json({
                            "project": state.project,
                            "revision": state.revision(),
                            "last_proposal": state.last_proposal,
                        })

                if route == "/api/live/push_capture":
                    with state.lock:
                        state.latest_capture_b64 = body.get("png_base64")
                    return self._send_json({"ok": True})

                return self._send_json({"error": f"Unknown POST route: {route}"}, status=404)
            except Exception as exc:
                return self._send_json({"error": str(exc)}, status=400)

    return WorkbenchHandler


class WorkbenchHTTPServer(ThreadingHTTPServer):
    # Reloading a layered project requests masks and textures in one burst.
    request_queue_size = 64
    # Drain in-flight responses before the frozen Python runtime finalizes.
    daemon_threads = False


def serve_engine(
    *,
    port: int = 0,
    vehicle: str | None = None,
    project: str | Path | None = None,
    open_app: bool = False,
) -> int:
    app_root = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else ROOT
    web_dist = app_root / "web/dist"
    if not (web_dist / "index.html").is_file():
        web_dist = ROOT / "web/dist"
    native_ui = None
    if open_app:
        candidates = (app_root / "livery-studio-ui.exe",)
        native_ui = next((path for path in candidates if path.is_file()), None)
        if native_ui is None and not (web_dist / "index.html").is_file():
            raise FileNotFoundError(f"工作台 {VERSION} 缺少 web/dist/index.html。源码运行请先执行 npm --prefix web run build，便携版请完整解压。")
    if open_app and os.name == "nt" and native_ui is None:
        from studio_window import desktop_session

        with desktop_session(port, vehicle, project) as desktop:
            if desktop is None:
                return 0
            return _run_engine(port, vehicle, project, web_dist, open_app, native_ui, desktop)
    return _run_engine(port, vehicle, project, web_dist, open_app, native_ui)


def _run_engine(port, vehicle, project, web_dist, open_app, native_ui, desktop=None):
    state = EngineState(initial_vehicle=vehicle, initial_project=project)
    try:
        handler = make_handler(state, web_dist if web_dist.is_dir() else None, desktop)
        with WorkbenchHTTPServer(("127.0.0.1", port), handler) as server:
            url = f"http://127.0.0.1:{server.server_port}"
            worker = threading.Thread(target=server.serve_forever, args=(.1,), daemon=True)
            worker.start()
            try:
                # Verify the real HTTP path before any window navigates there.
                probe = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                try:
                    probe.request("GET", "/api/health")
                    response = probe.getresponse()
                    if response.status != 200 or json.loads(response.read()).get("version") != VERSION:
                        raise RuntimeError("本地工作台启动检查失败。")
                finally:
                    probe.close()
                if sys.stdout is not None:
                    print(f"LIVERY_ENGINE_READY {url}", flush=True)
                if desktop:
                    _launch_app_window(url + "/#desktop", None)
                    desktop.wait_closed()
                elif open_app and (app_proc := _launch_app_window(url, native_ui)) is not None:
                    app_proc.wait()
                else:
                    while worker.is_alive():
                        worker.join(.5)  # Keep Ctrl+C responsive on Windows.
            finally:
                server.shutdown()
    except KeyboardInterrupt:
        pass
    finally:
        if state.endpoint:
            state.endpoint.close()
    return 0


def _launch_app_window(url: str, native_ui: Path | None) -> subprocess.Popen[Any] | None:
    """Open the native UI or a browser app. A browser process may only forward the URL."""
    if native_ui is not None:
        return subprocess.Popen([str(native_ui), "--engine-url", url])
    if os.name == "nt":
        profile_dir = Path(os.getenv("LOCALAPPDATA") or tempfile.gettempdir()) / "LiveryStudio/webview_app_profile"
        profile_dir.mkdir(parents=True, exist_ok=True)
        browser_candidates = (
            Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Google/Chrome/Application/chrome.exe",
        )
        for browser in browser_candidates:
            if browser.is_file():
                return subprocess.Popen([
                    str(browser),
                    f"--app={url}",
                    f"--user-data-dir={profile_dir}",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--window-size=1480,920",
                ])
    import webbrowser

    webbrowser.open(url)
    return None
