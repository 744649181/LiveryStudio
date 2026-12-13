# LiveryStudio · 战争雷霆智能涂装工作台

<p>
  <a href="https://744649181.github.io/LiveryStudio/"><strong>🌐 产品介绍主页 (Live Product Showcase)</strong></a> ·
  <a href="https://github.com/744649181/LiveryStudio/releases/latest"><strong>📦 下载 Win64 便携版 (v2.0.0)</strong></a> ·
  <a href="https://github.com/744649181/LiveryStudio/releases">版本记录与 Python 包</a> ·
  <a href="CONTRIBUTING.md">贡献指南</a> ·
  <a href="NOTICE.md">许可范围</a>
</p>

在 Windows 上直接对三维车模排布图案、通过拓扑智能选件防止共享 UV 串色、使用内置大模型完成整车自主创作与四视图烘焙复核，并一键导出 4K `TGA` / `DDS` 游戏涂装包。自带 `PLZ-05` 模板与「明昼试验机」（21 层）等 8 份可编辑分层工程，**无需配置模型密钥或安装游戏即可开箱体验全部 3D 编辑与烘焙流程**。

![LiveryStudio 2.0 · 3D 与 UV 实时双联工作台及 21 层明昼试验机示例](docs/workbench.png)

---

## 核心特性（v2.0.0）

| 模块 | 能力摘要 |
| --- | --- |
| **✨ AI 自主创作 2.0** | 接入自有 OpenAI（Chat Completions / Responses）或 Anthropic（`x-api-key` / `Bearer`）接口，本地分析车模净面、选区统计与主图配色，经一次整车规划与最多两轮复核生成独立可编辑文件夹；结合渲染 Alpha 透明区域与跨机位 3D 表面自动错开主图、铭牌与双侧正读编号，支持 `Ctrl+Z` 单步完整撤销。 |
| **🎯 3D ↔ UV 实时双联与 4K PBR** | 左屏 WebGL2 三维车模自由环绕拖拽贴花、调节法线防拉丝衰减与四边羽化，右屏同步核对 2D UV 贴图岛边界；ModernGL GPU 烘焙器支持 4K 超清输出与 Dagor `_n` 法线贴图光滑度 / 金属度合成（无损保留原车铆钉法线 `G/A` 通道）。 |
| **🟣 紫蓝智能选件与防串色** | 单击任意装甲表面，自动按几何共边、朝向法线与 UV 独占率生成对称配对、同向整面、共边延展与完整 UV 岛方案；保存为命名组合分区后自动抠除区外共享纹素。 |
| **🧩 二维 DDS 工坊与离线抠图** | 原生支持 `RGBA8`、`BGRA8`、`BGRX8`、`DXT1/3/5` 及 11 种 DX10 编码（`BC1–BC7`）二维 DDS（最高 `8192×8192`）导入与原字节归档；内置 RGBA / RGB / Alpha 通道检视、离线免费边缘连通抠图、痛车白边与和谐五色提取，整车导出可选 `TGA`、`DDS · RGBA8`（无损）或 `DDS · DXT5`。 |
| **🌐 中英双语与单实例重连** | 状态栏右下角即时切换「跟随系统 / 简体中文 / English」；桌面单实例唤醒已有窗口，引擎短暂断线自动重连并保留未同步编辑。 |

<table>
  <tr>
    <td width="50%">
      <img src="docs/site/ai-autodesign.png" alt="AI 自主创作四视图实测校样与层间无覆盖核验" />
      <p align="center"><sub><strong>AI 自主创作 2.0</strong> · 四视图 GPU 烘焙校样、主图与铭牌自动避让及「表面可见 / 层间覆盖」分项核验</sub></p>
    </td>
    <td width="50%">
      <img src="docs/site/smart-select.png" alt="紫蓝智能选件多方案实时预览" />
      <p align="center"><sub><strong>紫蓝智能选件</strong> · 对称配对、同向整面、共边延展与无接缝 UV 岛实时悬停预览</sub></p>
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="docs/site/dds-workshop.png" alt="二维 DDS 通道精修与离线抠图工坊" />
      <p align="center"><sub><strong>二维 DDS 与立绘精修工坊</strong> · RGBA/RGB/Alpha 通道检视、离线边缘连通抠图与和谐配色提取</sub></p>
    </td>
    <td width="50%">
      <img src="docs/workbench.png" alt="3D 与 UV 双联视口及 21 层非破坏性图层树" />
      <p align="center"><sub><strong>3D ↔ UV 双联与 v3 图层树</strong> · 文件夹作用域裁剪、A/B 快照对比与一键烘焙回读校样</sub></p>
    </td>
  </tr>
