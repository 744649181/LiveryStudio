# 参与 LiveryStudio

欢迎修复缺陷、完善中文和英文交互、补充回归测试。报告问题时，请写明工作台版本、Windows 版本、启动方式、最少复现步骤和期待结果。涉及密钥或私人数据时，请使用[私密报告渠道](SECURITY.md)。

## 从 Fork 到合并

1. Fork 仓库，从最新的 `main` 创建自己的分支。大幅改变工程格式、默认行为或新增依赖前，建议先开 Issue 讨论。
2. 一个 PR 只解决一个问题。标题写清影响范围和用户能看到的变化，例如 `fix(启动): 复用已有窗口时保留本地引擎`。
3. 使用[提交模板](.github/PULL_REQUEST_TEMPLATE.md)说明原因、实现、验证结果和兼容性。界面变化请附脱敏截图，改动可见文字时同时检查中英文。涉及工程写入时，说明旧工程如何打开、取消操作能否保留原文件。
4. 通过 Fork 向本仓库的 `main` 提交 PR。不完整的修改可以先提交为 Draft。收到审阅意见后继续推送到原分支。
5. 常规 PR 需要 1 名有审阅权限的维护者批准，代码更新后先前的批准失效。合并前解决所有审阅讨论。主分支禁止直接推送、强制推送和删除。单人维护时，仓库管理员仅可通过 PR 使用例外权限，请在 PR 中记录原因和验证结果。

## 验证改动

先按 [README](README.md) 搭好环境，从项目根目录运行与改动有关的检查。请贴实际命令和结果，未测的部分写明原因。

| 改动 | 建议检查 |
| --- | --- |
| 启动和窗口生命周期 | `python -X utf8 tools/test_studio_start.py`。另用解压后的 EXE 复测首次启动、重复启动及关窗后重开。 |
| 前端 | `pnpm --dir web run build`。安装 Playwright 并使 Node 可解析该模块后，用 Edge 运行 `node tools/test_workbench_ui.cjs "<工作台 EXE 路径>"`。 |
| 接口、工程、DDS、烘焙 | 构建前端后运行 `python -X utf8 tools/test_engine_server_e2e.py`、`python -X utf8 tools/test_v3_engine.py` 和 `python -X utf8 tools/test_dds.py`。GPU 测试要求可用的图形环境。 |
| 模型、自主创作和设置 | `python -X utf8 tools/test_studio_model.py`、`python -X utf8 tools/test_studio_autodesign.py` 与 `python -X utf8 tools/test_studio_preferences.py`。使用本机模拟服务和临时目录。 |
| 打包 | `python -X utf8 tools/test_portable.py "<Win64 ZIP 路径>"`。在有交互桌面的 PowerShell 7.4 或更新版本运行 `pwsh -NoProfile -File tools/test_desktop_start.ps1 -Exe "<工作台 EXE 路径>"`。 |

## 文件与授权

- 请勿提交密钥、会话、用户目录、个人图库、游戏安装目录、录屏中的账号信息或私有服务地址。不要直接上传工作区、用户设置或完整日志。提交前检查 `git diff --cached` 和分支中的历史提交。
- 使用临时目录或副本运行写入测试。避免测试修改真实游戏目录和个人作品。
- 仓库保留源码、构建配置和随包工程。安装目录、构建输出及正式发行压缩包不进 PR。
- 提交原创程序代码即表示同意按 [MIT](LICENSE) 许可该部分代码。第三方内容需说明来源、许可与分发依据。美术素材和游戏内容的权利边界见 [NOTICE](NOTICE.md)。
