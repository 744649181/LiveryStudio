# LiveryStudio · 战争雷霆智能涂装工作台

在 Windows 上直接给三维模型排布图案，检查跨面接缝，保存分层工程，导出游戏涂装。自带 PLZ-05 模板和 8 份可编辑方案。试用自带示例无需连接模型服务。

**[下载 Win64 便携版](https://github.com/744649181/LiveryStudio/releases/latest)** · [版本记录与 Python 包](https://github.com/744649181/LiveryStudio/releases) · [贡献指南](CONTRIBUTING.md) · [许可范围](NOTICE.md)

![工作台中的贴图定位、图层与羽化调节](docs/workbench.png)

## 第一次使用

1. 在 Releases 下载名称带 `Win64` 的 ZIP，完整解压到可写文件夹，双击 `战争雷霆涂装工作室.exe`。保留同级资源目录。
2. 从「文件」打开「明昼试验机」21 层示例。选择右侧图层，拖动图案或调节羽化，在模型上查看变化。
3. 修改后先另存工程，再用「导出发布包」生成文件。只想预览时，无需写入游戏目录。

程序通过本机回环地址连接引擎。重复启动会尝试唤醒同一个工作台窗口。短暂断线时请保留当前窗口，待重新连接后再保存。关闭前请主动保存工程。

## 从源码启动

建议使用 Windows x64、带 Tk 的 64 位 Python 3.10 或更新版本、Node.js 24、pnpm 11 和支持 WebGL2 的 Edge 或 Chrome。在仓库根目录用 PowerShell 执行以下命令。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-studio.txt
pnpm --dir web install --frozen-lockfile
pnpm --dir web run build
.\start.cmd
```

前端源码位于 [web/src](web/src)，构建后由 [本机引擎](tools/engine_server.py) 加载 `web/dist`。修改前端后请重新构建。需要单独启动引擎时可用 `.\start.cmd --engine`，在浏览器打开终端输出的地址。

## 示例与扩展

- [7 份投影方案](preview/projection) 包括明昼试验机、青玉行云、元素排布、炮塔转角、部件镜像、祀主题和祀与武陵。另有 [炮塔面板排图](preview/分块/炮塔面板排图示例.json)。打开工程时保留素材与模型相对路径。
- [导入其他载具](docs/other_vehicle.md) 需要本机游戏资源和单独准备的提取工具。自带示例可独立使用。
- [Agent 适配器](community/livery-studio) 可选。使用 Python 版时，向同一环境安装 `requirements-agent.txt`，通过 `.\start.cmd --mcp` 启动。插件单独维护版本号。不要把真实密钥填进源码或示例配置。

## 构建 Win64 发行包

先构建前端，按[载具导入说明](docs/other_vehicle.md)准备外部后端，并确保构建环境可导入后端所需的依赖。使用新的输出目录，避免覆盖已有版本。

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller zstandard
.\.venv\Scripts\python.exe -X utf8 -m PyInstaller --workpath work/portable_build/pyi --distpath release/local-build tools/studio.spec
```

发布前请核对随包第三方声明，按[贡献指南](CONTRIBUTING.md)执行对应测试。正式压缩包在 GitHub Releases 提供，仓库中的源码下载包需自行构建前端。

## 贡献与许可

欢迎 Fork 后向 `main` 提交 PR。请阅读[贡献指南](CONTRIBUTING.md)和[安全报告说明](SECURITY.md)。

**[MIT](LICENSE) 仅覆盖原创程序代码。** 游戏内容、美术、模型、示例设计及第三方组件保留各自权利，详见 [NOTICE](NOTICE.md)。本项目为独立社区工具。
