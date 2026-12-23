# 验证指南

[查看 v0.1.1 合成数据精度报告](PRECISION.md) · [复现脚本](check_synthetic_precision.py)

在项目根目录使用合成或获授权的测试数据进行验证。不要将实验数据或本地路径提交到公开仓库。以下命令是复现入口，不代表已在当前环境运行或通过。

- Python 测试：`python -m unittest discover -s tests`。
- 前端测试：`node --test prototype/tests/*.test.cjs`。
- 原生工作区与 Python 对照：`python validation/check_native_workspaces.py ROUTE FILE [FILE ...]`。`ROUTE` 可为 `tafel`、`half`、`ace`、`profiles`、`full_cycling`、`full_rate` 或 `symmetric`。测试前需构建原生引擎并准备对应格式的合成输入；倍率与循环类型由参数显式选择。
- Windows x64 构建与测试：从 `prototype` 目录运行 `cargo test --release --locked` 和 `cargo build --release --locked`。构建计算库可从项目根目录运行 `./prototype/build-compute.ps1`。
- Origin 导出检查需要已安装的 Origin 和相应环境；参见 `validation/check_origin_workflow.py` 的参数。应在临时目录使用合成数据，检查保存、只读重开及曲线坐标。

检查结果取决于输入、依赖与系统环境。记录复现结果时应注明版本、输入来源、命令及未覆盖的路径，避免披露私人数据。

## 离线与数据安全检查

在 Windows x64 项目根目录执行 `python validation/check_bundle.py` 核对已审核的二进制摘要，再运行 `python validation/check_offline_safety.py`。脚本在 build 临时目录创建合成边界样例，检查加载器被替换时的构建拦截、WebView 内容策略、超限输入、错误消息及重复导出。另从 prototype 目录运行 `cargo test --release --locked --offline`，需要本机已缓存依赖。

- v0.1.2 在启动后限制后续 DLL 搜索范围，检查相邻 WebView2Loader.dll 的路径及 SHA-256。Windows 可在程序入口前装载导入的 DLL。启动检查不能替代在运行前核对可信发布摘要或代码签名。更新加载器时应同时审核 SDK 来源、签名、原生固定摘要和分发清单。
- 主窗口只允许本地应用页面和空页。打印窗口额外允许本次生成的临时页面。禁止外部脚本、表单、子框架和外部网络连接。分析无需联网或激活。WebView2 Runtime 和 Origin 由系统另行提供，程序未更改它们的更新策略或操作系统防火墙。
- CEX 最大 1 GiB，Tafel 文本最大 256 MiB，NDAX、XLSX 和项目归档最多 10,000 个条目。汇总表保留原有 64 MiB 读取限制。命令行 SVG 输入最大 128 MiB，Excel 导出 JSON 和桌面场景输入最大 512 MiB。超限时不截取部分数据计算。请保留原始文件并按独立样品或完整测试段重新导出。
- 新建导出文件时拒绝覆盖，写入期间限制替换。清理失败输出时仅操作已打开的文件句柄。无删除权限时可能留下不完整文件，请检查提示。项目和导出可以包含原始数据，不应直接公开。诊断信息过滤常见路径和文件标识，不能替代分享前的人工检查。

## 科研数据隐私模式

v0.1.3 在桌面端默认启用启动清理。进入首页侧栏或工作区「项目与批量」中的「科研数据隐私」可修改设置和手动清理。关闭时只写入一个本机偏好标志。普通分析与绘图不自动保存源文件路径或实验数据。打开项目和导出 PDF、Origin 时可能将数据写入临时目录。请勿将临时目录用作个人文件夹。

