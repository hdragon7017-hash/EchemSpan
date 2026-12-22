# EchemSpan Tauri 工作台、交互图与计算库


正式入口为 dist/EchemSpan.exe，默认启动原生首页。开发时使用 `bin/EchemSpan-Symmetric.exe --native-home`。执行 `--native-home-probe` 进行隐藏首页、分组、八个入口、语言、模板、合成数据拟合及项目重开检查。该检查可以在没有 runtime 子目录的环境运行。开发辅助程序的无参数入口保留对称电池查看器。正式构建从项目根目录运行 build.ps1。

旧项目通过 src/legacy.rs 导入。运行 `python validation/check_legacy_import.py` 检查原序列化器、损坏数据拒绝及隐藏工作区重开。图形由 ui/chart.js 渲染，ui/vector.js 复用绘图命令生成 SVG。
`--desktop` 和 `--desktop-probe` 通过继承的标准输入接收场景。前 8 字节为小端 JSON 长度，UTF-8 元数据补齐到 8 字节对齐，之后依次为每条曲线的 X 和 Y 双精度小端数组。输出为逐行 JSON，首行确认就绪，后续行仅传递界面操作或隐藏验证结果。工作台没有开启本地 HTTP 服务。修改 ui 或 src 后重新构建 Tauri 程序，并通过 `node --test prototype/tests/*.test.cjs` 和主程序 `--check-desktop` 验证。


## 独立分析

双击 Start-Workspaces.cmd，或执行 `bin\EchemSpan-Symmetric.exe --workspace tafel`。可用方法为 tafel、aurbach、long_ce、cycle_profiles、symmetric_cycle、symmetric_rate、full_cycling 和 full_rate。方法后可加一个或多个本地路径。无参数启动保留原对称电池查看器。分析使用同一可执行文件中的 Rust 代码，不依赖 Python、Qt 或计算 DLL。独立运行需要 WebView2 运行时及同目录的 WebView2Loader.dll。

`--analyze 方法 文件路径 JSON参数` 输出分析数据，`--workspace-probe 方法 文件路径` 启动隐藏窗口检查实际画布。验证见 validation/check_native_workspaces.py 和 validation/check_workspace_views.py。前者接收明确指定的分析类型和文件，后者依次接收 Tafel、Aurbach、半电池、对称电池、全电池循环和全电池倍率文件路径。

项目包及 Excel 由 Rust 直接生成。独立分析、批量、过电位、趋势统计、Excel、高清 PNG 和矢量 PDF 不需要 Python。Tafel 的分组及基准随项目保存。运行 `--trend` 从标准输入读取 UTF-8 JSON，使用 `src/trend.rs` 计算。`--xlsx` 支持路由 `tafel_trend`，将计算请求放入 `trend` 字段。常规矢量 PDF 由 `ui/pdf.js` 和 `src/vector_pdf.rs` 将全点 SVG 交给 WebView2 打印。

Origin 直连支持单轴、双轴、标记、断点和三套论文模板。`--origin-direct 目标.opju` 经标准输入读取 UTF-8 场景，强制走直连。`--origin-scene` 默认由原生工作区直接执行。`--tafel-origin` 对应 Tafel 实测与拟合双图。`--publication-origin 目标.opju` 导出完整工程和核验表。图线以及数字、混合列中的数值经双精度二进制传输，避免 Windows PowerShell 的 JSON 转换改变数值。相关脚本嵌入可执行文件，使用系统 Windows PowerShell 和独立的 Origin COM 实例。编译时须保留与 prototype 同级的 templates 目录。默认启动和 Origin 导出都不需要经典组件。

使用 `--legacy-save 目标.tafelproj` 读取当前 Tafel 工作区的 UTF-8 JSON 并另存为经典批量项目。`--legacy-check` 可独立复核。经典批量记录和扩展摘要一致且参数、拟合校验通过时，导入端会应用逐样品选项和样式。`validation/check_legacy_save.py` 交叉检查经典读回和原生读回。`validation/check_origin_workflow.py` 对七个电池工作区逐项构造完整工程，用本机 Origin 保存后重开核对。

## 经典布局和工程导出

`--classic` 和 `--classic-probe` 在同一 Tauri 程序内选择经典布局。`ui/lab-layout.js` 将样品列表、参数表单、画布和分页结果组合在同一页。切换布局不触发分析。`ui/publication.js` 负责科研画布和各方法的图例及标注，`ui/books.js` 负责组合 Origin 图页和核验数据。`classicLayout` 缺省为 false。旧项目和旧模板只读导入，发行入口不查找或启动旧程序。

完整工程通过 `src/publication_origin.rs` 和内嵌的 PowerShell 脚本生成。`validation/check_origin_workflow.py` 加 `--classic-layout` 可额外验证按样品归组、图页尺寸、样品名称、载量和倍率阶段标注。预览使用独立隐藏 WebView2 处理本机 Origin 的 SVG 文字装饰，仅读写内存中的图像。SVG 不可用、超出 64 MiB 或无法解码时保留 Origin 的直接 PNG。`validation/check_origin_preview.py` 可单独检查预览、曲线保留及不安全输入处理。

