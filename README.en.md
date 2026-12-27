<div align="center">

[简体中文](README.md)　·　**English**

<a href="https://github.com/hdragon7017-hash/EchemSpan/releases/latest">
  <img src="design/download-en.svg" width="396" alt="Download the latest EchemSpan release for Windows x64">
</a>

[**Download v0.2.2 · Windows x64 ZIP**](https://github.com/hdragon7017-hash/EchemSpan/releases/download/v0.2.2/EchemSpan-v0.2.2-Windows-x64.zip)　·　[MCP setup](MCP.en.md)　·　[Release notes](https://github.com/hdragon7017-hash/EchemSpan/releases/tag/v0.2.2)

# EchemSpan

[![Free for noncommercial research · Commercial license required](https://img.shields.io/badge/License-Noncommercial-087F78?style=flat-square)](LICENSE)　[Free for noncommercial research · Commercial license required](LICENSE)

**Electrochemical data analysis and scientific plotting**

Fit Tafel curves, analyze battery cycling data, and compare samples. Review the raw measurements alongside your results, then export publication figures or editable Origin projects.

Windows x64　·　English & Chinese　·　No installation required　·　Tauri + Rust

[Quick start](#quick-start)　·　[Analysis methods](#analysis-methods)　·　[Scientific plotting](#scientific-plotting)　·　[Validation](validation/VALIDATION.md)

</div>

> **v0.2.2** improves Windows proxy support and update error messages. It offers an [in-app upgrade](#software-updates) for early builds labeled v0.2.1 that lacked the Neware NDC 5 import and full-cell cycling plot fixes. The public GitHub v0.2.1 release already included those fixes. The calculations are unchanged. [Release notes](releases/v0.2.2.md) · [Validation](validation/VALIDATION.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="design/en/HomeDark.png">
  <img src="design/en/Home.png" width="100%" alt="EchemSpan home screen with eight analysis workspaces grouped by cell type and method">
</picture>

## Quick start

1. **Download and extract.** Extract the [Windows x64 ZIP](https://github.com/hdragon7017-hash/EchemSpan/releases/download/v0.2.2/EchemSpan-v0.2.2-Windows-x64.zip) to a permanent folder. Keep `EchemSpan.exe` and `WebView2Loader.dll` together.
2. **Switch to English and import data.** If the home screen opens in Chinese, click **EN** in the top bar. Choose a method and import one or more files. You can also drag a folder onto the home screen and review the suggested file groups before importing.
3. **Check the parameters and curves.** Confirm the electrode area, number of activation cycles, or active material mass against your experiment notes. Click **Apply** after making changes. Select **Classic view** to see the plot and data table side by side with the controls.
4. **Save or export.** Press **Ctrl + S** to save the current workspace as an `.esproj` project. Reopen it from the home screen. Click **Excel** above the plot to export the current sample, or choose **Projects & batch → Export all to Excel** for the entire workspace.

> **Requirements**　The executable and loader total 7.33 MiB. The app requires the [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/). Analysis and figure export work without Python or Qt. Creating OPJU projects also requires a local installation of Origin and access to Windows PowerShell.

## Software updates

Open **Software updates** at the lower left of Home to see your version, check manually, or disable automatic checks. By default, the desktop app checks GitHub for a stable release on launch at most once every 24 hours. Analysis and plotting work offline. Update requests exclude experiment files, paths, and results.

**Update from v0.2.1**　Save your projects and close other EchemSpan windows. At the lower left of Home, open **Software updates** and select **Check for updates**. Verify that the target is v0.2.2, choose **Download and restart**, and confirm the version on the same panel after restart. Manual checks are available immediately.

**Manual upgrade for older versions or a failed online update**　Save your projects, close EchemSpan, and stop any connected MCP servers for EchemSpan. [Download v0.2.2](https://github.com/hdragon7017-hash/EchemSpan/releases/download/v0.2.2/EchemSpan-v0.2.2-Windows-x64.zip) and extract the ZIP. Copy both `EchemSpan.exe` and `WebView2Loader.dll` into the original application folder, replacing those two files. Keep your projects and data. Reopen **Software updates** to confirm v0.2.2. Keeping the original path preserves your shortcuts and MCP configuration.

**Offline upgrade**　No VPN is required to run or upgrade the app offline. If GitHub is unavailable, transfer the original ZIP from the publisher using another device or a USB drive. Compare its SHA-256 with the value published by the author before following the manual steps above.

**Future updates**　Read the release notes, defer the reminder, or skip that version. Save open projects before selecting **Download and restart**. EchemSpan verifies the package and tests the new executable before replacing the old one in place. Your settings stay intact. Reconnect MCP or restart the AI client after the update.

## AI access (MCP)

Give Codex or another local MCP client an absolute file or folder path. It can check inputs, calculate metrics, or export editable Origin projects and PNG previews. If the method or a required parameter is unclear, the agent can ask before exporting.

1. Open any workspace, then **Projects & batch → AI access (MCP)**. Access starts disabled.
2. For a trusted client, **Use requested paths** saves results in `EchemSpan导出` under each source folder. To limit access, choose **Only allow selected folders** and select input folders and a single output folder.
3. Check **Allow local agents** and click **Save settings**. Choose **TOML · Codex** or **JSON · MCP**, click **Copy config**, merge the entry into the client configuration and reload the client. The agent can now start EchemSpan in the background.

> Use EchemSpan to analyze the symmetric-cell cycling data in `<absolute folder path>`. Overlay the samples, export the Origin project and PNG, and report the sample IDs and saved paths.

Replace the placeholder with a local path. Folders include subfolders. Calculations run locally. Cloud agents may receive paths, settings and result summaries.

[Codex](MCP.en.md#configure-codex) · [Google Antigravity](MCP.en.md#google-antigravity) · [Chinese agent clients](MCP.en.md#chinese-agent-clients) · [Other clients](MCP.en.md#other-local-agents)

The guide includes Cherry Studio, Tencent WorkBuddy desktop and WorkBuddy Code IDE, TRAE China, Qoder IDE, Kimi Code CLI and Qwen Code. [Try the synthetic sample](MCP.en.md#first-test-with-synthetic-data) or [check settings for all eight methods](MCP.en.md#analysis-methods-and-settings).

## Analysis methods

| System | Workspace | What you can inspect and compare |
| :--- | :--- | :--- |
| Electrochemical kinetics | Tafel fitting | Cathodic and anodic fit ranges, branch slopes, intersection potential, and exchange current density |
| Li–Cu half-cell | Aurbach CE | Lithium reservoir formation, cycling and stripping steps, and average coulombic efficiency (CE) |
| Li–Cu half-cell | Long-term CE | Capacity and CE by cycle, with both the full trace and a selected range for publication |
| Li–Cu half-cell | Charge–discharge profiles | Voltage–capacity curves for selected cycles and overpotentials for plating, stripping, and nucleation |
| Symmetric cell | Cycling performance | Full voltage–time trace, polarization voltage by cycle, and anomaly flags |
| Symmetric cell | Rate performance | Voltage response and changes in polarization at each current step |
| Full cell | Cycling performance | Specific discharge capacity and CE on dual axes, plus profiles for representative cycles |
| Full cell | Rate performance | Capacity at each rate, capacity recovery, and charge–discharge profiles |

**Manual cycle selection**　Half-cell profiles, full-cell cycling and full-cell rate tests show the available formal cycle numbers for each sample. Each sample skips missing or incomplete pairs independently. When none of the requested profiles are available, the overpotential results or full-cell performance plot remain available for analysis and export.

**Input formats**　Use CHI text files for Tafel fitting. Battery workspaces support Neware NDAX and LAND CEX files depending on the method. If an earlier version reported `unsupported version` for an NDC 5 file, import the original NDAX directly and check the active mass and formation count. The full-cell cycling graph uses `Coulombic efficiency (%)` on the right, outward ticks on all three scales and no grid by default. Long-term CE analysis also accepts CSV and XLSX cycle summaries. These summaries lack the point-by-point measurements needed to reconstruct charge–discharge curves or calculate overpotentials.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="design/en/AnalysisDark.png">
  <img src="design/en/Analysis.png" width="100%" alt="Tafel workspace with sample and fit controls on the left and the two fitted branches and their intersection on the right">
</picture>

*The plots and numerical results in these screenshots use the [synthetic CHI sample](samples/synthetic_chi_case1.txt).*

### Try a Tafel fit with sample data

Open the [synthetic CHI sample](samples/synthetic_chi_case1.txt), click **Download raw file**, and import the text file into **Tafel fitting**. Set the electrode area, then click **Cathodic** and drag across the first potential range on the plot. Repeat with **Anodic** for the second range and click **Apply**.

| Electrode area | Cathodic range | Anodic range |
| :---: | :---: | :---: |
| 1.13 cm² | −0.06 to −0.03 V | 0.03 to 0.06 V |

Inspect the fitted lines and their intersection, then export the results to Excel. These settings are specific to the synthetic sample. For your own measurements, use the actual electrode area and select the linear region of each branch.

## Scientific plotting

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="design/en/PlotSettingsDark.png">
  <img src="design/en/PlotSettings.png" width="100%" alt="Plot settings with a live curve preview and controls for axes, fonts, and line styles">
</picture>

| Goal | How to do it |
| :--- | :--- |
| Compare samples | Choose **Projects & batch → Compare samples**, select the samples to overlay, and edit the legend and colors. |
| Prepare a publication figure | Open **Classic figures and export**. Set the figure dimensions, font size, and line width, then export PNG, TIFF, SVG, or vector PDF. Raster images default to 600 dpi. |
| Continue editing in Origin | Export measured and fitted Tafel curves as two panels. In a battery workspace, choose **Origin · All plots and audit sheets** to create an OPJU project and a PNG preview. All modules use the default page and layer dimensions and proportions of a new line graph in your local Origin installation. You can resize the graphs in Origin after export. |
| Preserve your analysis | Save an `.esproj` project to keep the original inputs, applied parameters, and plot settings. Import older Tafel projects (`.tafelproj`) from the home screen. |

> Publication figures and sample overlays retain the current zoom level on export. Click **Reset zoom** to export the full curve. Symmetric cell plots show the entire recording by default.

## Research privacy

Open **Research privacy** in the home sidebar or the workspace project menu. EchemSpan cleans up verified, inactive temporary folders on startup by default. You can also select **Clear temporary files**. Turning off automatic cleanup does not enable automatic saving of measurements or input paths during routine analysis and plotting.

Opening projects and exporting PDF or Origin files can require temporary files. Saved `.esproj` projects include original data. Review them before sharing. Cleanup preserves active files, unmarked older folders, saved projects and exports, appearance, language and saved presets. It does not clear records maintained by Windows, WebView2 or Origin.

### Project integrity and safe saving

Starting with v0.1.4, the desktop app checks source contents when saving a project. If a file changed, review it and reimport it. New `.esproj` files include a manifest for checking samples and settings when reopened. Older projects still open. Save them under a new name to add the manifest. Use a new filename for each export.

## Documentation and validation

The detailed guides and validation records below are in Chinese.

[User guide](GUIDE.md)　·　[Trend analysis methods](TREND_METHODS.md)　·　[Numerical and export validation](validation/VALIDATION.md)　·　[Synthetic precision report (Chinese)](validation/PRECISION.md)　·　[Build instructions](prototype/README.md)　·　[Report an issue](https://github.com/hdragon7017-hash/EchemSpan/issues)

## License and citation

**© 2026 hdragon7017-hash**　·　[License](LICENSE)　·　[Third-party notices](THIRD_PARTY_NOTICES.md)　·　[Research disclaimer](DISCLAIMER.md)

Personal study, noncommercial teaching and noncommercial research are free of charge. Private modifications are permitted within the license terms. You retain your rights in your data and may publish figures and results from permitted use in papers, theses, reports and supplementary materials.

Internal business R&D, commercial contract analysis, paid services, commercial integration and resale require prior written permission. See the [license](LICENSE) before redistributing software or modifications. Please share the [official download](https://github.com/hdragon7017-hash/EchemSpan/releases/latest). This is a custom source-available license. Third-party terms continue to apply.

Citation is welcome and voluntary. Choose **Cite this repository** on GitHub or see [CITATION.cff](CITATION.cff).

> hdragon7017-hash (2026). *EchemSpan* (v0.2.2) [Computer software]. [EchemSpan](https://github.com/hdragon7017-hash/EchemSpan).

[Licensing inquiries](https://github.com/hdragon7017-hash/EchemSpan/issues/new?title=Licensing%20inquiry) are public. Please post only a general request and leave out personal contact information, research data and confidential details.