- 在 `prototype` 下运行 `cargo test --release --locked privacy::tests`。测试使用独立合成目录，模拟中断、活动占用、错误标记、未知文件、偏好开关和手动清理。探针启动不清理用户缓存。
- 在项目根目录运行 `node --test prototype/tests/privacy-ui.test.cjs`，核对状态同步、清理反馈和失败处理。运行 `dist/EchemSpan.exe --self-test` 检查原生隐私入口。
- 仅处理系统临时目录下 `EchemSpan-private-v1` 内符合标记和文件结构的非活动目录。旧版未标记目录、其他软件的历史记录和系统缓存不会清除。普通文件删除不保证不可恢复。项目与导出文件可能含有完整测量数据。

本机以合成数据对照 v0.1.2 与 v0.1.3，采用[精度报告](PRECISION.md)中相同的 10 mg 全电池设置。八个工作区的分析 JSON 逐字节一致，主图与科研预览共 16 幅图像解码后像素一致。独立双进程检查验证了占用跳过、异常退出后的清理以及 Windows 目录联接保护。已检查 Origin 预览，没有在 Origin 本体中重开工程。

## v0.1.4 原始数据一致性与安全保存

- 桌面工作区对实际输入字节计算 SHA-256。文本、CSV 和 CEX 复用已读取的字节，NDAX 与 XLSX 在同一读取锁下顺序读取一次原始归档。程序不另建文件指纹数据库。正在被其他程序写入的源文件可能需要等写入结束后再导入。
- 新建 `.esproj` 在写入每个样品时核对原始指纹。附带的 `integrity.json` 记录格式与软件版本、样品数量、输入总字节数，以及工作区、样品和可选旧项目快照的长度和摘要。清单使用归档内部名称。用户选择附带旧项目时，原快照本身可能含有历史路径和测量数据。
- 打开时先检查配置和清单，再边提取边校验，全部通过后才替换工作区。缺少清单和标记的旧项目可以打开，另存新项目后才有完整性记录。摘要用于检查内容变化，不能证明来源或防止蓄意重写。
- Windows 用户导出先写入目标文件夹内的临时文件，完成同步和格式检查后再用文件句柄改成最终名称，拒绝替换同名文件。目录需要允许创建、读取、改名和删除临时文件。打开项目时会完整校验样品，保存时不重复读取已写入的全部样品。
- Origin 工程和 PNG 均通过检查后按顺序发布。发布工程失败时尝试回滚预览。两个文件不具备跨文件事务保证。进程异常退出或断电仍可能留下临时文件或单独的预览，程序不会遍历用户目录清理这些文件。

在项目根目录运行 `python validation/check_project_integrity.py`，通过桌面导入入口检查合成新旧项目和七类异常。测试重新生成 ZIP 校验值并检查源文件未变。在 `prototype` 下运行 `cargo test --release --locked`，覆盖相同文件时间和长度下的内容变化、失败写入、并发同名冲突、进程中断及 Origin 预览回滚。

### 本机合成数据复核

以 v0.1.3 为对照，本机 Windows x64 的八个工作区分析 JSON 逐字节相同，主图和科研预览共 16 幅图解码为 RGBA 后逐像素相同。合成数据使用上述 10 mg 全电池设置。新旧项目及七类异常输入共 9 项导入验证通过。Excel、PDF、旧项目及 Origin 预览测试通过。使用合成 Aurbach 数据导出一份 Origin 工程和 PNG，实际在 Origin 中只读打开工程，核对了曲线数量、XY 值与颜色。

时间为两版交替执行、预热后各轮总耗时的中位数。命令行测试包含进程启动，不经过桌面端的源文件指纹流程。桌面探针包含 WebView2 启动，受系统调度影响。结果仅适用于本机及本次样例。

| 测试范围 | 轮数 | v0.1.3 | v0.1.4 |
| --- | ---: | ---: | ---: |
| 八个工作区各执行一次 `--analyze` | 32 | 132.80 ms | 135.45 ms |
| `--import-probe` 一次导入 12 份合成 Tafel 文本 | 12 | 741.59 ms | 730.89 ms |
| Tafel 和对称电池循环各执行一次 `--workspace-probe`，含绘图、项目保存与重开 | 6 | 2310.58 ms | 2430.02 ms |

## Origin 统一样式回归

