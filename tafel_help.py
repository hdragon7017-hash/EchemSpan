"""Built-in help for the desktop app in English and Simplified Chinese."""
from __future__ import annotations

from i18n import tr

APP_NAME = "EchemSpan"
APP_VERSION = "1.0.0"


def quick_start_html() -> str:
    return tr(f"""
<h2>{APP_NAME} · 快速开始</h2>
<p>在工作台点击「导入数据」或拖入本地文件。程序按文件名和格式推荐 Tafel、Aurbach CE 或半电池长循环 CE，无法确认时会提示选择。也可以按实验体系浏览或点「手动选择方法」。数据文件页可查原始路径和导出记录，绘图模板页可打开各方法的导出设置。</p>
<p><b>Tafel 单文件分析</b></p>
<ol>
  <li>从工作台导入一个 CHI TXT/CSV，或打开 Tafel 工作区后选择文件。</li>
  <li>确认电极面积、阴极和阳极的手动电位区间。数值框滚轮不会改动参数；可点击输入框后键入数值或使用旁边箭头。纵轴始终按 <code>log10(abs(I)×1000/S)</code> 计算。</li>
  <li>可点“框选阴极”或“框选阳极”后在图上拖动；至少覆盖 3 个不同电位点。Esc 或“取消框选”不改参数。</li>
  <li>点击“按当前范围计算”。区间、面积或文件改变后，旧拟合会过期，需重新计算。</li>
</ol>
<p><b>Origin 工程</b></p>
<p>导入单个文件、确认面积后，点击“拟合并导出 Origin…”。已有有效拟合时沿用选区。尚未计算时自动推荐区间并拟合。保存后生成可编辑的 OPJU 和同名 PNG 组合预览：工程含测量曲线图与拟合结果图，拟合图包含两段拟合线、交点及电流密度标注：选区内实际测量数据以灰线显示，每隔五点显示空心标记，全部选区数据保存在 FitObservations 工作表。拟合选区内为实线，向交点外推的部分为同色虚线；图中文字默认使用 Times New Roman。预览可选择适合窗口或原始尺寸。此功能需要本机安装 Origin。</p>
<p><b>Aurbach CE</b></p>
<p>选择锂铜半电池 .ndax 文件，在 Aurbach CE 工作区可先分析并绘图，再查看结果，也可直接点击「处理并导出 Origin」。工程含归零后的总时间–电压曲线、平均库仑效率和工步明细，并附 PNG 预览。可使用内置论文样式或选择 .otpu 模板。文件的实验工步须与支持的 Aurbach CE 协议吻合。</p>
<p><b>半电池长循环 CE</b></p>
<p>导入多份 NDAX 或蓝电 CSV/XLSX 循环汇总表，逐样品核对活化和展示范围，可手填活化圈数、指定最佳样品及调整展示末圈。导出含论文选段图、完整图和审计工作表的 Origin 工程与 PNG。原生 CEX 请先从蓝电软件导出循环汇总表。</p>
<p><b>批量分析</b></p>
<p>选择多个文件或一个文件夹会进入批量工作区。公共参数先只填入输入框；必须明确点击“应用公共参数到全部行”才会改动各样品。选中行的图上框选先进入草稿，保存后才会使该行结果过期。</p>
<p><b>项目、导出与模板</b></p>
<p>“项目”菜单保存/恢复独立的 <code>.tafelproj</code> 快照，恢复使用嵌入数据而不是悄悄重读源文件。Excel 导出包含电位与计算后的 log(j)；图片导出支持 PNG/TIFF/PDF/SVG。参数模板保存在本机 LocalAppData，独立于项目；加载模板需要明确操作。</p>
<p><b>趋势和参考电极</b></p>
<p>趋势默认用于不同样品或处理条件的描述性对比。交换电流密度 j0 的大小不自动等同于腐蚀严重程度；只有明确选择 jcorr 腐蚀语义且体系可比时，才按该语义解释。若样品的参考电极为空或不一致，趋势界面只给出非阻塞提示，不自动做电位换算或可比性推断。</p>
<p><b>验证边界</b></p>
<p>已用真实 CHI604E 样本验证 Origin 工程导出。自动选区是基于数据的建议，请核对选区与实验条件。</p>
<p>方法说明文件：<a href="TREND_METHODS.md">TREND_METHODS.md</a>（可选择并复制；本窗口不会自动打开网页、发送信息或执行链接）。</p>
""", f"""
<h2>{APP_NAME} · Quick Start</h2>
<p>Choose Import Data or drop local files into the workbench. The app suggests Tafel, Aurbach CE, or Half-Cell Long-Cycle CE from the file name and format. You can also browse by cell type or choose a method manually. Data Files shows source paths and exports. Plot Templates opens the export settings for each method.</p>
<p><b>Single-file Tafel analysis</b></p>
<ol>
  <li>Import a CHI TXT/CSV file or open it from the Tafel workspace.</li>
  <li>Check the electrode area and the cathodic and anodic potential ranges. Type values directly or use the arrows. The vertical axis uses <code>log10(abs(I)×1000/S)</code>.</li>
  <li>Use Select Cathodic or Select Anodic to drag over at least three distinct potentials. Press Esc to stop selecting.</li>
  <li>Calculate the fit. Recalculate after changing the input file, electrode area, or potential ranges.</li>
</ol>
<p><b>Origin projects</b></p>
<p>Confirm the electrode area, then choose Fit and Export to Origin. The app uses a current fit if available and otherwise suggests fitting ranges. The editable OPJU contains a measured curve and a separate fit graph. In the fit graph, the selected observations appear in gray with open markers every five points. Solid lines show the fitted ranges and dashed lines extend them to the intersection. The workbook stores the selected observations in FitObservations. A PNG is exported alongside the project. Export requires Origin on this computer.</p>
<p><b>Aurbach CE</b></p>
<p>Open a Li–Cu half-cell NDAX file that matches the supported Aurbach protocol. Analyze the test to review the result, then export the time–voltage curve, average coulombic efficiency, and step audit. You can use the built-in thesis style or supply an Origin OTPU template.</p>
<p><b>Half-cell long-cycle CE</b></p>
<p>Import NDAX files or Land CSV/XLSX cycle summaries. Review the formation cycles and plot range for each sample, choose the best sample for the suggested plotting range, and adjust the last displayed cycle if needed. The OPJU contains the publication plot, full-cycle plot, and audit tables. Export native CEX files to a cycle summary in the Land software before importing.</p>
<p><b>Batch analysis</b></p>
<p>Select multiple files or a folder. Apply common parameters explicitly to update every sample. Ranges selected on a sample’s preview remain a draft until saved.</p>
<p><b>Projects, exports, and templates</b></p>
<p>Project snapshots (<code>.tafelproj</code>) use embedded data when restored. Excel exports contain potential and calculated log(j). Figures can be exported as PNG, TIFF, PDF, or SVG. Parameter templates are saved locally and can be loaded separately from a project.</p>
<p><b>Trends and reference electrodes</b></p>
<p>The trend view compares samples and test conditions descriptively. Interpret jcorr as a corrosion current density only when the measurement and reference electrodes are comparable. Review the reference electrode warning before comparing potentials.</p>
<p><b>Validation</b></p>
<p>Origin export was tested with measured CHI604E data. Review automatically suggested ranges against the curve and the experimental conditions.</p>
<p>See <a href="TREND_METHODS.md">TREND_METHODS.md</a> for the trend methodology. You can copy the link.</p>
""")


