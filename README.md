<div align="center">

**简体中文**　·　[English](README.en.md)

<a href="https://github.com/hdragon7017-hash/EchemSpan/releases/latest">
  <img src="design/download.svg" width="396" alt="下载最新版 EchemSpan · Windows x64">
</a>

[**下载 v0.2.2 · Windows x64 ZIP**](https://github.com/hdragon7017-hash/EchemSpan/releases/download/v0.2.2/EchemSpan-v0.2.2-Windows-x64.zip)　·　[AI 接入指南](MCP.md)　·　[版本说明](https://github.com/hdragon7017-hash/EchemSpan/releases/tag/v0.2.2)

# EchemSpan

[![非商业科研免费 · 商用需授权](https://img.shields.io/badge/License-Noncommercial-087F78?style=flat-square)](LICENSE)　[非商业科研免费 · 商用需授权](LICENSE)

**电化学数据分析与科研绘图工作台**

从 Tafel 拟合到电池循环分析，在同一个工作区核对原始数据、比较样品、导出论文图和可编辑的 Origin 工程。

Windows x64　·　中英双语　·　解压即用　·　Tauri + Rust

[快速上手](#快速上手)　·　[分析方法](#分析方法)　·　[科研绘图](#科研绘图)　·　[验证记录](validation/VALIDATION.md)

</div>

> **v0.2.2** 改进了 Windows 代理兼容性和更新失败提示。仍标为 v0.2.1 的早期构建可以[在线升级](#软件更新)，获得新威 NDC 5 导入和全电池长循环绘图修复。GitHub 正式版 v0.2.1 已包含这些修复，计算方法保持不变。[中英文更新说明](releases/v0.2.2.md) · [验证记录](validation/VALIDATION.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="design/WorkbenchDark.png">
  <img src="design/TauriWorkbench.png" width="100%" alt="EchemSpan 首页，按电化学体系选择八个分析工作区">
</picture>

## 快速上手

1. **下载并解压。** 将 [Windows x64 压缩包](https://github.com/hdragon7017-hash/EchemSpan/releases/download/v0.2.2/EchemSpan-v0.2.2-Windows-x64.zip) 完整解压到固定文件夹。保留 `EchemSpan.exe` 和 `WebView2Loader.dll` 在同一目录，双击 EXE 启动。
2. **选择分析方法。** 从首页进入对应工作区，导入文件。也可以把文件夹拖到首页，检查自动分组后再导入。同类样品可以一次选入多份。
3. **核对参数和曲线。** 根据实验记录核对电极面积、活化圈数或活性物质质量。修改后点击「应用参数」。需要同时对照曲线和明细时，点击顶栏「经典布局」。
4. **保存或导出。** 按 **Ctrl + S** 保存当前工作区为 `.esproj`，下次从首页「打开项目」恢复。图表上方的 Excel 按钮导出当前样品，批量导出请用「项目与批量 → 全部导出 Excel」。

> **运行环境**　主程序与加载库合计 7.33 MiB，需要 [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/)。日常分析和图像导出无需 Python 或 Qt。生成 OPJU 工程还需本机安装 Origin 并可使用 Windows PowerShell。

## 软件更新

在首页左下角打开「软件更新」，可查看当前版本、手动检查更新或关闭自动检查。默认在启动后检查 GitHub 正式版，每 24 小时最多自动检查一次。分析和绘图可以离线使用，检查更新不会发送实验文件、路径或计算结果。

**从 v0.2.1 在线升级**　保存项目，关闭其他 EchemSpan 窗口。打开首页左下角「软件更新」，点击「检查更新」。确认目标为 v0.2.2 后，选择「下载并重启」。重启后回到此处核对版本。手动检查无需等待 24 小时。

**从没有更新入口的旧版升级，或在线更新失败时**　先保存项目并关闭程序，暂停已连接的 MCP 服务。[下载 v0.2.2](https://github.com/hdragon7017-hash/EchemSpan/releases/download/v0.2.2/EchemSpan-v0.2.2-Windows-x64.zip) 并解压，将包内的 `EchemSpan.exe` 和 `WebView2Loader.dll` 一起复制到原程序目录，替换同名文件。保留项目和实验数据。重新打开首页，确认「软件更新」显示 v0.2.2。沿用原路径时无需修改快捷方式或 MCP 配置。

**不方便访问 GitHub 时**　程序运行和离线升级均不要求 VPN。可在能联网的设备上取得作者发布的原始 ZIP，通过 U 盘等方式复制到目标电脑，按上面的手动步骤升级。建议先按[离线升级指南](GUIDE.md#离线升级与连接故障)核对 SHA-256。

**后续升级**　发现新版本后可查看更新说明，选择「稍后提醒」或「跳过此版本」。准备更新时先保存项目，再点「下载并重启」。程序会校验下载包并试运行新版，保留原安装路径和个人设置。更新后请重新连接 MCP 或重启 AI 客户端。

## AI 接入（MCP）

接入 Codex 等支持本机 MCP 的 Agent 后，提供文件或文件夹的绝对路径，就可以检查数据、计算指标，或导出可编辑的 Origin 工程和 PNG。方法或实验条件不明确时，先确认缺少的信息。

1. 在任意工作区打开 **项目与批量 → AI 接入（MCP）**。服务默认关闭。
2. 可信客户端可用 **按请求路径访问**，结果放在各源文件所在目录的 `EchemSpan导出`。需要限制范围时，选择 **仅允许指定目录** 并设置输入目录和统一的导出目录。
3. 勾选 **允许本机 Agent 调用** 并 **保存设置**。选择 **TOML · Codex** 或 **JSON · MCP**，点击 **复制配置**，合并到客户端配置并重新加载。以后无需手动打开工作台。

> 用 EchemSpan 分析「文件夹绝对路径」中的对称电池循环数据，按样品叠图，导出 Origin 工程和 PNG。告诉我样品编号和保存位置。

请将引号内的文字替换为实际路径。文件夹包含子目录。计算在本机完成，云端 Agent 仍可能收到路径、参数和结果摘要。

[Codex](MCP.md#接入-codex) · [Google Antigravity](MCP.md#google-antigravity) · [国内 Agent](MCP.md#国内-agent-接入) · [其他客户端](MCP.md#其他-agent-怎么接入)

国内客户端教程覆盖 Cherry Studio、腾讯 WorkBuddy 桌面版与 WorkBuddy Code IDE、TRAE 中国版、Qoder IDE、Kimi Code CLI 和 Qwen Code。可先用[合成样例](MCP.md#第一次试用)验证连接，再查阅[分析参数与排错说明](MCP.md#工具与参数)。

## 分析方法

| 体系 | 工作区 | 可以查看或比较的结果 |
| :--- | :--- | :--- |
| 电化学动力学 | Tafel 拟合 | 阴阳极拟合区间、双支路斜率、交点电位、交换电流密度 |
| 锂铜半电池 | Aurbach CE | 储锂、循环与剥离工步，平均库仑效率 |
| 锂铜半电池 | 长循环 CE | 逐圈容量、库仑效率、完整曲线与论文选段 |
| 锂铜半电池 | 逐圈充放电 | 指定圈的电压–容量曲线，沉积、剥离和成核过电位 |
| 对称电池 | 循环性能 | 全时长电压轨迹、逐圈极化电压与异常提示 |
| 对称电池 | 倍率性能 | 各电流阶段的电压响应和极化变化 |
| 全电池 | 循环性能 | 放电比容量、库仑效率双轴图和代表圈曲线 |
| 全电池 | 倍率性能 | 分阶段容量、倍率恢复和充放电曲线 |

**手动选圈**　半电池逐圈充放电、全电池长循环和倍率性能均显示当前样品的可选正式圈号。应用同一组选圈时，各样品独立跳过缺失或不完整的圈，保留其余曲线、统计和导出。若没有选中的完整配对，半电池保留过电位结果，全电池保留性能主图。

**输入格式**　Tafel 使用 CHI 文本，电池工作区按方法支持新威 NDAX 和蓝电 CEX。遇到旧版报 `unsupported version` 的 NDC 5 文件，可直接在对应工作区选择原始 NDAX，无需解压或转成 Excel。请核对活性物质质量和化成圈数。全电池长循环主图的右轴标为 `Coulombic efficiency (%)`，三条坐标轴的刻度均朝外，默认不显示网格。长循环 CE 还可读取 CSV 或 XLSX 循环汇总表。汇总表缺少逐点记录，无法用于重建充放电曲线或计算过电位。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="design/AnalysisDark.png">
  <img src="design/TauriAnalysis.png" width="100%" alt="Tafel 分析工作区，左侧为样品和拟合参数，右侧显示双支路拟合曲线与交点">
</picture>

*截图中的曲线和计算结果均来自 [CHI 合成样品](samples/synthetic_chi_case1.txt)，仅用于演示。*

### 用示例数据完成第一次拟合

打开仓库里的 [CHI 合成样品](samples/synthetic_chi_case1.txt)，点击 **Download raw file** 保存文本，然后在「Tafel 拟合」中导入。使用「框选阴极」和「框选阳极」分别选择下表中的电位范围，再点击「应用参数」。

| 电极面积 | 阴极区间 | 阳极区间 |
| :---: | :---: | :---: |
| 1.13 cm² | −0.06 至 −0.03 V | 0.03 至 0.06 V |

检查两条拟合线及交点，再导出 Excel 复核数据。以上参数仅供合成样品演示，实际测量请按电极面积和曲线的线性区间设置。

## 科研绘图

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="design/PlotSettingsDark.png">
  <img src="design/PlotSettings.png" width="100%" alt="科研绘图设置窗口，预览曲线并调整坐标轴、字体和线条样式">
</picture>

| 目标 | 操作 |
| :--- | :--- |
| 比较多个样品 | 在「项目与批量 → 多样品叠图」勾选样品，修改图例和配色。 |
| 制作论文图 | 打开「经典科研版式与导出」，设置画幅、字号和线宽，导出 PNG、TIFF、SVG 或矢量 PDF。位图默认 600 dpi。 |
| 在 Origin 中继续编辑 | Tafel 可导出实测与拟合双图。电池工作区选择「Origin · 完整工程与核验表」，生成 OPJU 和 PNG 预览。所有模块的图页和图层都沿用本机 Origin 新建折线图的默认尺寸与比例，导出后可在 Origin 中自行调整。 |
| 保留分析过程 | 保存 `.esproj` 以保留原始输入、已应用参数和绘图设置。旧版 Tafel 项目可从首页导入 `.tafelproj`。 |

> 论文画布和多样品叠图会沿用当前缩放范围。需要完整曲线时，先点击「重置缩放」。对称电池默认显示完整时长。

## 科研数据隐私

在首页侧栏或工作区的「项目与批量」菜单打开 **科研数据隐私**。默认在启动时清理可确认归属且不再使用的临时目录，也可以随时点击「清理临时文件」。关闭自动清理后，普通分析与绘图仍不会自动保存实验数据或输入路径。

打开项目、导出 PDF 或 Origin 时可能需要临时文件。主动保存的 `.esproj` 包含原始数据，分享前请检查内容。清理会保留正在使用的文件、旧版无标记目录、已保存的项目与导出、外观、语言及手动保存的模板。系统、WebView2 和 Origin 自身的记录不在清理范围内。

### 项目完整性与安全保存

从 v0.1.4 起，保存项目时会核对数据内容。若提示源文件已变化，请核对原文件后重新导入。新建的 `.esproj` 会保存校验清单，打开时检查样品和配置。旧项目仍可打开，建议用新文件名另存。导出时请使用未占用的新文件名。[校验与保存范围](validation/VALIDATION.md#v014-原始数据一致性与安全保存)

## 文档与验证

[完整操作指南](GUIDE.md)　·　[趋势分析方法](TREND_METHODS.md)　·　[数值与导出验证](validation/VALIDATION.md)　·　[合成数据精度报告](validation/PRECISION.md)　·　[构建与开发](prototype/README.md)　·　[反馈问题](https://github.com/hdragon7017-hash/EchemSpan/issues)

## 使用许可与论文引用

**© 2026 hdragon7017-hash**　·　[完整许可](LICENSE)　·　[第三方声明](THIRD_PARTY_NOTICES.md)　·　[科研使用声明](DISCLAIMER.md)

个人学习、非商业教学和非商业科研可免费使用，可在许可范围内自行修改。可以在论文、学位论文、报告和补充材料中发表分析结果与图表。你的数据权利归你所有。

企业内部研发、商业委托分析、付费服务、商业集成和转售须事先取得书面许可。对外分发软件或修改版须遵守[许可条件](LICENSE)，欢迎直接分享[官方下载链接](https://github.com/hdragon7017-hash/EchemSpan/releases/latest)。这是自定义的源码可见许可，第三方组件沿用各自条款。

如软件对研究有帮助，欢迎自愿引用。点击仓库首页的 **Cite this repository** 或查看 [CITATION.cff](CITATION.cff)。

> hdragon7017-hash (2026). *EchemSpan* (v0.2.2) [计算机软件]. [EchemSpan](https://github.com/hdragon7017-hash/EchemSpan).

[商业授权咨询](https://github.com/hdragon7017-hash/EchemSpan/issues/new?title=Licensing%20inquiry)为公开页面。请只说明一般需求，勿上传实验数据、个人联系方式或保密材料。