</table>

---

## 快速开始（免安装便携版）

1. 前往 [Releases](https://github.com/744649181/LiveryStudio/releases/latest) 下载 `LiveryStudio-2.0.0-Win64.zip`，完整解压到可写文件夹，双击 `战争雷霆涂装工作室.exe`（保留同级资源目录）。
2. 从顶部「文件」菜单打开「明昼试验机」21 层示例，切换「3D↔UV 双联」或拖动图层与羽化滑块实时查看三维变化。
3. 如需体验 **AI 自主创作**，在顶部齿轮「工作台设置 → 自定义大模型」填写供应商接口与模型 ID（API Key 由当前 Windows 用户通过 DPAPI 加密保存在本机；图片发送默认关闭，按需勾选视觉复核）。
4. 编辑完成后先另存 `.livery` 自包含工程，再通过「导出发布包」输出 `TGA` / `DDS` 涂装压缩包或离线 3D 展厅。关闭窗口前请主动保存工程。

---

## 从源码启动

建议使用 Windows x64、带 Tk 的 64 位 Python 3.10+、Node.js 22+、pnpm 10+ 和支持 WebGL2 的 Edge 或 Chrome。在仓库根目录用 PowerShell 执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-studio.txt
pnpm --dir web install --frozen-lockfile
pnpm --dir web run build
.\start.cmd
```

前端源码位于 [web/src](web/src)，构建产物 `web/dist` 由 [本机几何与烘焙引擎](tools/engine_server.py) 同源托管。需要单独启动本地服务时可执行 `.\start.cmd --engine`，并在浏览器打开终端输出的地址。

---

## 内置示例、载具扩展与 MCP 插件

- **8 份可编辑工程**：[7 份整车投影方案](preview/projection)（明昼试验机、青玉行云、元素排布、炮塔转角、部件镜像、祀主题、祀与武陵）及 [炮塔面板排图示例](preview/分块/炮塔面板排图示例.json)，打开时自动无损升级至 v3 分层树。
- **导入其他载具**：按 [其他载具准备说明](docs/other_vehicle.md) 配置本机游戏目录与外部提取工具后，可直接从游戏扫描并缓存任意坦克、战机或舰艇白模与贴图模板。
- **Codex / Claude Code 外部联动**：除内置大模型外，Python 环境安装 `requirements-agent.txt` 后可通过 `.\start.cmd --mcp` 启动 MCP stdio 服务，配套说明见 [community/livery-studio](community/livery-studio)。请勿将真实密钥写入源码或示例配置。

---

## 构建便携发行包

先构建前端 `web/dist`，按 [载具导入说明](docs/other_vehicle.md) 准备外部提取后端，并在新的输出目录执行 PyInstaller 打包与异地解压验收：

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller zstandard
.\.venv\Scripts\python.exe -X utf8 -m PyInstaller --workpath work/portable_build/pyi --distpath release/local-build tools/studio.spec
.\.venv\Scripts\python.exe -X utf8 tools/test_portable.py "release/local-build/战争雷霆涂装工作室-2.0.0-Win64.zip"
```

---

## 贡献与许可

欢迎 Fork 后向 `main` 提交 PR，提交前请阅读 [贡献指南](CONTRIBUTING.md) 与 [安全报告说明](SECURITY.md)。

**[MIT 许可证](LICENSE) 仅覆盖本项目原创程序代码。** 游戏内容、美术素材、模型、示例设计及第三方组件保留各自权利，详见 [NOTICE](NOTICE.md)。本项目为独立社区工具，与游戏发行商无官方隶属关系。