def about_html() -> str:
    return tr(f"""
<h2>关于 {APP_NAME}</h2>
<p><b>应用版本：{APP_VERSION}</b></p>
<p>这是当前唯一维护的 Windows 应用版本。后续功能直接更新同一程序、同一桌面入口和同一源码工程；不会创建第二套版本、安装器或自动更新通道。</p>
<p><b>当前版本更新说明</b></p>
<ul>
  <li>手动 Tafel 拟合、图上阴/阳极区间选择、可解释质量提示；</li>
  <li>文件夹批量分析、筛选管理、趋势分析与论文级图片导出；</li>
  <li>项目快照恢复、实验信息、参数模板与启动默认；</li>
  <li>Excel 绘图数据导出与批量汇总。</li>
  <li>自动或手动选区拟合后导出含测量曲线图和拟合结果图的 Origin 工程及组合预览。</li>
  <li>统一识别 CHI 与 Neware 文件，支持手动选择分析方法。</li>
  <li>统一工作台、原生分析工作区、数据文件与绘图模板入口。</li>
  <li>半电池长循环 CE 活化识别与多样品散点图导出。</li>
  <li>锂铜半电池 Aurbach CE 工步核对、平均库仑效率计算及时间–电压图导出。</li>
</ul>
<p>软件不会自动联网检查、下载或安装更新。有关使用边界、导出和项目恢复，请阅读“快速开始”。</p>
<p>验证覆盖真实 CHI604E 样本及锂铜半电池 NDAX 样本的 Origin 工程导出。</p>
""", f"""
<h2>About {APP_NAME}</h2>
<p><b>Version {APP_VERSION}</b></p>
<p>A Windows desktop app for electrochemical data analysis and publication figures.</p>
<ul>
  <li>Manual Tafel fits and plot-based fitting range selection.</li>
  <li>Batch analysis, descriptive comparisons, and publication-quality image export.</li>
  <li>Project snapshots, experimental metadata, parameter templates, and Excel exports.</li>
  <li>Editable Origin projects and PNG previews for Tafel, Aurbach CE, and half-cell long-cycle CE.</li>
  <li>File-based method suggestions for CHI and Neware data.</li>
  <li>English and Simplified Chinese interface and help.</li>
</ul>
<p>See Quick Start for supported inputs, export options, and project recovery.</p>
""")
