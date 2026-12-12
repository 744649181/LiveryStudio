---
name: livery-design
description: 用本地涂装工作室的 MCP 工具在带 UV 的载具或示例面板上选区、排布贴花、烘焙并检查贴图。适用于初版布局、跨接缝设计和根据回贴图改稿。
---

# 载具涂装设计

用户指着已打开的工作室说“这一块”时，用 `live_windows` 找到对应窗口，用 `live_selection` 读取窗口中尚未保存的选区与 revision。若有多个同车型窗口且用户指的是哪一个无法确定，按窗口标题或工程名辨认。用 `live_analyze` 返回该选区的共边邻板、UV 重叠和可用组合；看几何关系决定是保护独立净面还是连成跨折角的色带。把确定的成员、理由及可选贴花用 `live_propose` 送回原窗口。窗口主人确认后才会应用，再读窗口状态核对结果。选区已变时重新取读，保留用户手动选择。离线编辑使用下面的方案文件流程。

从用户给定的方案或 `list_vehicles` 返回的载具开始。需要演示时，使用双面板样例和原创色带；准备公开分享时，优先选择可以随包分发的模型、模板和贴花。单凭参考图的下载地址无法判断分发范围。

先确定观众从哪个角度看、什么应当第一眼被认出。用 `list_regions` 或 `suggest_regions` 找候选面板，再用 `describe_region` 取实际 ID、几何关系及 `uv_coverage`，用 `preview_region` 从整车确认落点。把眼睛、文字和车牌放在几个主要机位都看得见的连续面上，把可分割的装饰留给接缝或活动件。

相邻钢板可能分落不同 UV 岛，分开的零件也可能共用纹素。看 `shared_with_outside_texels` 和可独立写入的范围。跨缝的斜带可以用组合分区投影，左右需正读的文字分别排版。遇到共享纹素时，优先选独立区域，或选两处都适合的对称图案。

编辑前记下 `inspect_project`（或 1.0 工程的 `inspect_project_v3`）返回的 revision。用 `apply_edits` / `apply_edits_v3` 将操作写入新方案或自包含 `.livery` 工程目录，保留原件供对照。1.0 工作台支持作用域文件夹（`add_folder`）、参数化文字/标牌层（`add_text`）、几何色带/警示纹层（`add_shape`）、底漆纯色染色/吸管容差换色/HSL 调色层（`add_fill_recolor`）、5 种混合模式、铆钉明暗回叠（`detail_preserve`）、四边裁切与羽化（`crop` / `feather`）以及 Dagor `_n` 材质质感预设（`material`）。

排布立绘或标语前，优先调用 `recommend_clean_placements` 与 `score_placement` 量化评估核心区（如五官框 `focus_box` 或文字区）在多机位下的遮挡率、表面平整度、跨 UV 岛接缝穿透率、共享纹素与有效像素密度，确保“五官与字心落净面，衣摆与底板过接缝”。在实时连接的 1.0 窗口中，可使用 `live_propose_batch` 一次推送多步组合提议供作者在 WebGL2 主视口实时预览并单步撤销，并用 `live_capture` 直接读取当前窗口画面。用 `bake_project` / `bake_project_v3` 烘焙后，再用 `read_proof` 打开同机位回贴 PNG 核验。区分离线回贴、文件安装和游戏机库实看；只报告已经获得的那一级证据。