## 文件导入和验证

`--inspect-import` 后接选中的文件或目录可核对文件分组。`--import-probe` 和 `--workspace-probe long_ce` 对汇总表使用活化 0 圈作为测试参数，实际导入必须明确填写活化圈数。`--analyze long_ce 文件 参数` 的参数应包含 `activation`。`--analyze tafel_preview 文件 参数` 只输出原始数据和曲线，不生成任何拟合指标。`--self-test` 使用隐藏工作台和内嵌合成数据。完整验证见 `validation/check_standalone.py`。

## 进程内计算库

在 Windows x64 Rust 环境执行 `./prototype/build-compute.ps1`，独立运行单元测试并构建 `bin/echemspan_compute.dll`。它与 Tauri 查看器共用源码目录，使用标准库和 C ABI，无需启动查看器。主程序打包前重建修改过的组件。Python 接口见 `../compute_native.py` 和 `../aurbach_ce.py`，实测对照可运行 `python validation/check_compute.py 样品.txt 样品.ndax`。数组只在同步调用期间借用，输入为连续且对齐的双精度数组，工步状态码用 i64。

循环计算实现见 `src/cycling.rs`、`src/full.rs`，由 `cycling_native.py` 和 `full_native.py` 批量调用。运行 `python validation/check_cycling_compute.py 半电池目录 全电池目录` 对照两个 NDAX 目录，文件名含“倍率”视为倍率文件，排除 -CV 文件。该分类仅用于本地验证脚本。

## 对称电池与 NDAX

正式版已集成此组件。下文的文件格式限制适用于独立打开文件。正式版通过 --records 读取记录，使用 --snapshot 将已分析的单样品结果传入交互图。

--ndax 二进制接口，供正式版读取分文件 NDC 11、14、16、17，传回完整记录和工步摘要。具体范围见 [验证记录](../validation/VALIDATION.md)。

## 使用

打开 `bin/EchemSpan-Symmetric.exe`，将 NDAX 文件拖入窗口或点击“导入 NDAX”。示例按钮读取同目录 `sample-path.txt` 中的本地路径；也可直接使用导入按钮。

先显示全时长曲线。滚轮按指针位置缩放，拖动平移，双击还原。指针读数取自原始采样点。切换到“极化电压”查看各完整循环的极化值。下方结果表每页 50 圈。“导出电压 CSV”保存全部有效时间和电压，“导出极化 CSV”保存全部有效循环，均与缩放范围和页码无关。请使用新文件名，原型拒绝覆盖已有文件。


## 验证范围

以下限制仅针对无参数启动的旧对称电池查看器。该查看器仅支持 NDC 17 分文件格式，归档中须有 Step.xml、data.ndc、data_step.ndc、data_runInfo.ndc。对应单项解压上限依次为 4、32、64、512 MiB。未接入其他 NDC 格式、CEX、多样品叠图、Origin 工程导出、异常趋势提示或其他电化学模块。原型加载新文件时替换当前视图。没有修改源文件。

Rust 在后台读取 NDAX，按工步计时恢复时间轴并从正式循环起点归零。采用现有程序的零电压槽位过滤及工步时间精度规则。对相反方向且已完成的恒流工步配对，两个已知电流的相对差不超过 10%。每段在时间跨度的 25% 到 75% 内取电压中位数，至少 3 点。极化电压为两段平台电压之差绝对值的一半。时间、电压使用二进制双精度数组传给 WebView2，Canvas 在密集区间按像素列保留首尾和极值，稀疏时显示全部点。

## 复测

在项目根目录使用 Python 虚拟环境运行以下命令。第二条命令需将参数换成本机支持的 NDAX 文件。测试创建临时 CSV 并在完成后清理。

~~~powershell
node --test prototype/tests/plot.test.cjs
.venv/Scripts/python.exe prototype/tests/compare.py "样品.ndax" --rounds 3
~~~

在具有 Rust Windows x64 和对应 C++ 链接工具的环境下，从 prototype 目录执行 `cargo test --release --locked` 和 `cargo build --release --locked`。本机使用 GNU 工具链，在纯英文临时目录编译以兼容 windres。发布时将 target/release 下的 echemspan-symmetric.exe 重命名为 EchemSpan-Symmetric.exe 并随附同目录 WebView2Loader.dll。前端为本地静态文件，不需要 Node 服务。

蓝电 CEX 由 cex.rs、cex_symmetric.rs 和 full_workspace.rs 处理。对照脚本 validation/check_cex_native.py 和 validation/check_full_cex.py 依次接收 EXE 路径及样品目录。测试数据在本机项目外，不随程序打包。
