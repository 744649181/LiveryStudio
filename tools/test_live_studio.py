"""Exercise the live MCP bridge against a real Tk/ModernGL Bf 109 editing session."""
import asyncio
from contextlib import suppress
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import sys
import tempfile
import tkinter as tk
from tkinter import ttk

import numpy as np
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from PIL import Image, ImageGrab, ImageTk

from projection import Model, ROOT, Vehicle
from studio_editor import Studio


def button(widget, text):
    for child in widget.winfo_children():
        if isinstance(child, ttk.Button) and child.cget("text") == text:
            return child
        found = button(child, text)
        if found is not None:
            return found
    return None


def window_image(studio):
    return ImageGrab.grab(window=int(studio.window.wm_frame(), 0))


def hit_wing(studio, mesh, folder=None):
    """Choose a well-covered pixel from the real pick buffer, then send normal mouse events."""
    studio.view.set("车顶")
    studio.preset()
    button(studio.window, "Agent 选部件").invoke()
    studio.window.update()
    width, height = studio.viewport.size
    surface = np.frombuffer(studio.viewport.world.read(), "f4").reshape(height, width, 4)
    face = surface[:, :, 3].astype(int) - 1
    visible = face >= 0
    panel = np.full(face.shape, -1)
    panel[visible] = studio.model.blocks.ids[face[visible], 0]
    names = studio.model.blocks.names[0]
    targets = [(np.count_nonzero(panel == i), i) for i, name in enumerate(names)
               if f"/{mesh} · 顶面 ·" in name]
    area, index = max(targets)
    assert area > 1000, "Wing should be clearly visible from above"
    rows, cols = np.nonzero(panel == index)
    nearest = np.argmin((rows - np.median(rows)) ** 2 + (cols - np.median(cols)) ** 2)
    x, y = int(cols[nearest]), int(rows[nearest])
    if folder:
        ImageTk.getimage(studio.photo).save(folder / "00-pick-viewport.png")
        if sys.platform == "win32":
            window_image(studio).save(folder / "00-pick-window.png")
    for kind in ("<ButtonPress-1>", "<ButtonRelease-1>"):
        studio.canvas.event_generate(kind, x=x, y=y)
    studio.window.update()
    assert studio.block_scope == names[index], (studio.block_scope, names[index])
    return names[index], {"canvas": [width, height], "click": [x, y], "visible_panel_pixels": int(area)}


def window_snapshot(studio, folder, stage, camera):
    """Record the actual window and the same full-aircraft camera for pixel comparisons."""
    studio.window.update_idletasks()
    studio.render()
    actual = ImageTk.getimage(studio.photo).convert("RGB")
    actual.save(folder / f"{stage}-viewport.png")
    if sys.platform == "win32":
        shot = window_image(studio)
        assert shot.width >= actual.width and np.asarray(shot).std() > 5, "Window capture unavailable"
        shot.save(folder / f"{stage}-window.png")
    fixed = studio.viewport.render(camera, "", studio.layers, (960, 600))
    fixed.save(folder / f"{stage}-same-camera.png")
    studio.render()  # Restore the canvas-sized GPU pick buffers.
    return np.asarray(actual), np.asarray(fixed.convert("RGB"))


def pink_count(rgb):
    return int(np.count_nonzero((rgb[:, :, 0] > 185) & (rgb[:, :, 1] < 85) & (rgb[:, :, 2] > 135)))


def edit_context(studio):
    return dict(camera=[float(v) for v in studio.camera], view=studio.view.get(), scope=studio.block_scope,
                tab=studio.tabs.tab("current", "text"), single_pick=studio.single_pick,
                draft=sorted(studio.draft) if studio.draft is not None else None, name=studio.group_name.get(),
                pick_mode=studio.block_level, can_save=studio.apply_button.instate(["!disabled"]))


