# JLCImport

JLCImport is a KiCad action plugin that imports symbols, footprints, and 3D models from 立创商城(szlcsc.com)/JLCPCB into your project or global library.

## Features

- **2.0 IPC 联动与实时放置**：支持 KiCad 9/10/11 IPC API (`kicad-python`)，一键注入原理图或将 PCB 封装直接挂接至鼠标光标即点即放。
- **立创国内高速搜索**：基于 `lceda.cn` + `pro.lceda.cn` 批量标签补全，免登录直连，支持中文搜索、人民币实时价格/库存与基础库/扩展库精准标识。
- **三图并列实时预览**：主界面左侧同时展示 220×220 实物图、居中原理图符号与 PCB 封装预览，点击任意图即可放大并支持左右切换。
- **浮动抽屉与系统托盘**：可作为桌面常驻抽屉栏（边缘停靠）或托盘小工具运行，支持全局快捷键唤醒。
- **首页扁平化交互**：封装选择（立创/官方库）与 3D 格式（STEP/WRL/双格式）移至主界面直选，免去次级弹窗打断。
- **库路径环境变量支持**：原生支持 `${KICAD_JLC_DIR}` 与 `${KICAD_JLC_3D_DIR}`，团队协作与跨设备迁移免路径重配。
- Imports symbol, footprint, and 3D model data in one step.
- Works with project libraries or global KiCad libraries.
- Includes searchable part lookup with stock and type filtering.
- Handles modern KiCad formats (**8 / 9 / 10 / 11**).
- Ships with plugin, CLI, GUI, and TUI workflows.

![Search and details](images/JLCinput.png)

## Install

1. Open KiCad and go to **Tools > Plugin and Content Manager**
2. Open repository settings and add:
   `https://github.com/harry10086/kicad_jlcimport/releases/latest/download/repository.json`
3. Refresh repositories
4. Install **JLCImport**

