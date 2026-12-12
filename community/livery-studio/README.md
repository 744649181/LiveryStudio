# 涂装工作室 Agent 插件 1.2.1

这是与 1.2.1 智能涂装工作台配套的独立 MCP 插件，适用于 Codex 和 Claude Code。可以查看模型面板、检查共享 UV、给落点评分、预览提案和读取视口画面，也可编辑与烘焙 `.livery` v3 工程和旧版 JSON 方案。自带的两个色板、底色和透明斜纹全部为这个示例绘制。双面板模型用来练习，与游戏车型无关。

## 解压和准备 Python

完整解压 ZIP，保留目录结构。打开包含 `.agents` 和 `plugins` 的解压目录，以下 PowerShell 命令均在此执行。进入实际使用客户端的同一 Python 环境，确保客户端可通过 PATH 启动名为 `python` 的 Python 3.10 或更高版本。

```powershell
python -m pip install -r ./plugins/livery-studio/requirements-agent.txt
python -c "import mcp, numpy, PIL, moderngl; print('ready')"
```

使用虚拟环境时，从已激活该环境的终端启动客户端。这个压缩包提供 Python 源码和依赖清单，首次安装依赖需要可用的软件包源。

## 在客户端加载

**Codex。** ZIP 根目录是本地插件目录源。从该目录运行以下命令，随后新开会话，在插件中选用 `livery-studio`。保留解压目录供后续刷新。[Codex 插件与本地目录](https://developers.openai.com/plugins/build/plugins) · [本地 stdio 启动占位符](https://developers.openai.com/plugins/deploy/desktop-only)

```powershell
codex plugin marketplace add .
codex plugin add livery-studio@livery-community
codex plugin list --marketplace livery-community
```

**Claude Code。** 以下命令为这次会话加载完整插件和技能。键入 `/mcp` 核对服务，输入 `/livery-studio:livery-design` 可调用设计技能。[Claude Code 插件测试](https://code.claude.com/docs/en/plugins) · [清单与插件内 stdio 服务](https://code.claude.com/docs/en/plugins/manifest-reference)

```powershell
claude --plugin-dir ./plugins/livery-studio
```

**独立注册服务。** 若旧客户端无法加载本地插件，或桌面客户端使用另一套 Python，可以在同一终端运行下面这组命令，向 Codex 写入本地 MCP 配置。它只连接工具。使用完整插件时请只保留一次注册。

```powershell
$liveryPython = (Get-Command python).Source
$liveryServer = (Resolve-Path ./plugins/livery-studio/server.py).Path
codex mcp add livery-studio -- $liveryPython -B -X utf8 $liveryServer
```

## 第一次试玩

如果工作室已打开，选择“表面分区 → 选面板”，点中模型上想画的部位。告诉 Agent：“读取我刚点的面板，分析邻板和共享 UV，建议保留单块还是并入相邻板，发到窗口让我确认。”新版工作室会显示待确认建议。确认后可用编辑器自己的撤销回到原状态。旧版窗口需要先保存，再用支持实时联动的工作室打开。

把下段文字直接交给已加载插件的 Agent。

> 先 list_vehicles。用 Two-panel studio sample 新建一个方案，放在 first/空白.json。列出真实面板 ID，从右侧看 panel_a 的选区，检查它和 panel_b 是否共享纹素。在 A 板用 examples/stripe.png 贴一条宽 360 像素的斜纹，另存 first/斜纹.json。分别烘焙空白和修改后的方案，再显示两个结果的右侧回贴，告诉我哪块变了。

应看到两块相邻色板。A 板出现黄色与浅色斜纹，B 板保持原来的底色。每个文件名和导出目录只能新建一次，重跑时把 `first/` 换成新名字。还可从随包的 `examples/first-stripe.json` 直接开始，调用 `inspect_project` 取得 revision，再让 Agent 改大小或角度。

默认输出到用户主目录的 `LiveryStudio/output`。以 `list_vehicles` 返回的 `output_dir` 为准，编辑方案、导出贴图和回贴都保存在那里。已有自己的载具时，用准备好的车辆 JSON 的绝对路径调用 `new_project`；模型需带 UV，OBJ 或兼容的 GLB、模板 TGA 与引用它们的 BLK 应保持相互匹配。自己的贴花用绝对路径传入，并保留素材原文件。要指定输出位置，可在独立注册启动命令的最后加 `--output-dir` 和目标目录的绝对路径。

## 源码版与 ZIP

项目检出目录中，`community/livery-studio` 保存清单、技能和演示素材，服务与几何代码在项目的 `tools` 下维护。运行 `python tools/package_livery_plugin.py` 会按白名单生成 ZIP，将同一份服务源码复制进插件。要共享插件本身，可复制解压后的整个 `plugins/livery-studio` 目录；要复用上面的 Codex 安装命令，请保留解压目录中的 `.agents`。

项目源码入口 `python studio.py --mcp --output-dir <目录>` 使用当前工作区准备好的载具。ZIP 包仅带双面板教学模型和贴花，编辑、烘焙由本地 Python 执行。游戏模型、角色美术、选车提取器和 Windows 图形工作室 EXE 都属于独立的工作区材料。这个候选包用于本地安装与反馈，尚未上架。