async def exercise(session, studio, run, selected, click, callback_errors):
    async def call(tool, **arguments):
        result = await session.call_tool(tool, arguments, read_timeout_seconds=timedelta(seconds=80))
        assert not result.isError, (tool, result.content)
        return result.structuredContent or json.loads(result.content[0].text)

    await session.initialize()
    tools = {tool.name for tool in (await session.list_tools()).tools}
    assert {"live_windows", "live_selection", "live_analyze", "live_propose"} <= tools, tools
    windows = (await call("live_windows"))["windows"]
    assert len(windows) == 1, "Test registry must contain only our isolated editor"
    sid = windows[0]["session_id"]

    async def state():
        return await call("live_selection", session_id=sid)

    initial = await state()
    assert initial["scope"] == selected and initial["vehicle_name"] == studio.model.vehicle.name
    analysis = await call("live_analyze", session_id=sid, expected_revision=initial["revision"])
    assert analysis["scope"] == selected and analysis["revision"] == initial["revision"]
    adjacent = analysis["relations"]["adjacent_panels"]
    suggestions = analysis["suggestions"]
    assert adjacent and all(item["shared_edges"] > 0 for item in adjacent)
    choice = next(item for item in suggestions if selected in item["members"] and len(item["members"]) > 1)
    members = choice["members"]
    decal = run / "inspection-pink.png"
    Image.new("RGBA", (160, 64), (245, 25, 200, 255)).save(decal)
    proposal = dict(session_id=sid, name="Wing acceptance", members=members, reason=choice["reason"],
                    decal=dict(asset=str(decal), view="车顶", width=420))

    camera = studio.model.fitted("车顶")
    raw_before, before = window_snapshot(studio, run, "01-before", camera)
    assert not studio.layers and not studio.groups and not studio.undo_stack
    dismissed = await call("live_propose", expected_revision=initial["revision"], **proposal)
    assert dismissed["status"] == "pending"
    assert studio.live.reject_button.instate(["!disabled"])
    studio.live.reject_button.invoke()
    rejected = await state()
    assert rejected["last_proposal"]["id"] == dismissed["id"]
    assert rejected["last_proposal"]["status"] == "rejected" and not studio.layers and not studio.groups

    offered = await call("live_propose", expected_revision=rejected["revision"], **proposal)
    pending = await state()
    assert pending["pending"]["id"] == offered["id"] and not studio.layers and not studio.groups
    raw_pending, waiting = window_snapshot(studio, run, "02-pending", camera)
    # The confirmation banner changes canvas height. Compare the same camera and actual paint colour.
    assert np.array_equal(waiting, before) and pink_count(raw_pending) == pink_count(raw_before) and not studio.undo_stack
    before_orbit = edit_context(studio)
    for kind, x, y in (("<ButtonPress-3>", 280, 200), ("<B3-Motion>", 315, 160), ("<ButtonRelease-3>", 315, 160)):
        studio.canvas.event_generate(kind, x=x, y=y)
    rotated = await state()
    assert rotated["revision"] == pending["revision"] and rotated["pending"]["id"] == offered["id"]
    at_accept = edit_context(studio)
    assert at_accept["camera"] != before_orbit["camera"]
    assert studio.live.accept_button.instate(["!disabled"])
    studio.live.accept_button.invoke()
    applied = await state()
    deadline = asyncio.get_running_loop().time() + 50
    while applied["pending"] and asyncio.get_running_loop().time() < deadline:
        await asyncio.sleep(.1)
        applied = await state()
    assert applied["last_proposal"]["id"] == offered["id"] and applied["last_proposal"]["status"] == "applied"
    assert set(studio.groups[proposal["name"]]) == set(members) and len(studio.layers) == len(studio.undo_stack) == 1
    raw_after, after = window_snapshot(studio, run, "03-accepted", camera)
    changed = np.any(after != before, axis=2)
    assert pink_count(raw_after) > pink_count(raw_before) + 20 and pink_count(after) > pink_count(before) + 20
    assert changed.sum() >= 20 and applied["revision"] != rejected["revision"]
    assert studio.undo_button.instate(["!disabled"])
    studio.undo_button.invoke()
    undone = await state()
    assert not studio.layers and not studio.groups and not studio.undo_stack
    restored = edit_context(studio)
    assert restored == at_accept, (restored, at_accept)
    raw_undone, recovered = window_snapshot(studio, run, "04-undone", camera)
    assert np.array_equal(recovered, before) and pink_count(raw_undone) == pink_count(raw_before)

    # An artist's partially named multi-selection must survive both undo and redo.
    button(studio.window, "组合选区").invoke()
    studio.group_entry.insert(0, "机翼草稿")
    draft_state = await state()
    draft_context = edit_context(studio)
    assert draft_context["draft"] == [selected] and draft_context["name"] == "机翼草稿"
    group_offer = await call("live_propose", session_id=sid, expected_revision=draft_state["revision"],
                             name="组合复核", members=members)
    studio.live.accept_button.invoke()
    grouped = await state()
    assert grouped["last_proposal"]["id"] == group_offer["id"] and "组合复核" in studio.groups
    group_context = edit_context(studio)
    studio.undo_button.invoke()
    assert edit_context(studio) == draft_context and not studio.groups
    studio.redo_button.invoke()
    assert edit_context(studio) == group_context and "组合复核" in studio.groups
    studio.undo_button.invoke()
    assert edit_context(studio) == draft_context
    current = await state()
    obsolete = await call("live_propose", expected_revision=current["revision"], **proposal)
    button(studio.window, "整车").invoke()
    new_scope, _ = hit_wing(studio, "wing_l")
    stale = await state()
    assert stale["last_proposal"]["id"] == obsolete["id"] and stale["last_proposal"]["status"] == "stale"
    assert stale["pending"] is None and stale["revision"] != current["revision"] and stale["scope"] == new_scope
    response = await session.call_tool("live_propose", dict(proposal, expected_revision=current["revision"]))
    assert response.isError and not studio.groups and not studio.layers
    assert not callback_errors, callback_errors
    record = {"vehicle": initial["vehicle_name"], "model": str(studio.model.vehicle.model),
              "renderer": studio.viewport.ctx.info["GL_RENDERER"], "selected": selected, **click,
              "relations": analysis["relations"], "suggestions": suggestions, "chosen": choice,
              "fixed_camera": list(camera), "fixed_size": [960, 600],
              "fixed_changed_pixels": int(changed.sum()), "fixed_undo_delta": int(np.any(recovered != before, axis=2).sum()),
              "actual_viewport_pink_pixels": dict(before=pink_count(raw_before), pending=pink_count(raw_pending),
                                                  accepted=pink_count(raw_after), undone=pink_count(raw_undone)),
              "before_orbit": before_orbit, "at_accept": at_accept, "after_undo": restored,
              "orbit_kept_pending": True, "draft_restored_after_undo_redo": draft_context,
              "new_selection_that_invalidated_proposal": new_scope,
              "statuses": [rejected["last_proposal"]["status"], pending["pending"]["status"],
                           applied["last_proposal"]["status"], stale["last_proposal"]["status"]],
              "stale_revision_rejected": response.isError}
    (run / "evidence.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"PASS {initial['vehicle_name']}, {len(adjacent)} adjacent panels, {len(suggestions)} suggestions, "
          f"{int(changed.sum())} changed pixels, exact undo; evidence: {run}", flush=True)


