"""English display strings. Model keys and artist-provided names stay in the project language."""
import re


TEXT = {
    "涂装工作室": "Livery Studio", "涂装工作室 · 启动": "Livery Studio · Home",
    "工作区": "Workspace", "本地工作台": "Local workspace", "开始创作": "Start creating",
    "创建与打开": "Create and open", "明昼试验机": "Daybreak prototype",
    "打开示例": "Open example", "示例预览不可用": "Example preview unavailable",
    "PLZ-05  ·  示例涂装方案": "PLZ-05  ·  Example livery",
    "设置": "Settings", "打开设置": "Open settings", "安全说明": "Safety information",
    "仅安装到 UserSkins · 安全说明": "Installs to UserSkins · Safety information",
    "文件": "File", "载具": "Vehicle", "视图": "View", "其他载具": "Other vehicles",
    "新建 PLZ-05 方案": "New PLZ-05 project", "打开已有方案…": "Open project…",
    "打开本地方案": "Open local project", "打开涂装方案": "Open livery project",
    "从本机游戏读取模型与贴图。": "Load models and textures from your local game.",
    "从游戏选车…": "Browse game vehicles…", "从游戏选车": "Browse game vehicles",
    "从游戏选车涂装": "Choose a game vehicle", "载具浏览器": "Vehicle browser",
    "导入载具…": "Import vehicle…", "打开方案": "Open project", "保存方案": "Save project",
    "烘焙导出": "Bake and export", "安装到游戏": "Install to game",
    "社区涂装": "Community skin", "社区涂装自定义": "Customize a community skin",
    "选择载具后，打开下载的 ZIP 或 BLK。": "Choose a vehicle, then open the downloaded ZIP or BLK.",
    "涂装预览": "Livery preview", "检查选区": "Inspect selection",
    "游戏安装目录": "Game installation folder", "浏览…": "Browse…", "扫描载具": "Scan vehicles",
    "搜索名称、类型或游戏 ID": "Search by name, type or game ID", "清除搜索": "Clear search",
    "载具名称": "Vehicle name", "类型": "Type", "游戏 ID": "Game ID", "返回": "Back",
    "开始涂装": "Open in studio", "导出白模 GLB…": "Export model as GLB…",
    "固定翼飞机": "Aircraft", "直升机": "Helicopter", "地面载具": "Ground vehicle", "舰艇": "Naval vessel",
    "请选择新的 GLB 文件": "Choose a new GLB file", "保存到新的 GLB 文件": "Save to a new GLB file",
    "白模 GLB": "Unpainted model (GLB)", "选择 War Thunder 安装目录": "Choose the War Thunder installation folder",
    "选区预览": "Selection preview", "贴图展开": "UV layout", "模型效果": "On model",
    "放大预览": "Enlarge preview", "收起面板": "Hide sidebar", "展开面板": "Show sidebar",
    "建议选区已在主视图高亮，确认后应用。": "The proposed surfaces are highlighted in the main view. Accept the proposal to apply it.",
    "选区对照": "Selection comparison", "建议选区": "Proposed selection", "已选表面": "Selected surfaces",
    "返回编辑": "Back to editor", "编辑范围": "Editing scope", "贴花与图层": "Decals & layers",
    "表面分区": "Surface groups", "选取模型表面": "Select a surface", "选面板": "Pick panel",
    "选 UV 岛": "Pick UV island", "组合选区": "Group selection", "保存分区": "Save group",
    "名称": "Name", "分区检查": "Inspect groups", "分区总览": "All groups", "UV 蒙版": "UV mask",
    "导出分区参考图": "Export group sheet", "导入素材": "Import artwork", "添加底纹": "Add pattern",
    "图层": "Layers", "上移": "Raise", "下移": "Lower", "复制": "Duplicate", "删除": "Delete",
    "沿车体中线镜像": "Mirror across the centreline", "图层属性": "Layer properties",
    "宽度 px": "Width (px)", "角度 °": "Angle (°)", "底纹 %": "Opacity (%)", "应用": "Apply",
    "回到投影视角": "Projection view", "重新放置": "Reposition", "套用选区": "Use selection",
    "三维视图": "3D view", "适配部件": "Frame part", "整车": "Whole vehicle",
    "Agent 选部件": "Pick for agent", "重做": "Redo", "撤销": "Undo",
    "查看导出贴图": "Preview baked textures", "整车投影": "Whole vehicle projection",
    "局部投影": "Local projection", "回读游戏贴图": "Baked textures", "选取": "Pick",
    "单击放置": "Click to place", "取消放置": "Cancel placement", "退出选取": "Exit selection",
    "保存分区并贴花": "Save group and add decal", "保存分区并加底纹": "Save group and add pattern",
    "未命名方案": "Untitled project", "贴花": "Decal", "底纹": "Pattern", "镜像贴花": "Mirrored decal",
    "镜像底纹": "Mirrored pattern", "已修改": "Modified", "未分区": "Ungrouped",
    "分块 UV 蒙版": "Surface UV mask", "导出蒙版 PNG": "Export mask PNG",
    "关闭": "Close", "分区参考图": "Group reference sheet", "涂装方案": "Livery project",
    "原尺寸灰度蒙版": "Full-resolution grayscale mask", "图像素材": "Image files",
    "材质": "Material", "组合": "Group", "网格": "Mesh", "面板": "Panel", "UV岛": "UV island", "UV 岛": "UV island",
    "自由轨道": "Free orbit", "右侧": "Right", "左侧": "Left", "车顶": "Top", "车首": "Front", "车尾": "Rear",
    "右前斜视": "Front right", "左后斜视": "Rear left", "顶面": "Top face", "底面": "Bottom face",
    "右侧面": "Right face", "左侧面": "Left face", "前向面": "Front face", "后向面": "Rear face",
    "拒绝提议": "Decline", "接受提议": "Accept proposal", "镜像": "Mirror",
    "载具配置或白模": "Vehicle config or model", "游戏涂装清单": "Skin manifest",
    "选择该载具官方 TGA 目录中的 .blk": "Choose the .blk in this vehicle’s template folder",
    "无法打开涂装工作室": "Unable to open Livery Studio", "参考图导出失败": "Could not export reference",
    "蒙版导出失败": "Could not export mask", "素材读取失败": "Could not read artwork",
    "保存失败": "Save failed", "当前方案已修改": "Unsaved changes", "保存当前方案后继续？": "Save this project before continuing?",
    "方案读取失败": "Could not open project", "载具读取失败": "Could not read vehicle",
    "导出失败": "Export failed", "导出完成": "Export complete", "无法打开导出目录": "Could not open export folder",
    "打开导出目录？": "Open the export folder?", "选择游戏目录后扫描。": "Choose the game folder, then scan.",
    "没有匹配的载具，换个关键词或清除搜索。": "No matching vehicles. Change or clear your search.",
    "此目录中没有可涂装的载具。": "No paintable vehicles found in this folder.",
    "双击载具，或在列表中按 Enter 开始涂装。": "Double-click a vehicle, or press Enter to start.",
    "检查游戏目录后重新扫描。": "Check the game folder and scan again.",
    "未找到 War Thunder 安装目录，请点「浏览…」选择。": "War Thunder was not found. Choose Browse to locate it.",
    "正在扫描游戏载具…": "Scanning game vehicles…", "已保留当前方案。": "Current project kept.",
    "正在打开涂装工作室…": "Opening Livery Studio…", "打开失败，可重新选择载具。": "Could not open this vehicle. Choose another to retry.",
    "正在导出白模…": "Exporting model…", "无法启动提取工具。": "Could not start the model reader.",
    "操作失败，可重新选择或扫描。": "Operation failed. Choose a vehicle or scan again.",
    "正在载入涂装方案…": "Loading project…", "正在载入载具白模…": "Loading vehicle model…",
    "正在准备涂装模板和原尺寸贴图…": "Preparing the skin template and original-size textures…",
    "正在核对模型上的可涂部件…": "Checking paintable parts…", "正在扫描游戏资源…": "Scanning game assets…",
    "正在读取已解包的载具清单": "Reading the cached vehicle list",
    "找不到游戏资源，请用 --game-dir 指定含 aces.vromfs.bin 和 content 的 War Thunder 目录。":
        "Game resources not found. Choose the War Thunder folder containing aces.vromfs.bin and content.",
    "请选择有效的游戏安装目录（须包含 aces.vromfs.bin 和 content）。":
        "Choose a valid game folder containing aces.vromfs.bin and content.",
    "面板按车体表面分块，UV 岛按贴图上的接缝分块。": "Panels follow the model surface. UV islands follow texture seams.",
    "还没有图层\n导入素材后，在模型上单击放置。": "No layers yet\nImport artwork, then click the model to place it.",
    "Shift + 滚轮缩放贴花   ·   Ctrl + 滚轮旋转": "Shift + scroll to resize   ·   Ctrl + scroll to rotate",
    "右键环绕  ·  中键平移  ·  滚轮变焦": "Right drag to orbit  ·  Middle drag to pan  ·  Scroll to zoom",
    "导入素材后，单击模型放置。要限定落点，可先到「表面分区」选面板或 UV 岛。":
        "Import artwork, then click the model to place it. Use Surface groups to restrict it to a panel or UV island.",
    "悬停可对照表面，右键拖动模型可旋转。": "Hover to compare surfaces. Right-drag the model to rotate.",
    "选中图层后可调整尺寸、角度和位置。": "Select a layer to adjust its size, angle and position.",
    "已取消放置。": "Placement cancelled.", "已退出分块选择。": "Exited surface selection.",
    "在车模上单击要讨论的面板，再请 Agent 分析当前选区。": "Click a panel on the model, then ask your agent to inspect the selection.",
    "该名称已有选区，请更换名称，或从部件列表选中原组合再编辑。": "This group name is taken. Rename it or select the existing group to edit.",
    "包含其他组合已占用的区域，请移除重叠块或按原名称编辑。": "Another group already uses part of this surface. Remove the overlap or edit the existing group.",
    "先选取一个面板或 UV 岛，再查看分区。": "Pick a panel or UV island to inspect its group.",
    "先选取一个面板或 UV 岛，再导出分区参考图。": "Pick a panel or UV island before exporting the group sheet.",
    "先选定一个范围，再从图层列表选择要套用的元素。": "Choose a scope, then select the layer to apply it to.",
    "已按所选范围裁切图层。": "Layer clipped to the selected scope.",
    "可输入名称并点「保存分区」，或直接按 Ctrl+S 保存方案。": "Name the group and choose Save group, or press Ctrl+S to save the project.",
    "已隔离所选分块。可放置素材、查看 UV 蒙版，或点「整车」回看。": "Selection isolated. Place artwork, inspect its UV mask, or choose Whole vehicle to go back.",
    "组合蒙版已排除与未选面共用的纹素。": "The group mask excludes texels shared with unselected faces.",
    "共用相同 UV 的表面会一起显色。": "Surfaces using the same UV coordinates share the colour.",
    "单击可涂表面放置素材，Esc 取消。": "Click a paintable surface to place the artwork. Esc cancels.",
    "此处没有可涂表面，请点选白模或切换编辑部件。": "No paintable surface here. Click the model or change the editing scope.",
    "该块没有唯一的镜像对应，已单侧放置。": "This surface has no unique mirror. Artwork was placed on one side.",
    "素材已放置。可拖动贴花，或在图层属性中输入角度和宽度。": "Artwork placed. Drag it on the model or edit its angle and width in Layer properties.",
    "宽度范围 1–3200 px，角度为有限数值，底纹透明度范围 1–100%。": "Width must be 1–3200 px, angle finite and pattern opacity 1–100%.",
    "组合内需要同时包含配对的左右分块。": "Include both mirrored surfaces in the group.",
    "该块没有唯一的镜像对应，可在另一侧单独选块。": "This surface has no unique mirror. Pick the opposite surface separately.",
    "请先放置素材。": "Place artwork before exporting.", "正在烘焙 UV 并回读游戏贴图…": "Baking UVs and checking the exported textures…",
    "已拒绝 Agent 提议。": "Agent proposal declined.", "正在检查提议贴花的实际 UV 落点…": "Checking the proposed decal against the actual UVs…",
    "当前方案或选区已变化，请重新获取选区并提出建议。": "The project or selection changed. Read the selection again before proposing an edit.",
    "贴花在目标分区没有可绘制像素，请调整选区、素材或视角": "The decal covers no paintable pixels. Adjust the scope, artwork or view.",
    "几何检查找到唯一的对侧面板，可将两侧一起纳入编辑范围。": "Geometry identifies a unique opposite panel. Both sides can be grouped for editing.",
    "当前选区与这个已命名分区重叠，可以在原分区上添加贴花。": "The selection overlaps this named group. A decal can be applied to the existing group.",
}