样式参数见 `templates/ThesisStyle/ThesisStyle.json`。在已安装 Origin 和 originpro 的 Windows 环境依次运行以下命令，测试使用合成输入。运行时请避免同时启动其他 Origin 自动化任务。

```powershell
node --test prototype/tests/origin-style.test.cjs
python validation/check_test_origin.py
python validation/check_origin_style.py dist/EchemSpan.exe --mode quick
python validation/check_origin_style.py dist/EchemSpan.exe --mode full
python validation/check_origin_style.py dist/EchemSpan.exe --mode full --classic-layout --routes aurbach full_cycling full_rate
```

快捷图和完整工程分别生成 OPJU 与 PNG。脚本通过 Origin 只读重开，检查工作表 XY、图层、坐标标题、刻度、颜色、线宽和点型。完整工程还核对审计表及 Tafel 的实测值、拟合段、外推段和交点。图例与曲线的遮挡情况需要结合预览检查。全电池双轴图保留右侧留白，Tafel 保留拟合观测点的独立样式。用户显式设置的线宽、点半径和颜色优先于默认值。

## 发布前隐私检查

本仓库使用 Python 3.10+ 和 Git。每个新克隆先查看已有 hooks，确认无冲突后运行 `git config --local core.hooksPath .githooks`。提交时检查暂存树，推送前从 v0.1.1 基线逐个核对中间提交、邮箱和标签。请使用 GitHub 隐私邮箱。GitHub Actions 在推送或 PR **到达服务器后**复查，无法替代本地拦截。不要跳过钩子或在网页直接上传未审核的文件。

- 可在本地忽略的 `build/deny-local.txt` 逐行填写需要拦截的专属标记，UTF-8 编码。不要把该文件或内容提交到仓库，远程检查不包含这份名单。
- 运行 `python validation/check_release_privacy.py --history HEAD`。检查结果中的文件编号是相对路径 UTF-8 字节的 SHA-256 前 10 位。仅在本机通过 `python -c "import hashlib, subprocess; print([(hashlib.sha256(n).hexdigest()[:10], n.decode()) for n in subprocess.check_output(['git','ls-files','-z']).split(bytes(1)) if n])"` 对照。
- 新增或修改示例、截图、图标及模板时，先人工检查合成数据来源、画面、内嵌预览、隐藏工作表和元数据。逐项审核后，用 `python -c "import hashlib, subprocess, sys; print(hashlib.sha256(subprocess.check_output(['git','show',':'+sys.argv[1]])).hexdigest())" FILE` 计算已暂存内容的摘要，仅更新 `validation/reviewed-assets.json` 对应项。校验值只证明内容未变，不能代替人工审核。
- 运行 `./prototype/build-private.ps1` 重建并通过 `build.ps1` 检查候选程序和八个入口。运行 `./build.ps1` 可单独复核当前程序。确认数值和绘图回归通过后，用 `Get-FileHash dist/EchemSpan.exe,dist/WebView2Loader.dll -Algorithm SHA256` 取得两份文件的摘要，人工复核后按文件名将小写摘要写入 `validation/distribution.json`。执行 `python validation/check_bundle.py` 复核，并将审核过的程序、摘要和源码一同提交。禁止把本地构建目录中的程序副本提交到仓库。
- 在本地运行 `python -m unittest discover -s validation -p test_release_privacy.py` 和 `python validation/check_release_privacy.py --make build/preview.zip`。输出路径必须尚不存在。使用 `--archive build/preview.zip` 在同一环境复核，压缩实现差异可能影响 ZIP 字节。
- 新版本更新版本号、文档与下载链接，推送通过检查的 main 和指向同一提交的轻量标签 vX.Y.Z。在 Actions 手动运行 Publish verified Windows ZIP，选择 main 并填写该标签。流程只打包已提交的程序，校验后创建草稿、回下载核对摘要、再公开。失败时先检查草稿，禁止直接覆盖已有发行版。不要绕过流程手动上传附件。