async def check():
    cache = ROOT / "work/white_model_cache/vehicles"
    configs = sorted(cache.glob("bf-109b_2-*/vehicle.json"))
    if not configs:
        raise FileNotFoundError("This acceptance run needs the prepared Bf 109 B-1 cache")
    run = ROOT / "work/live_studio_acceptance" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    run.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="livery-live-test-") as registry:
        os.environ["LIVERY_STUDIO_SESSION_DIR"] = registry
        window = tk.Tk()
        callback_errors = []
        window.report_callback_exception = lambda cls, error, trace: callback_errors.append(repr(error))
        try:
            studio = Studio(window, Model(Vehicle(configs[-1])))
            window.geometry("1240x820+16+20")
            window.update()
            selected, click = hit_wing(studio, "wing_r", run)

            async def pump():
                while True:
                    window.update()
                    await asyncio.sleep(.015)

            pump_task = asyncio.create_task(pump())
            try:
                params = StdioServerParameters(command=sys.executable, args=[
                    "-B", "-X", "utf8", str(ROOT / "studio.py"), "--mcp", "--output-dir", str(run / "outputs")
                ], env={"LIVERY_STUDIO_SESSION_DIR": registry})
                with (run / "server.log").open("w", encoding="utf-8") as log:
                    async with stdio_client(params, errlog=log) as (reader, writer), ClientSession(reader, writer) as session:
                        await exercise(session, studio, run, selected, click, callback_errors)
            finally:
                pump_task.cancel()
                with suppress(asyncio.CancelledError):
                    await pump_task
        finally:
            window.destroy()


if __name__ == "__main__":
    asyncio.run(check())
