"""Author-reviewed changes from a local agent, attached to one open Tk editor."""
import hashlib
import json
import queue
import threading
import uuid
from pathlib import Path
from tkinter import ttk

from PIL import Image

from agent_project import _apply
from live_transport import LiveEndpoint
from projection import VIEWS, block_union, source
from studio_preferences import tr


class LiveEditor:
    def __init__(self, studio, host):
        self.studio = studio
        self.endpoint = LiveEndpoint(self.handle)
        self.records, self.requests = {}, {}
        self.pending = self.last = self.working = None
        self.version = 0
        self.results = queue.Queue()
        self.badge = ttk.Frame(host, padding=(14, 8))
        self.description = ttk.Label(self.badge, wraplength=620, justify="left")
        self.reject_button = ttk.Button(self.badge, text="拒绝提议")
        self.reject_button.pack(side="right", padx=4)
        self.accept_button = ttk.Button(self.badge, text="接受提议", style="Go.TButton")
        self.accept_button.pack(side="right", padx=4)
        self.inspect_button = ttk.Button(self.badge, text="放大预览", command=studio.enlarge_selection)
        self.inspect_button.pack(side="right", padx=4)
        self.description.pack(side="left", fill="x", expand=True)
        self.description.bind("<Configure>", lambda e: self.description.configure(wraplength=max(120, e.width-12)))
        self.metadata = None
        self.timer = studio.window.after(0, self.poll)
        studio.window.bind("<Destroy>", self.on_destroy, add=True)

    def on_destroy(self, event):
        if event.widget is self.studio.window:
            if self.timer is not None:
                self.studio.window.after_cancel(self.timer)
            self.endpoint.close()

    def poll(self):
        s = self.studio
        self.timer = None
        try:
            info = (s.window.title(), s.model.vehicle.name, str(s.path or ""))
            if info != self.metadata:
                self.endpoint.set_info(title=info[0], vehicle=info[1], project=info[2])
                self.metadata = info
            self.expire()
            self.endpoint.poll()
            while not self.results.empty():
                proposal_id, layer, error = self.results.get_nowait()
                if self.pending and self.pending["id"] == proposal_id and not self.expire():
                    if error:
                        self.finish("rejected", f"提议无法应用：{error}")
                    else:
                        self.commit(layer)
        finally:
            self.timer = s.window.after(100, self.poll)

    def scope(self):
        s = self.studio
        return sorted(s.draft) if s.draft is not None else s.scope

    def edit_context(self):
        s = self.studio
        return dict(camera=tuple(s.camera), view=s.view.get(), tab=s.tabs.index("current"),
                    draft=None if s.draft is None else s.draft.copy(), single=s.single_pick,
                    level=s.block_level, overview=s.region_overview, name=s.group_name.get(),
                    entry=s.group_entry.instate(["!disabled"]), apply=s.apply_button.instate(["!disabled"]),
                    cursor=str(s.canvas.cget("cursor")))

    def restore_context(self, context):
        s = self.studio
        s.camera, s.draft, s.single_pick = context["camera"], context["draft"], context["single"]
        s.block_level, s.region_overview = context["level"], context["overview"]
        s.view.set(context["view"])
        s.tabs.select(context["tab"])
        s.group_name.set(context["name"])
        s.group_entry.state(["!disabled"] if context["entry"] else ["disabled"])
        s.apply_button.state(["!disabled"] if context["apply"] else ["disabled"])
        s.canvas.configure(cursor=context["cursor"])

    def revision(self):
        s = self.studio
        state = (self.version, id(s.model), str(s.path or ""), s.layers, s.groups, self.scope(), s.active_group,
                 s.selected, s.part.get(), s.single_pick, s.block_level, s.region_overview,
                 s.group_name.get(), s.busy, s.pending, bool(s.drag and s.drag[0] == "layer"))
        return hashlib.sha256(repr(state).encode("utf-8")).hexdigest()

    def expire(self):
        if self.pending and self.pending["expected_revision"] != self.revision():
            self.finish("stale", "当前方案或选区已变化，请重新获取选区并提出建议。")
            return True
        return False

    def state(self):
        s = self.studio
        vehicle = s.model.vehicle
        scope = self.scope()
        selection = dict(draft=sorted(s.draft) if s.draft is not None else None, single_pick=s.single_pick,
                         pick_kind=("面板", "UV岛")[s.block_level] if s.block_level >= 0 else None,
                         active_group=s.active_group, name_input=s.group_name.get())
        return dict(session_id=self.endpoint.session_id, revision=self.revision(),
                    vehicle_name=vehicle.name, vehicle=dict(vehicle.config, model=str(vehicle.model),
                    template=str(vehicle.template), blk=str(vehicle.blk)), scope=scope, selection=selection,
                    selected_layer=s.selected, layers=s.layers, groups=s.groups, project=str(s.path or ""),
                    dirty=s.dirty, view=s.view.get(), camera=[float(x) for x in s.camera],
                    pending=self.pending, last_proposal=self.last)

    def handle(self, action, params):
        self.expire()
        if action == "state":
            return self.state()
        if action == "propose":
            return self.propose(params)
        if action == "proposal_status":
            proposal_id = params.get("id", params.get("proposal_id"))
            if proposal_id not in self.records:
                raise ValueError("找不到此提议")
            return self.records[proposal_id]
        raise ValueError("不支持的实时编辑操作")

    def propose(self, params):
        s = self.studio
        key = params.get("request_id")
        if key is not None and (not isinstance(key, str) or not key.strip()):
            raise ValueError("request_id 须为非空字符串")
        fingerprint = hashlib.sha256(json.dumps(params, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        if key in self.requests:
            previous, proposal_id = self.requests[key]
            if previous != fingerprint:
                raise ValueError("此 request_id 已用于不同提议")
            return self.records[proposal_id]
        if params.get("expected_revision") != self.revision():
            raise ValueError("当前方案或选区已变化，请重新读取 revision")
        if self.pending:
            raise ValueError("窗口中有待审提议，请等作者处理")
        if s.busy or s.pending or s.drag or (s.draft is not None and not s.draft):
            raise ValueError("请先完成当前放置、选择或导出操作")
        name = params.get("name")
        if not isinstance(name, str) or not name.strip() or name != name.strip():
            raise ValueError("分区名须为非空且无首尾空白的字符串")
        if not isinstance(params.get("members"), list):
            raise ValueError("members 应为面板或 UV 岛 ID 数组")
        members = block_union(params["members"])
        current = self.scope()
        current = block_union(current) if isinstance(current, list) else current
        s.model.scoped_faces(members)
        if current and not s.model.scopes_overlap(current, members):
            raise ValueError("提议与窗口当前选区没有相交表面")
        decal = params.get("decal")
        if decal is not None:
            if not isinstance(decal, dict) or decal.keys() - {"asset", "view", "width", "angle"}:
                raise ValueError("decal 仅接受 asset、view、width、angle")
            if not isinstance(decal.get("asset"), str) or not Path(decal["asset"]).is_absolute() or not Path(decal["asset"]).is_file():
                raise ValueError("请选择已存在的绝对贴花文件路径")
            if decal.get("view") not in VIEWS or type(decal.get("width", 200)) is not int or not 1 <= decal.get("width", 200) <= 3200:
                raise ValueError("请提供有效的投影视角及 1–3200 像素的宽度")
        if name in s.groups:
            if s.groups[name] != members or not decal:
                raise ValueError("此名称已被使用；仅可为完全相同的已有分区添加贴花")
        elif any(s.model.scopes_overlap(members, group) for group in s.groups.values()):
            raise ValueError("提议与已有命名分区占用同一表面")
        reason = params.get("reason", "")
        if not isinstance(reason, str):
            raise ValueError("reason 应为文本")
        proposal_id = uuid.uuid4().hex
        record = dict(id=proposal_id, status="pending", name=name, members=list(members), reason=reason,
                      expected_revision=params["expected_revision"], decal=decal)
        self.records[proposal_id] = self.pending = record
        if key is not None:
            self.requests[key] = (fingerprint, proposal_id)
        text = tr(f"Agent 提议 · {name}（{len(members)} 块）")
        if decal:
            text += f"    {Path(decal['asset']).name} · {tr(decal['view'])} · {decal.get('width', 200)} px"
        if reason:
            text += "\n" + tr(reason)
        self.description.configure(text=text)
        self.accept_button.configure(command=lambda: self.accept(proposal_id), state="normal")
        self.reject_button.configure(command=lambda: self.reject(proposal_id))
        self.badge.pack(fill="x")
        s.message.set("建议选区已在主视图高亮，确认后应用。")
        s.schedule()
        return record

    def finish(self, status, message):
        self.pending.update(status=status, message=message)
        self.last = self.pending
        self.pending = self.working = None
        self.badge.pack_forget()
        self.studio.message.set(message)
        self.studio.schedule()

    def reject(self, proposal_id):
        if self.pending and self.pending["id"] == proposal_id and not self.expire():
            self.finish("rejected", "已拒绝 Agent 提议。")

    def accept(self, proposal_id):
        if not self.pending or self.pending["id"] != proposal_id or self.expire() or self.working:
            return
        record = self.pending
        if not record["decal"]:
            self.commit(None)
            return
        self.working = proposal_id
        self.accept_button.state(["disabled"])
        self.studio.message.set("正在检查提议贴花的实际 UV 落点…")
        model = self.studio.model
        name = record["name"]
        group = block_union(record["members"])
        decal = record["decal"].copy()

        def prepare():
            try:
                source(decal["asset"])
                data = dict(groups={name: group}, layers=[])
                _apply(dict(decal, op="add_decal", group=name), data, model)
                layer = data["layers"][0]
                paint = {part: Image.new("RGBA", model.vehicle.size(part)) for part in model.vehicle.parts}
                model.project(layer, paint)
                if not any(image.getbbox() for image in paint.values()):
                    raise ValueError("贴花在目标分区没有可绘制像素，请调整选区、素材或视角")
                self.results.put((proposal_id, layer, None))
            except Exception as error:
                self.results.put((proposal_id, None, str(error)))

        threading.Thread(target=prepare, daemon=True).start()

    def commit(self, layer):
        if self.expire():
            return
        s = self.studio
        name, members = self.pending["name"], block_union(self.pending["members"])
        s.remember(live=True)
        s.groups[name] = members
        s.update_vehicle()
        if layer is None:
            s.tabs.select(s.regions_tab)
            s.isolate_block(members)
        else:
            s.layers.append(layer)
            s.selected = len(s.layers) - 1
            s.tabs.select(0)
            s.locate()
        s.changed()
        self.finish("applied", f"已应用 Agent 提议「{name}」，可撤销。")
