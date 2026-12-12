# 导入其他载具

排布工具本身与载具无关：白模、UV 岛、烘焙和回贴都从导出的模型与官方贴图读取，
换车只需要换一份配置和文件。

## 扫描安装目录并选车

双击项目根目录的 `start.cmd`，点击顶部当前车型名称（初始为 PLZ-05），选择「从本机《战争雷霆》扫描选车…」。窗口从游戏载具配置读取名称、类型和 ID，并与本机安装的外观资源匹配。按车名或 ID 筛选列表，选中具体车型后点「载入」。工作室会提取模型、准备贴图模板并载入编辑器。已有本车型的游戏或项目涂装模板时优先复用，否则从游戏资源生成。索引和载具文件保存在 `work/white_model_cache/`，已保存的涂装方案会引用其中的载具文件。

命令行同样可以在项目根目录运行。`--catalog` 输出带游戏 ID、名称、类型及模型名的 JSON，`--prepare` 返回能直接传给工作室的配置路径。单独导出 GLB 时使用新的文件名。

    python tools/extract_white_model.py --list PLZ-05
    python tools/extract_white_model.py --catalog
    python tools/extract_white_model.py --prepare cn_plz_05
    python tools/extract_white_model.py --model plz_05 --out export/white_models/PLZ05_LOD0.glb

安装在自选目录时，可在窗口中浏览，或在命令中加 `--game-dir "D:\steam\steamapps\common\War Thunder"`。也可以通过环境变量 `WT_GAME_DIR` 指定默认目录。「导出白模」可单独保存带网格、UV 和材质槽的静态 GLB。

本工作区已配好 Windows 解包环境。迁移到新电脑时，在项目根目录用 PowerShell 运行以下命令。上游的 `run.bat` 会安装解包依赖、`wt_ext_cli.exe` 和 `texconv.exe`，首次启动后可关闭上游窗口，回到本工作室选车。已有完整安装时也可将 `WT_ASSET_EXPLORER` 指向包含 `wtx/`、`dae_core/`、`lib/` 及上述程序的后端根目录。工具优先使用后端的 `.venv`，其次使用项目里的 `.tmp_wt/venv`，两者都没有时使用当前 Python。涂装工作室使用项目 README 中的 Python 环境。[WT Asset Explorer 上游源码](https://github.com/NotNekroz/wt-asset-explorer/tree/99c794ab102785c39e628033a09bf4ff18dbe64e)

    git clone https://github.com/NotNekroz/wt-asset-explorer.git .tmp_wt/wt-asset-explorer
    git -C .tmp_wt/wt-asset-explorer checkout 99c794ab102785c39e628033a09bf4ff18dbe64e
    .\.tmp_wt\wt-asset-explorer\run.bat

## 手动导入时需要的文件

以坦克为例，每辆车准备三个东西：

| 内容 | PLZ-05 的位置 | 作用 |
|---|---|---|
| 模型 | `work/plz05_model/plz_05_0.obj` + `.mtl` + `textures/` | 提供顶点与逐面 UV |
| 官方贴图 | `template_cn_plz_05/*.tga` | 烘焙底图、成品贴图尺寸 |
| 涂装清单 | `template_cn_plz_05/cn_plz_05.blk` | 声明哪些贴图可替换、替换成什么 |

`.blk` 中的 `set_tex` 可指定 `camo_skin_tex` 涂装层，`replace_tex` 可直接替换游戏颜色贴图。工作室按来源纹理名把材质映射到可涂部件，并随成品复制清单引用的法线等配套贴图。

模型要求：

- 三角面（`f` 顶点带 `v/vt`）。
- `.mtl` 里每个材质有 `map_Kd`，指向贴图文件。材质贴图名以部件名开头即可，
  例如 `t34_body_c__ussr_camo_green` 会被归到 `t34_body`。
- 贴图用 TGA，尺寸即游戏实际尺寸。

## 步骤

1. 在「载具 → 导入载具」中选择解包 OBJ 或已经应用节点变换、带 UV 和可识别材质名的三角化 GLB，再选择官方 TGA 同目录的 `.blk`。保存方案时会记录这些文件的位置。使用 OBJ 时把 `.mtl` 放在模型引用的位置。也可以按下面的方式建立可重复使用的载具配置。
2. 新建 `vehicles/<车型>.json`：

       {
         "name": "T-34",
         "model": "work/t34_model/t34_0.obj",
         "template": "template_t34",
         "blk": "template_t34/t34.blk"
       }

3. 在「导入载具」中选择该 JSON，或从命令行启动：

       python studio.py --vehicle t34

   命令行烘焙与白模导出同理：

       python studio.py --vehicle t34 --white-glb preview/projection/T34_white.glb
       python studio.py --vehicle t34 --bake preview/projection/方案.json --out export/试做

文件缺失时，工具会在启动时直接列出缺哪几个文件，不用猜。

## 排布与导出

- 坐标约定为 X 车首、Y 向上、Z 右侧。默认围绕 `Z=0` 对称。如果解包模型横向原点有偏移，可在配置添加数值字段 `mirror_z` 指定实际中线。外部配置可用相对于配置文件所在目录的路径。
- 右键环绕、中键平移、滚轮变焦。选择材质或网格可单独设计。整车和隔离视角都能建立图层，保存方案后可恢复原来的投影角度。
- 导出的成品位于 `export/<清单名>_<时间戳>/`。内层 PLZ-05 使用 `PLZ05_projection/`，其他载具使用 `<清单名>_projection/`。复制内层目录到游戏 `UserSkins/`。
- 分享方案时 `.json` 里存的是素材路径。别的电脑上缺少同名素材时会直接报错，
  把素材放到同一相对路径或改成绝对路径即可。

## 已知限制

- 只有映射到模板颜色贴图或涂装层的几何可以排图。其余附件仍参与遮挡计算。
- 同一份 UV 被多个部件共用时，图案会一起显色，这是模型本身的映射。
- 镜像图层在另一侧独立判断遮挡。分离的左右网格使用 `_l_` / `_r_` 名称配对，其他网格按同一网格内的对称几何投影。原点或命名不同的模型可用整车或材质范围摆放。