Fallback: install from ZIP using [Releases](https://github.com/harry10086/kicad_jlcimport/releases) (`JLCImport-vX.X.X.zip` for KiCad 8/9/10, or `JLCImport-ipc-vX.X.X.zip` for KiCad 11+, not "Source code" ZIP).

### KiCad 11 与 KiCad 9/10 使用差异说明

> **重要**：KiCad 11（自 RC1 起）**已彻底移除传统 SWIG (`pcbnew`) Python 绑定**，全面转向基于 Socket 的 **IPC API** 插件体系。因此 KiCad 11 与 KiCad 9/10 的安装与使用方式有所不同：

| 项目 | KiCad 9 / 10 | KiCad 11 (RC1+) |
| --- | --- | --- |
| **内置插件安装包** | 下载 **`JLCImport-vX.X.X.zip`**（SWIG 运行时，零额外依赖） | 下载 **`JLCImport-ipc-vX.X.X.zip`**（IPC 运行时，含 `plugin.json`） |
| **前置设置** | 无需额外设置即可作为外部插件打开；如需外部 GUI 联动，开启 IPC API | 必须在 **首选项 → 插件** 中勾选 **启用 IPC API** |
| **工具栏入口** | PCB 编辑器 `Tools > External Plugins > JLCImport` | 同时支持 **PCB 编辑器** 与 **原理图编辑器** 工具栏按钮 |
| **独立桌面版 (`jlcimport-gui`)** | 直接运行即可，自动连接 KiCad 9/10 | 直接运行即可，自动识别 `11.0` 库目录并支持 IPC / 剪贴板放置 |
| **PCM 在线超时绕过** | 从文件安装 ZIP 即可 | 若 KiCad 11 PCM 刷新官方仓库报 `Timeout was reached`，可将 `JLCImport-ipc-vX.X.X.zip` 内 `plugins/` 下的文件直接解压到 `Documents\KiCad\11.0\3rdparty\plugins\com_github_jvanderberg_kicad-jlcimport\` 后重启 KiCad |

For local development, link `src/kicad_jlcimport` into your KiCad plugin directory and restart KiCad.

## Use In KiCad & Standalone 2.0

### 1. KiCad 内部插件模式
在 `PCB Editor > Tools > External Plugins > JLCImport` 启动。

### 2. 独立应用 / 悬浮抽屉 / 系统托盘模式 (v2.0)
可在无需打开 KiCad 外部插件菜单的情况下作为常驻桌面小工具运行，通过 IPC 与正在运行的 KiCad 9/10 通信：
```bash
# 启动悬浮抽屉窗口（贴靠屏幕一侧，支持固定最前/自动收缩）
jlcimport-gui --floating

# 启动并驻留系统托盘（默认快捷键 Alt+Shift+J 唤醒）
jlcimport-gui --tray
```

### 3. 画布放置与首页直选
1. 搜索元器件。
2. 在首页【放置与 3D 选项 (Placement & 3D Options)】区域直接选择：
   - **封装选择**：使用立创商城封装 或 选用 KiCad 官方库封装（点击浏览自选）。
   - **3D 格式**：优先 STEP、优先 WRL 或 两者皆下载。
3. 点击操作按钮：
   - **放置到原理图**：通过 IPC 注入当前打开的原理图并选中。
   - **放置到 PCB (挂接光标)**：通过 IPC 注入当前 PCB 并将封装挂接在鼠标光标上，画布点击即可落盘！
   - **仅导入到库**：传统导入模式，导入到当前工程库或全局库中。
   - **库与环境变量设置...**：配置全局库路径与 `${KICAD_JLC_DIR}`、`${KICAD_JLC_3D_DIR}` 环境变量。

## 目录结构说明 (Directory Layout)

```text
kicad_jlcimport/
├── src/kicad_jlcimport/          # 核心源码目录
│   ├── easyeda/                  # 立创/嘉立创 API 交互与原始图形解析
│   │   ├── api.py                #   立创商城/JLCPCB 接口请求 (SSL兼容/SSRF防护)
│   │   ├── parser.py             #   EasyEDA Shape 图元解析转换器
│   │   └── ee_types.py           #   图元数据模型 (Pads, Tracks, Arcs, Pins)
│   ├── kicad/                    # KiCad 本地文件生成与库管理
│   │   ├── symbol_writer.py      #   .kicad_sym 原理图符号生成器
│   │   ├── footprint_writer.py   #   .kicad_mod PCB 封装生成器
│   │   ├── model3d.py            #   STEP 实体与 WRL 网格模型处理/坐标矩阵转换
│   │   ├── library.py            #   符号库/封装库表管理与路径环境变量解析
│   │   └── version.py            #   KiCad 版本兼容 (8/9/10) 特性开关
│   ├── ipc/                      # [v2.0 新增] KiCad IPC/API 实时通信层
│   │   ├── connection.py         #   IPC Socket 客户端与连接生命周期/心跳管理
│   │   ├── board_service.py      #   PCB 封装实时注入与光标挂接 (interactive_move)
│   │   └── schematic_service.py  #   原理图符号实时注入、选中与动作唤醒
│   ├── gui/                      # [v2.0 增强] 桌面图形界面与常驻小工具
│   │   ├── floating_frame.py     #   悬浮抽屉面板 (贴边停靠、置顶、抽屉折叠)
│   │   ├── tray.py               #   系统托盘图标与右键菜单
│   │   ├── hotkey.py             #   全局热键唤醒管理器 (Alt+Shift+J)
│   │   ├── settings_dialog.py    #   库路径与环境变量配置窗口
│   │   └── symbol_renderer.py    #   原理图/封装矢量图形离线渲染预览
│   ├── tui/                      # 终端交互界面 (Textual TUI)
│   ├── dialog.py                 # 主搜索与详情对话框 (首页集成放置与3D选项)
│   ├── importer.py               # 导入流程调度核心
│   ├── plugin.py                 # KiCad 内部插件入口 (ActionPlugin)
│   ├── gui_entry.py              # 独立桌面应用启动入口 (--floating / --tray)
│   ├── cli.py                    # 命令行批量导入入口 (jlcimport-cli)
│   └── categories.py             # 立创分类树映射
├── tools/                        # 打包与测试工具
│   ├── build_pcm.py              #   KiCad PCM 官方插件包构建与本地安装脚本
│   └── compare_part.py           #   封装差异视觉对比分析脚本
├── tests/                        # 单元与集成测试套件 (覆盖率 >= 84%)
├── metadata.json                 # KiCad PCM 插件包元数据描述文件
└── pyproject.toml                # 项目打包与依赖定义
```

## CLI, GUI, And TUI

This repo also ships standalone tools:

- `jlcimport-cli` for scripts and batch work.
- `jlcimport-gui` for a desktop app outside KiCad.
- `jlcimport-tui` for terminal workflow.

Quick examples:

```bash
jlcimport-cli search "100nF 0402" -t basic
jlcimport-cli import C427602 -p /path/to/project
jlcimport-gui --floating
jlcimport-tui --kicad-version 10
```

Create or activate the local environment with:

```bash
source install.sh      # macOS/Linux
. .\install.ps1        # Windows PowerShell
```

## Recent Updates
Based on recent git history:
- `v2.0.0`:
    * **KiCad 9/10/11 IPC API 实时放置**：基于 `kicad-python` (kipy) 与剪贴板 S-expression 联动，支持一键“放置到原理图”与“放置到 PCB（挂接光标）”；已导入的元器件按 LCSC 编号（`Cxxxxx`）自动缓存映射，再次点击任意放置按钮秒级直出、不再重复下载。
    * **KiCad 11 (RC1+) 完整适配**：新增 `11.0` 版本与路径自动探测支持，并提供独立的 **IPC 运行时插件包**（`JLCImport-ipc-v2.0.0.zip`，含 `plugin.json`，同时支持 PCB 与原理图编辑器工具栏）；详见上方《KiCad 11 与 KiCad 9/10 使用差异说明》。
    * **立创商城国内搜索修复与提速**：由于 `so.szlcsc.com/query/product` 已强制要求登录（`code: 411`），国内搜索全面迁移至免登录的 `lceda.cn/api/eda/product/search`（单次直出 100 条），并结合 `pro.lceda.cn/api/v2/devices/searchByCodes` 一次性批量补全基础库（Basic）/扩展库（Extended）标签。
    * **预览区与交互全面优化**：
      - 详情区升级为 **3 张 220×220 并列预览卡片**（实物图 / 原理图符号 / PCB 封装），空状态展示极简矢量卡片占位，移除无效的 `LCSC Page` 按钮。
      - 修复原理图/封装 SVG 非正方形时贴顶偏上的问题，改为等比缩放后精确居中渲染。
      - 修复放大预览（Gallery）中 `◀` / `▶` 切换三张预览图与右上角关闭行为（优先关闭放大预览而非最小化主窗口），修复 Windows 全局热键线程缺少 `ctypes.wintypes` 导致的崩溃。
      - 修复主界面 3D 模型格式下拉框与后端 `Prefer WRL / Prefer STEP` 索引写反的 Bug（默认准确优先保存 `.step`）。
    * **常驻浮动抽屉与系统托盘**：新增 `JLCFloatingFrame` 浮动抽屉面板，支持屏幕边缘停靠折叠/展开、窗口置顶、系统托盘右键菜单，以及 `Alt+Shift+J` 全局快捷键唤醒。
    * **扁平化首页直选与环境变量支持**：封装来源与 3D 模型格式移至主界面直选，支持 `${KICAD_JLC_DIR}` 与 `${KICAD_JLC_3D_DIR}` 路径变量。
    * **同步上游 `v1.7.2` 核心 Bug 修复**：包含符号库原子安全写入与防损坏扫描器（#116）、自定义库名安全校验（#117）、关闭覆盖时不误覆盖已有 `.wrl` 模型（#118）、3D 模型轮廓定位与引脚-焊盘对齐算法（#119）、插件焊盘槽孔方向与非金属化孔修复（#120）以及独立运行优先使用系统 TLS 信任库（#127）。
- `v1.6.8`: 优化封装预览显示，调整搜索栏控件次序与希腊字母按钮大小，优化插件主窗口与导入窗口尺寸，默认 3D 文件格式设置为 STEP。
- `v1.6.7`：合并了上游 `v1.6.4`、`v1.6.5`、`v1.6.6` 和 `v1.6.7` 的修复补丁：
    * JLCPCB 搜索支持，默认选择中文立创商城（SZLCSC）：GUI 界面增加 Global (JLCPCB) / China (SZLCSC) 切换，CLI 增加 --region cn 选项，支持人民币 ¥ 价格显示。
    * AppImage 与 SSL 兼容增强：延迟导入 ssl 模块并增加 curl 子进程降级逻辑，解决 Linux / KiCad AppImage 运行时的 SSL 冲突。
    * NPTH 及 SVG 圆弧解析修复：完美支持 NPTH 异形区域、多边形焊盘和符号元素中的 SVG 圆弧指令。
    * KiCad 10 表类型 (Table) 嵌套引申：支持 KiCad 10 的 (type "Table") 嵌套 fp-lib-table 库文件解析。
    * 网格精度对齐与几何归一化：采用精确的 0.254 转换因子，解决原本微米级网格偏差导致原理图网络标签无法自动吸附网格的问题。
- `v1.5.10`：修复：在导入元件时使用KiCad已有的相同封装，属性里 datasheets 链接指向新元件的链接，不再是原来封装的链接。
- `v1.5.9`：增加：导入 3D 封装格式可选。**默认选择 wrl 格式，注意 VRML 是网格模型，适合 3D 预览，渲染。 STEP 是 CAD 实体/曲面模型，适合 SolidWorks，FreeCAD 导入进行结构设计**。
- `v1.5.8`: 增加：导入元件封装时可以编辑元件值 value，默认是厂家型号，对于电阻电容电感这些就不合适，现在导入界面就可以先手动修改了。
- `v1.5.7`: 修复：立创商城无法预览图片。因为商品详情页面增加了 阿里云 WAF (Web Application Firewall) 进行反爬虫保护。
- `v1.5.6`：优化搜索 Package 筛选下拉框显示宽度。
- `v1.5.5`：合并了上游 `v1.6.1`、`v1.6.2` 和 `v1.6.3` 的修复补丁。修复了网络请求 SSL 问题、修复了包含圆角（SVG Arc）的 EasyEDA 封装解析错误、优化了内部封装解析逻辑，并修复了全局库注册和 3D 模型路径自定义的问题。
- `v1.5.4`：修复 bug：导入立创库时因为单位转换（mm<->mil）导致尺寸出现小数点后 .0001 这样的尺寸偏移，原理图符号封装会因为对不齐栅格而无法连线，PCB 封装倒是影响不大。
            搜索框增加两个按钮，方便输入` Ω 和 μ` 两个希腊字母。
- `v1.5.3`: 修复无法浏览 KiCAD10 内置库的错误，修复了部分用户库封装无法预览的问题，并更新了依赖。
- `v1.5.2`: 优化搜索结果加载数量（60/30，因为立创每页显示 30 个元器件），放大窗口，清理UI和CI。
- `v1.5.1`: 基线更新到了1.5.0，并修复了搜索结果和网站数量不一致的问题。
           增加了符号图和封装图的预览，3D 预览不好做，暂时不做。
- `v1.5.0`: [https://github.com/jvanderberg/kicad_jlcimport/pull/86](https://github.com/jvanderberg/kicad_jlcimport/pull/86)
- `v1.4.1`: 把 LCSC 改成了国内 szlcsc.com，速度更快，库存和价格也都是国内的。但每次加载数量减少到100。
           修改了加载图标。
           修改了预览图片的关闭按钮。
           价格都改成了人民币 ¥，库存也都是国内库存。
- `v1.4.0`: KiCad footprint browser with live preview, footprint/3D model renaming, KiCad library footprint reuse, SpinnerOverlay deadlock fix, multi-unit symbol crash fix, and pinned ruff version.
- `v1.2.10`: fixed Python 3.9 annotation evaluation in library handling.
- `v1.2.9`: made the plugin dialog non-modal and added multi-unit symbol support.
- `v1.2.8`: hardened SVG path parsing for better import reliability.
- `v1.2.x`: continued fixes for datasheets, rendering, path handling, and KiCad 9 support.

## Configuration

The plugin stores settings in `jlcimport.json` in your KiCad config directory. Right now this is mainly the library name preference, shared across plugin, CLI, and TUI.

## Compatibility

The project targets KiCad 8, 9, 10, and 11.

For the SWIG plugin inside KiCad 8/9/10, no extra Python packages are required.
For the IPC plugin inside KiCad 11+, KiCad manages an isolated Python environment via `plugins/requirements.txt` (`kicad-python`).

For standalone tools:

- GUI needs `wxPython` (`pip install -e '.[gui]'`)
- TUI needs Python 3.10+ and `textual` dependencies (`pip install -e '.[tui]'`)

## Troubleshooting

On Windows with KiCad 9, symbol preview may fail if `wx.svg._nanosvg` is missing. Use the fix in [fixes/README.md](fixes/README.md).

## Detailed Documentation

- [Full usage guide](docs/usage.md)
- [3D model notes](docs/3d-models.md)
- [Architecture overview](docs/architecture.md)
- [Visual comparison output](https://jvanderberg.github.io/kicad_jlcimport/)

## License

[MIT](LICENSE)
