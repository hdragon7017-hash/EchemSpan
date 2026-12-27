# 用 AI Agent 分析电化学数据并导出 Origin 工程

[返回首页](README.md) · [English](MCP.en.md) · [下载 Windows x64 压缩包](https://github.com/hdragon7017-hash/EchemSpan/releases/download/v0.2.2/EchemSpan-v0.2.2-Windows-x64.zip)

EchemSpan v0.2.2 把工作台的八类分析方法开放给支持 **本机 MCP（Model Context Protocol）** 的 AI Agent。一次配置后，你可以直接提供一个文件或文件夹的绝对路径。Agent 通过工具调用 EchemSpan，计算在本机完成。你可以只看数值，也可以生成可编辑的 Origin 工程（`.opju`）和 PNG 预览。

[启用服务](#启用服务) · [Codex](#接入-codex) · [Antigravity](#google-antigravity) · [国内 Agent](#国内-agent-接入) · [其他客户端](#其他-agent-怎么接入) · [合成样例](#第一次试用) · [工具与参数](#工具与参数) · [常见问题](#常见问题)

## 启用服务

**已接入的用户**　v0.2.1 用户可先保存项目，打开「软件更新」→「检查更新」→「下载并重启」，完成后重新连接 MCP。没有更新入口时，请先停止 EchemSpan 的 MCP 服务，按[升级步骤](README.md#软件更新)替换程序和加载库，再重启 AI 客户端。程序路径未变时，沿用原配置即可。

1. 将 Windows x64 ZIP 完整解压到固定目录，保留同目录的 `EchemSpan.exe` 和 `WebView2Loader.dll`。需要 [WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/)。分析和工具调用无需额外安装 Python 或 Node.js。导出 OPJU 和配套 PNG 还需要本机 Origin 和 Windows PowerShell，请先启动一次 Origin 并完成授权。
2. 双击 `EchemSpan.exe`，进入任意分析工作区，打开 **项目与批量 → AI 接入（MCP）**。选择下表中的一种访问模式。
3. 可选的 **常用实验参数** 只填已核实且可复用的条件，例如固定的电极直径。不同样品质量不同时，建议留空活性物质质量。
4. 勾选 **允许本机 Agent 调用** 并点击 **保存设置**。在同一窗口选择配置格式，点击 **复制配置**。保存授权和把配置加入 Agent 两步都要完成。之后 Agent 会在后台启动 EchemSpan，无需保持工作台打开。

| 访问模式 | 可以处理哪些数据 | 工程和预览保存在哪里 |
|---|---|---|
| **按请求路径访问** | 可信 Agent 提交的本机普通文件或文件夹，无需逐个添加目录。只传文件时不会扫描同级文件。 | 每个源文件所在目录下的 `EchemSpan导出`。不同目录分别生成工程。 |
| **仅允许指定目录** | 通过 **添加目录** 指定允许读取的文件夹及其子目录。 | 在 **Origin 导出目录 → 选择目录** 设置一个固定位置。适合同类样品分散在多个目录、需要合并比较的情况。 |

服务默认关闭，已有的限定目录配置升级后仍保留原限制。**按请求路径访问** 只能看到 Agent 提交的路径，无法核实对话原文。若只希望某个实验目录可读，请使用 **仅允许指定目录**。

## 接入 Codex

1. 在 EchemSpan 中选择 **TOML · Codex → 复制配置**。
2. 在 Windows 文件资源管理器地址栏输入 `%USERPROFILE%\.codex`，打开用户配置 `config.toml`。把复制的配置作为独立段落加入文件。已有 `[mcp_servers.echemspan]` 时更新这一段，保留其他配置。自定义了配置目录的用户请使用 Codex 实际读取的文件。
3. 保存文件，重新加载 MCP 服务或完全退出并重启 Codex。请它“列出 EchemSpan 提供的工具”，应当能看到下文四个工具。再用[合成样例](#第一次试用)实际调用一次。

以下为格式示例。直接复制 EchemSpan 生成的内容会自动填好路径。手动填写时把 `<EXE_PATH>` 换成包含文件名的绝对路径，双引号内每个反斜杠写成 `\\`。两个超时值的单位都是秒。[Codex MCP 配置](https://developers.openai.com/codex/mcp/) · [用户配置位置](https://developers.openai.com/codex/config-basic/)

```toml
[mcp_servers.echemspan]
command = "<EXE_PATH>"
args = ["--mcp"]
startup_timeout_sec = 30
tool_timeout_sec = 600
```

## Google Antigravity

[Google Antigravity（反重力）官方 MCP 指南](https://antigravity.google/docs/mcp/) · [用合成样例检查连接](#第一次试用)

先在 EchemSpan 中[启用服务](#启用服务)。桌面版和 IDE 用 **JSON · MCP → 复制配置**。以下三种入口选一种即可，同一台电脑用同一份用户配置时无需重复添加。

| 使用场景 | 从哪里进入 | 保存后怎么检查 |
|---|---|---|
| Antigravity App 桌面版 | 打开 **Plugins → Installed → MCP Servers**，点标题栏的 **Copy Config File Path**。用文本编辑器打开复制出的文件。较早的 2.x 版本入口可能叫 **Customizations**。 | 在 `echemspan` 旁点 **⋮ → Restart**。若未显示服务，重新启动客户端。 |
| Antigravity IDE | 在编辑器右侧 Agent 面板顶部点 **… → MCP Servers → Manage MCP Servers → View raw config**。 | 保存 JSON，重新加载后检查 `echemspan` 的工具列表。 |
| Antigravity CLI | 已配置桌面版时先执行 `agy mcp list`。还没有该服务时可运行下方命令。 | 进入会话输入 `/mcp`，查看连接状态和已启用的工具。 |

**找不到入口时**，桌面版的 Knowledge Work 布局可能隐藏 MCP Servers。可在 **Settings → General → Interface Layout** 切换到 **Software Engineering**。如果弹窗只让填写 Server URL，请返回配置文件入口。EchemSpan 通过本机进程通信，没有服务器 URL。

默认用户配置文件是 `%USERPROFILE%\.gemini\config\mcp_config.json`，实际位置以客户端显示为准。把复制的 `echemspan` 条目并入已有的 `mcpServers`。以下示例额外给一次调用留出 600 秒，便于较慢的 Origin 导出。用 EXE 的完整路径替换 `<EXE_PATH>`，JSON 内的反斜杠需写成 `\\`。

```json
{
  "mcpServers": {
    "echemspan": {
      "command": "<EXE_PATH>",
      "args": ["--mcp"],
      "timeoutSeconds": 600
    }
  }
}
```

使用 CLI 时可运行这条命令。请把双引号里的占位符换成 EXE 的实际路径，命令行里保留普通反斜杠。

```powershell
agy mcp add --type stdio echemspan -- "<EXE_PATH>" --mcp
```

如果只想让 Antigravity 检查和分析数据，可在它的 `echemspan` 对象内增加 `"enabledTools": ["inspect_data", "analyze_data"]`，同时注意 JSON 字段之间的逗号。启用此限制后，当前客户端将看不到两个导出工具。

## 国内 Agent 接入

这里介绍可以启动 Windows 本机进程的客户端。请先[启用服务](#启用服务)，然后按所用客户端选择一行。表中的[通用 JSON](#通用-json-配置)指 EchemSpan 设置窗口 **JSON · MCP → 复制配置** 生成的内容。如果已有其他服务，只合并 `mcpServers` 内的 `echemspan` 项。不要将含个人路径的配置文件上传到代码仓库。

### 桌面应用与 IDE

| 客户端与官方说明 | 添加方法 | 如何确认生效 |
|---|---|---|
| [Cherry Studio 桌面版](https://cherryai.com/docs/zh-cn/advanced-basic/extensions/mcp/) | 进入 **设置 → MCP → MCP 服务器 → 添加**。可选 **从 JSON 导入**，粘贴通用 JSON，或手动填写下方字段。 | 启动服务器，在详情中检查工具。再到 **工作 → 智能体菜单 → 编辑 → MCP** 为要使用的智能体启用该服务。 |
| [腾讯 WorkBuddy 桌面版](https://www.codebuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/MCP-Guide) | 从侧边栏 **插件 → MCP 服务器 → 配置 MCP** 打开配置。通用 JSON 可并入用户文件 `%USERPROFILE%\.workbuddy\mcp.json`。 | 保存后检查绿色连接状态，在本机任务中试用合成样例。 |
| [腾讯 WorkBuddy Code IDE 5.0+（CodeBuddy）](https://www.codebuddy.cn/docs/ide/User-guide/MCP) | 从 **我的 MCP → 配置 MCP** 打开 `%USERPROFILE%\.codebuddy\mcp.json`。添加下方带 `type` 的 JSON 条目。 | 返回 **我的 MCP** 查看连接和工具开关。桌面版 WorkBuddy 和此 IDE 使用不同的配置文件。 |
| [TRAE 中国版](https://docs.trae.cn/ide_add-mcp-servers) | 进入 **设置 → MCP → 添加 → 手动添加**，粘贴通用 JSON。Agent 窗口的运行环境选 **本地**。 | 在本地任务查看 MCP 列表并调用 `inspect_data`。官方文档提示 `command` 不能包含空格，请将程序完整解压到路径无空格的目录，再复制配置。 |
| [Qoder IDE](https://docs.qoder.com/zh/user-guide/chat/model-context-protocol) | 按 `Ctrl+Shift+,` 打开设置，选择 **MCP → 我的服务 → + 添加**，在弹出的 JSON 文件中合并通用配置并保存。 | 检查连接图标，展开查看工具。若 Origin 导出经常超时，可在服务详情调长 **Request Timeout**。 |

手动配置时，服务名填 `echemspan`，类型选 `STDIO`，**命令**填 `EchemSpan.exe` 的完整路径，**参数**单独填一项 `--mcp`。EchemSpan 服务本身无需 API 密钥。客户端接入模型所需的账号或密钥由客户端管理。

**WorkBuddy Code IDE 配置示例**。建议从 EchemSpan 复制已有的 `command` 值，以保留路径转义。

```json
{
  "mcpServers": {
    "echemspan": {
      "type": "stdio",
      "command": "<EXE_PATH>",
      "args": ["--mcp"]
    }
  }
}
```

### Kimi Code 和 Qwen Code

- **[Kimi Code CLI](https://moonshotai.github.io/kimi-cli/zh/customization/mcp.html)**　在 Windows 终端运行下方命令，替换双引号内的程序路径。用 `kimi mcp list` 检查配置，再进入会话输入 `/mcp` 查看已连接的服务和工具。
- **[Qwen Code](https://qwenlm.github.io/qwen-code-docs/zh/developers/tools/mcp-server/)**　把通用 JSON 并入用户级 `%USERPROFILE%\.qwen\settings.json`。运行 `qwen`，在会话中输入 `/mcp` 查看连接、工具和日志，必要时重新连接。

```powershell
kimi mcp add --transport stdio echemspan -- "<EXE_PATH>" --mcp
```

### 接通后先做一次只读检查

在客户端选好支持工具调用的模型，发送“请用 EchemSpan 的 `inspect_data` 检查我给出的合成文件，只报告方法和缺少的参数，不导出”，并附上[合成样例](#第一次试用)保存在本机的绝对路径。确认会话中确实出现工具调用。没有面积预设时应返回 `tafel` 和待确认的 `area`。如果服务已连接但对话中没有工具，请检查它是否绑定到了当前智能体、会话是否在本机、工具是否已启用。

以上 Antigravity 和国内客户端的步骤依据所链接的官方文档整理，尚未逐一实机联调。仅接受远程 URL 的网页、云端任务或同名聊天应用无法通过这里的本机启动命令直接接入。

## 其他 Agent 怎么接入

在 EchemSpan 中启用服务后，选择对应的本机客户端。路径占位符 `<EXE_PATH>` 要连同尖括号一起替换成解压后的 `EchemSpan.exe` 完整路径。客户端的用户配置含本机路径，请留在本机。下列步骤按各客户端的官方文档整理。此版本在 Codex 和 MCP TypeScript SDK 上完成过联调，其他客户端请用下文的合成样例验证。

| 客户端 | 添加服务 | 验证连接 |
|---|---|---|
| [Claude Desktop](https://modelcontextprotocol.io/docs/develop/connect-local-servers) | **Settings → Developer → Edit Config** 打开 `%APPDATA%\Claude\claude_desktop_config.json`，合并下方通用 JSON。 | 从托盘完全退出再启动，在会话的工具列表中找到 EchemSpan。 |
| [Cursor](https://cursor.com/docs/context/mcp) | 把通用 JSON 合并到用户级 `%USERPROFILE%\.cursor\mcp.json`。仅对当前项目配置时可用项目下的 `.cursor/mcp.json`，不要提交含本机路径的文件。 | 重新加载编辑器，确认服务已启用，在 Agent 会话里检查合成数据。 |
| [Gemini CLI](https://geminicli.com/docs/tools/mcp-server/) | 把通用 JSON 合并到用户级 `%USERPROFILE%\.gemini\settings.json`，在自己信任的工作目录启动。 | 执行 `gemini mcp list`，在会话用 `/mcp` 检查工具。未受信任的目录可能不启动本机服务。 |
| [Claude Code](https://code.claude.com/docs/en/mcp) | 在 Windows 终端执行下方的 Claude Code 命令，写入当前用户配置。 | 执行 `claude mcp get echemspan`，也可在会话中输入 `/mcp`。 |
| [OpenCode](https://opencode.ai/docs/mcp-servers) | 在准备使用的工作区执行下方的 OpenCode 命令，检查生成的配置中有无本机绝对路径再决定是否共享。 | 执行 `opencode mcp list`。 |
| [VS Code 中的 GitHub Copilot](https://code.visualstudio.com/docs/agents/reference/mcp-configuration) | 使用本地 Copilot 会话，运行 **Chat: Open Customizations → MCP Servers → Add Server**，选择标准输入输出和 **Global → Copilot Global**。也可使用下方专用 JSON。 | 在同一会话启用工具，确认能实际调用 `inspect_data`。 |

### 通用 JSON 配置

点击 EchemSpan 中的 **JSON · MCP → 复制配置**。已有 `mcpServers` 时，只合并其中的 `echemspan` 条目，不要覆盖其他服务。JSON 字符串中的每个 Windows 反斜杠写成 `\\`。直接复制应用生成的配置即可保留正确的转义。

```json
{
  "mcpServers": {
    "echemspan": {
      "command": "<EXE_PATH>",
      "args": ["--mcp"]
    }
  }
}
```

### Claude Code 和 OpenCode 的命令行

只运行对应客户端的一条命令。双引号内填可执行文件的实际路径，保留引号。命令行中的反斜杠无需加倍。独立的 `--` 用来分隔客户端选项和服务启动命令，最后的 `--mcp` 传给 EchemSpan。

```powershell
claude mcp add --transport stdio --scope user echemspan -- "<EXE_PATH>" --mcp
```

```powershell
opencode mcp add echemspan -- "<EXE_PATH>" --mcp
```

### VS Code 的 Copilot 用户配置

以下示例用于 Copilot 会话的用户配置。默认文件是 `%USERPROFILE%\.copilot\mcp-config.json`，设置了 `COPILOT_HOME` 时使用该目录下的 `mcp-config.json`。只想开放只读工具时，把 `tools` 缩减为 `["inspect_data", "analyze_data"]`。若当前客户端使用顶层 `servers` 的其他配置格式，请按该客户端的添加向导填写。

```json
{
  "mcpServers": {
    "echemspan": {
      "type": "stdio",
      "command": "<EXE_PATH>",
      "args": ["--mcp"],
      "tools": ["inspect_data", "analyze_data", "export_origin", "process_batch"]
    }
  }
}
```

其他带图形配置页的 Agent 也可逐项填写。服务名称填 `echemspan`，传输方式选 `stdio`，命令填 EXE 的绝对路径，参数列表只有一项 `--mcp`。使用表单时无需给路径额外加引号。服务不提供 HTTP 地址或 SSE 端点。只有远程 URL 输入框的网页客户端无法直接启动这份 Windows 程序。使用远程工作区时，先确认 Agent 在能访问程序、数据和 Origin 的同一台 Windows 电脑上运行。

## 第一次试用

下载仓库中的 [Tafel 合成样例 sample.txt](validation/batch-fixtures/group-a/sample.txt) 到本机。可在 GitHub 文件页面选择 **Download raw file**。此文件仅用于验证，不包含真实实验结果，也不随 Windows 压缩包分发。使用限定目录模式时请存入已授权目录。

1. 把下面引号里的文字替换成已下载文件的绝对路径，再发给 Agent。不要发送网页链接。

   > 用 EchemSpan 检查「合成文件的绝对路径」，告诉我分析方法和缺少的参数，先不要导出。

2. 这个样例的表头没有电极面积。若未设置预设，工具应返回 `needs_input`，并在 `required` 中列出 `area`。再发送下列请求。

   > 这个合成样例的电极面积是 1.13 cm²。自动选择 Tafel 拟合区间，告诉我交换电流密度，并导出可编辑的 Origin 工程和 PNG，返回保存路径。

3. 该样例的交换电流密度应约为 **0.729378 mA/cm²**。打开 OPJU 可核对实测图、拟合图和数据表。没有安装 Origin 时，把第二步改成“只计算并返回指标”。**1.13 cm² 仅供此样例使用。**

### 日常使用可以这样说

| 目标 | 给 Agent 的请求 |
|---|---|
| 只给文件路径 | “以后收到实验文件路径时，先用 EchemSpan 识别。条件齐全就分析并导出 Origin 工程和 PNG，缺少条件时只询问缺少的部分。” 后续可在同一对话中直接发送绝对路径。 |
| 仅查看结果 | “用 EchemSpan 分析「文件路径」，报告方法、实际采用的参数、关键指标和单位，不生成文件。” |
| 批量处理 | “检查「文件夹路径」中的对称电池循环数据，确认后按样品叠图，保留全时长，导出工程并列出 S01、S02 对应的文件。” |
| 指定方法或顺序 | “按我列出的两个文件路径依次分析全电池倍率性能，分别读取各自活性质量。质量不明时先问我。” |

## 工具与参数

桌面端负责读取数据和计算，Agent 负责选择工具、转达待确认信息和解释结果。若目标明确，可以直接请求导出，无需手动按顺序调用四个工具。

| 工具 | 适用场景 | 是否写入分析结果 |
|---|---|---|
| `inspect_data` | 核查候选方法、所需参数和可用文件。部分工步边界和拟合范围要到实际分析时才能确认。 | 否 |
| `analyze_data` | 计算每份样品的指标和单位，适合先做数值核对。 | 否 |
| `export_origin` | 重新分析指定输入，生成可编辑的 OPJU 和同名 PNG。 | 是 |
| `process_batch` | 处理文件夹或有序路径列表，按方法与输出目录分组，生成工程及该方法支持的对比图。 | 是 |

当前这四个工具不提供任意命令执行、修改原始数据、另选任意输出路径或导出 Excel 的操作。需要 Excel、PDF 或调整绘图外观时，请使用桌面工作台相应功能。

### 给 Agent 开发者的调用示例

工具参数必须包含 `path`（文件或文件夹绝对路径）或 `paths`（有序绝对路径数组），二选一。方法明确时可加 `method`，参数放在 `options` 中。两者对本次调用内所有样品生效。实验条件不同时，分开调用或让程序逐个读取文件记录。

以下是 `analyze_data` 的参数对象。示例中的占位符需替换为实际路径，JSON 反斜杠需要转义。若文件已记录面积且能识别方法，保留 `path` 一项即可。

```json
{
  "path": "<ABSOLUTE_SAMPLE_PATH>",
  "method": "tafel",
  "options": {"area": 1.13}
}
```

这是 `process_batch` 的有序输入示例。请仅在实验类型已确认时指定方法。

```json
{
  "paths": ["<FIRST_NDAX_PATH>", "<SECOND_NDAX_PATH>"],
  "method": "symmetric_cycle"
}
```

### 八种分析方法

参数优先顺序为 **本次明确指定的值 → 文件记录或可识别的程序工步 → 已保存的预设**。若数据冲突或仍缺少必要条件，请核对仪器记录后补充，避免把样例参数套用到实测数据。

| 方法标识 | 支持的输入 | 用途及参数 |
|---|---|---|
| `tafel` | CHI TXT / CSV | 计算交点电位和交换电流密度。需要电极面积 `area`（cm²）。可读取数据表前带单位的表头，如 `Electrode Area (cm2) = 1.13`。默认自动拟合。手动拟合用 `bounds`，依次为阴极下限、阴极上限、阳极下限、阳极上限（V）。 |
| `aurbach` | NDAX | 从储锂、循环和剥离工步计算平均库仑效率。可选 `area`（cm²）用于归一化标注。 |
| `long_ce` | NDAX / CEX / 受支持的 CSV、XLSX 汇总表 | 核对逐圈容量与库仑效率。汇总表需给出活化圈数 `activation`，确认无活化时填 0。可选电极直径 `diameter`（mm）。 |
| `cycle_profiles` | NDAX / CEX | 半电池充放电曲线和过电位。需要 `diameter`（mm），可选 `activation`、正式圈编号数组 `cycles` 和过电位范围 `from`、`to`。 |
| `symmetric_cycle` | NDAX / CEX | 对称电池循环性能。默认导出全时长电压图，核对时间（h）、电压（mV）和极化变化。 |
| `symmetric_rate` | NDAX / CEX | 对称电池倍率性能。按不同电流阶段比较电压响应和极化变化。 |
| `full_cycling` | NDAX / CEX | 全电池循环性能。计算比容量需使用活性物质质量 `mass`（mg），文件已有有效值时可省略。可选化成圈数 `formation`、正极面载 `loading`（mg/cm²）和 `cycles`。 |
| `full_rate` | NDAX / CEX | 全电池倍率性能。核对各阶段容量表现，质量、化成、面载和选圈参数同全电池循环。 |

**指定充放电圈号**　对 `cycle_profiles`、`full_cycling` 和 `full_rate`，可在 `options` 中传入 `"cycles": [1, 2, 5]`。按扣除活化或化成后的正式圈编号填写。逐个查看返回的 `items` 中的 `params.cycles`（实际绘图圈号）、`params.omitted`（跳过的圈号）和 `params.profileRanges`（可绘制的区间，含两端）。若样品仅前两圈完整，第 5 圈会被跳过，前两圈仍可绘图。

省略 `method` 时，程序结合格式、文件与目录名称、工步和记录判断。比如对称电池自动判别至少需要两个可核对的正反向循环，且两侧平台位于零电压两侧。有效电流绝对值的极差超过最大值的 10% 时提示多档电流。缺少名称提示的 NDAX 还需符合等时长、等电流绝对值、无电压截止的正反向循环程序。实验条件不清楚时，请核对返回的 `route`、活化或化成边界及自动拟合区间。

## 批量处理和返回结果

- **选取文件。** 传单文件只处理该文件。传目录会按名称递归检查子目录，跳过重复路径、隐藏项、链接、锁文件、原有工程和 `EchemSpan导出` 子目录。程序可能读取候选文本的表头或工作簿结构来区分数据和说明文件。需要固定顺序时传 `paths`。单次最多 256 个有效文件。
- **检查和分组。** 先核对整批输入。缺参或出现无效数据时不开始导出。Tafel 每个样品单独出一份双图工程。其他方法按分析类型和输出目录分组，每个工程最多 32 个样品。相同方法的跨目录叠图可通过限定目录模式和统一输出目录完成。
- **核对样品。** 返回 `structuredContent` 及等值 JSON 文本。用 `items[].source` 中的序号和相对路径区分同名样品。序号在按请求路径模式下对应传入路径顺序，在限定目录模式下对应授权目录顺序。每组的 `sample` 从 S01 开始。指标和单位见 `metrics`。工程与预览路径见 `outputs[].opju` 和 `outputs[].png`，其中 `itemNumbers` 按从 1 开始的序号指向 `items`。
- **保护已有结果。** 源文件在分析和导出之间发生变化时，程序会停止该工程。OPJU 或 PNG 任一重名都会改用新编号。图页和图层保留 Origin 新建图或所载模板的尺寸。不同电脑上的图形比例可能不同。

| 返回状态 | 下一步 |
|---|---|
| `ok` | 核对方法、样品对应关系和实际参数。只读请求的 `outputs` 为空。 |
| `needs_input` | 查看 `items[].required` 和 `candidates`。例如 `method` 要确认分析方法，`mass` 要确认活性质量。补齐后再次提交原路径及确认的值。 |
| `error` | 检查返回的提示、文件格式、访问权限、参数和本机 Origin 环境。 |
| `partial` | 已有部分工程写入。先核对 `outputs` 中的路径，只对失败或未完成的样品重试。 |

## 常见问题

- **工具找不到或升级后出现配置无效。** 检查 EXE 和加载库是否在一起，确认命令指向当前版本，参数为 `--mcp`。如果移动过程序，请重新复制配置。完全退出旧客户端再启动，让它重新加载服务。工具能列出后还要确认 EchemSpan 中已勾选允许调用并保存。
- **路径被拒绝。** 使用本机磁盘普通文件或子目录的绝对路径。不接受相对路径、整盘、网络共享、目录链接或备用数据流。限定目录模式下请检查允许读取的目录。不要把文件路径自行扩大到上级目录。
- **数值能算，导出失败。** 先保存正在编辑的 Origin 工程，确认本机 Origin 可用、Windows PowerShell 可运行、目标目录可写。导出串行执行。超时后先检查输出目录，中断可能只留下 PNG。大批量可拆成多次请求。
- **如何关闭。** 在 EchemSpan 取消勾选 **允许本机 Agent 调用** 并保存。新请求立即失去权限，正在写入的工程可能继续完成。要移除连接，可再删除客户端中对应的服务条目。

## 数据与隐私

服务通过标准输入输出通信，不监听网络端口。分析结果只返回必要的文件标识、参数、指标及导出位置，不返回整张原始数据表或曲线数组。**使用云端模型时，输入的绝对路径、文件名和结果摘要仍可能发送给服务商。** 目录限制只约束 EchemSpan，Agent 自身可能另有终端或文件读取权限。

配置保存在当前用户的 `%LOCALAPPDATA%\EchemSpan\mcp-v1.json`。请勿公开这个文件、含个人路径的 Agent 配置或真实实验数据。Origin 工程和核验表可能包含原始记录和文件路径，分享前请逐项检查。