# Match complete status messages. Captures can be artist-provided filenames or paths.
PATTERNS = [
    (r"共 (\d+) 辆", "{0} vehicles"), (r"匹配 (\d+) / (\d+) 辆", "{0} of {1} vehicles"),
    (r"正在准备 (.+)…", "Preparing {0}…"), (r"载具配置文件缺失：(.+)", "Missing vehicle config: {0}"),
    (r"正在提取 (.+) 的外观和 UV…", "Reading the model and UVs for {0}…"),
    (r"正在读取 (.+)", "Reading {0}"), (r"使用已有涂装模板：(.+)", "Using skin template: {0}"),
    (r"正在从游戏提取 (.+) 的原尺寸涂装贴图", "Reading original-size textures for {0}"),
    (r"游戏资源中缺少贴图 (.+)", "Missing game texture: {0}"),
    (r"(\d+) 个网格", "{0} meshes"), (r"图层\s*·\s*(\d+)", "Layers · {0}"),
    (r"(\d+) 个面板 · (\d+) 个 UV 岛", "{0} panels · {1} UV islands"),
    (r"此处共用贴图 · (\d+) 个面板 · (\d+) 个 UV 岛", "Shared UVs · {0} panels · {1} UV islands"),
    (r"面板 (\d+) / (\d+)\s*↔\s*UV 岛 (\d+) / (\d+)", "Panel {0} / {1}   ↔   UV island {2} / {3}"),
    (r"单击彩色表面选择(面板|UV岛)，灰色不可选。右键环绕，Esc 取消。", "Click a coloured surface to select a {0}. Right-drag to orbit. Esc cancels."),
    (r"点选(面板|UV岛)加入或移除，灰色不可选。已选 (\d+) 块。", "Click a {0} to add or remove it. {1} surfaces selected."),
    (r"已选 (\d+) 块。可切换面板／UV 岛，或点「保存分区」。", "{0} surfaces selected. Switch between panels and UV islands, or choose Save group."),
    (r"整车共 (\d+) 个分区。白色为未分区表面，点击色块可编辑，右键可环绕。", "{0} groups. White surfaces are unassigned. Click a colour to edit. Right-drag to orbit."),
    (r"已应用 Agent 提议「(.+)」，可撤销。", "Applied agent proposal “{0}”. Undo is available."),
    (r"已载入 (.+)，共 (\d+) 个分区、(\d+) 个图层。", "Loaded {0} with {1} groups and {2} layers."),
    (r"已导出到 (.+)。当前显示回读的游戏贴图。", "Exported to {0}. Showing baked textures."),
    (r"已导出到 (.+)", "Exported to {0}"), (r"分区参考图已导出到 (.+)", "Group sheet exported to {0}"),
    (r"已导出原尺寸分块蒙版：(.+)", "Full-resolution mask exported to {0}"), (r"已保存到 (.+)", "Saved to {0}"),
    (r"像素范围 (.+?)\s*·\s*金色为可写区域", "Pixel bounds {0} · Gold indicates writable areas"),
    (r"(.+) · (\d+) × (\d+) px · 全选区 (\d+) 面 / (\d+) 岛", "{0} · {1} × {2} px · {3} faces / {4} islands"),
    (r"投影到 (.+?)\s+·\s+(.+)", "Projected onto {0} · {1}"), (r"(\d+) 块", "{0} surfaces"),
    (r"组合（(\d+) 块）", "Group ({0} surfaces)"),
    (r"提议无法应用：(.+)", "Could not apply proposal: {0}"),
    (r"本地 Agent 连接未启动：(.+)", "Local agent connection could not start: {0}"),
    (r"该面板与选区共用 (\d+) 条网格边，适合跨折角的色带。", "This panel shares {0} mesh edges with the selection. Try a stripe across their seam."),
    (r"保留选中的块或部件内的主面板。当前选区有 (\d+) 个纹素与区外共用，命名组合烘焙会保护区外。",
     "Keep this panel independent. {0} texels overlap the rest of the texture. A named group protects those areas when baking."),
    (r"Agent 提议 · (.+?)（(\d+) 块）\s*(.*)", "Agent proposal · {0} ({1} surfaces)  {2}"),
    (r"贴花 (.+?) · (.+?) · (\d+) px", "Decal {0} · {1} · {2} px"),
]
PATTERNS = [(re.compile(pattern), template) for pattern, template in PATTERNS]
COUNTED_NOUN = re.compile(r"(\{(\d+)\}) (UV islands|panels|surfaces|meshes|layers|groups|vehicles|faces|islands|edges|texels)\b")


def english(value):
    if value in TEXT:
        return TEXT[value]
    if not re.search(r"[\u3400-\u9fff]", value):
        return value
    if "\n" in value:
        return "\n".join(english(line) for line in value.split("\n"))
    prefix, sep, name = value.partition("/")
    if sep and prefix in ("组合", "网格", "材质", "面板", "UV岛"):
        if prefix in ("面板", "UV岛"):
            parts = name.rsplit(" · ", 2)
            if len(parts) == 3:
                parts[1] = TEXT.get(parts[1], parts[1])
                name = " · ".join(parts)
        return TEXT[prefix] + sep + name
    for pattern, template in PATTERNS:
        match = pattern.fullmatch(value)
        if match:
            values = tuple(TEXT.get(group, group) for group in match.groups())
            def singular(noun):
                placeholder, index, plural = noun.groups()
                if values[int(index)] != "1":
                    return noun[0]
                return placeholder + " " + ("mesh" if plural == "meshes" else plural[:-1])
            return COUNTED_NOUN.sub(singular, template).format(*values)
    # Only translate known tokens in display labels. Preserve paths and custom group names.
    if " · " in value:
        return " · ".join(english(piece.strip()) for piece in value.split(" · "))
    return value
