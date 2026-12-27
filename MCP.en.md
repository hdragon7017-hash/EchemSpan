# Connect an AI agent to EchemSpan

[中文指南](MCP.md) · [English home](README.en.md) · [Download EchemSpan](https://github.com/hdragon7017-hash/EchemSpan/releases/latest)

EchemSpan v0.2.2 provides a local Model Context Protocol (MCP) server for electrochemical data analysis. A compatible local agent starts `EchemSpan.exe --mcp` and communicates through standard input and output. You can give the agent an absolute path to a measurement file or folder, ask it to analyze the data, and request an editable Origin project and PNG preview.

The program runs on Windows x64 and needs the Microsoft Edge WebView2 Runtime. OPJU export also requires a licensed local Origin installation and Windows PowerShell. EchemSpan does not bundle an AI model, Python or Node.js. The agent may have its own requirements.

[Codex](#configure-codex) · [Google Antigravity](#google-antigravity) · [Chinese agent clients](#chinese-agent-clients) · [Other clients](#other-local-agents) · [Try the sample](#first-test-with-synthetic-data)

## Enable access in EchemSpan

**Existing users**　On v0.2.1, save open projects and select **Software updates → Check for updates → Download and restart**. Reconnect MCP after upgrading. If the update panel is unavailable, stop the EchemSpan MCP server, follow the [upgrade instructions](README.en.md#software-updates), and restart your AI client. Your configuration still works if the executable path stays the same.

1. Download and extract the complete Windows ZIP. Keep `EchemSpan.exe` and `WebView2Loader.dll` together. Open EchemSpan and choose any analysis workspace.
2. Open **Projects & batch → AI access (MCP)**. If the interface opens in Chinese, select **EN** on the home screen.
3. Select an access mode and review the optional experiment defaults.
   - **Use requested paths** lets a trusted agent submit a local file or folder without adding it to a list first. Projects are placed in an `EchemSpan导出` folder beside each source file. The service sees paths sent by the agent and cannot verify the words in your conversation.
   - **Only allow selected folders** restricts the service to the data folders you add and writes projects to the output folder you choose. Select both the input and output folders before enabling this mode.
4. Check **Allow local agents** and select **Save settings**. Access is disabled initially. Existing restricted-folder settings remain restricted after an upgrade unless you change them.
5. Select **TOML · Codex** or **JSON · MCP** and copy the configuration shown in the dialog. Add the entry to the appropriate agent configuration, preserving its other entries. Moving the executable requires updating the command path.
6. Reload the agent's MCP servers or restart the agent. Ask it to list EchemSpan's tools, then try the synthetic example below.

EchemSpan stores the setting for the current Windows user in `%LOCALAPPDATA%\EchemSpan\mcp-v1.json`. Do not share that file. To revoke access, uncheck **Allow local agents** and save. New calls will be denied. An export already writing may continue.

## Configure Codex

Codex reads its user configuration from `%USERPROFILE%\.codex\config.toml`. In the EchemSpan dialog, select **TOML · Codex**, copy the generated entry and merge it into that file. If an entry named `echemspan` is already present, update that entry instead of adding a duplicate. Keep the executable at the copied path.

The following illustrates the format. Replace `<EXE_PATH>` with the full local path to the executable. In a TOML double-quoted string, represent each Windows backslash as two backslashes. Copying the dialog's entry handles quoting for you.

```toml
[mcp_servers.echemspan]
command = "<EXE_PATH>"
args = ["--mcp"]
startup_timeout_sec = 30
tool_timeout_sec = 600
```

Restart Codex or reload its MCP servers after editing the configuration. Then ask Codex to list the EchemSpan tools. The server should expose `inspect_data`, `analyze_data`, `export_origin` and `process_batch`. Codex documents [MCP configuration](https://developers.openai.com/codex/mcp/) and [configuration file locations](https://developers.openai.com/codex/config-basic/).

### Standard JSON for local MCP clients

For a local MCP client that accepts an `mcpServers` JSON object, use the JSON entry from the dialog. Consult that client's documentation for its configuration location and merge rules. Replace the placeholder with your actual full executable path and escape Windows backslashes in JSON.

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

## Google Antigravity

[Official MCP guide](https://antigravity.google/docs/mcp/) · [Test with a synthetic file](#first-test-with-synthetic-data)

First [enable access](#enable-access-in-echemspan). For the app or IDE, select **JSON · MCP → Copy config** in EchemSpan. Choose one of the following entry points. Clients sharing the same user configuration need only one entry.

| Client | Where to configure | How to verify |
|---|---|---|
| Antigravity App | Go to **Plugins → Installed → MCP Servers** and click **Copy Config File Path** in the header. Open that file in a text editor. Earlier 2.x versions may call this section **Customizations**. | Choose **⋮ → Restart** next to `echemspan`, or restart the app if the entry has not appeared. |
| Antigravity IDE | In the agent side panel, select **… → MCP Servers → Manage MCP Servers → View raw config**. | Save, reload and check the available tools for `echemspan`. |
| Antigravity CLI | Run `agy mcp list` first. If the server is missing, use the command below. | Enter `/mcp` in a session to see connection status and enabled tools. |

In the app, the Knowledge Work layout can hide MCP Servers. Choose **Settings → General → Interface Layout → Software Engineering** to see the section. If prompted for a Server URL, return to the config file. EchemSpan runs as a local process.

The default user file is `%USERPROFILE%\.gemini\config\mcp_config.json`. Follow the path shown by the client. Merge the `echemspan` entry into the existing `mcpServers` object. The optional timeout below allows up to 600 seconds for an Origin export. Replace `<EXE_PATH>` with the full executable path and escape each backslash in JSON.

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

For the CLI, replace the placeholder and keep normal Windows backslashes inside the quotes.

```powershell
agy mcp add --type stdio echemspan -- "<EXE_PATH>" --mcp
```

To restrict this Antigravity entry to read-only tools, add `"enabledTools": ["inspect_data", "analyze_data"]` to its `echemspan` object, separating JSON properties with commas. This hides both export tools in this client.

## Chinese agent clients

These instructions cover clients that can run a process on the local Windows computer. [Enable access](#enable-access-in-echemspan) first. [Standard JSON](#standard-json-for-local-mcp-clients) means the output of **JSON · MCP → Copy config** in EchemSpan. If other servers are already configured, merge only the `echemspan` entry under `mcpServers`. Keep personal paths out of shared repositories.

### Desktop apps and IDEs

| Client and official reference | Setup | Check |
|---|---|---|
| [Cherry Studio](https://cherryai.com/docs/zh-cn/advanced-basic/extensions/mcp/) | In **Settings → MCP → MCP Servers → Add**, import the standard JSON or enter the fields manually. | Start the server and inspect its tools. In **Work**, open the agent menu and select **Edit → MCP** to enable it for that agent. |
| [Tencent WorkBuddy desktop](https://www.codebuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/MCP-Guide) | Use **Plugins → MCP Servers → Configure MCP**. Merge the standard JSON into `%USERPROFILE%\.workbuddy\mcp.json` for user-level access. | Look for a green connection indicator and try a local task. |
| [Tencent WorkBuddy Code IDE 5.0+ (CodeBuddy)](https://www.codebuddy.cn/docs/ide/User-guide/MCP) | In **My MCP → Configure MCP**, open `%USERPROFILE%\.codebuddy\mcp.json`. Use the explicit `type` example below. | Return to **My MCP** and check tool availability. The IDE and WorkBuddy desktop have separate settings files. |
| [TRAE China](https://docs.trae.cn/ide_add-mcp-servers) | Choose **Settings → MCP → Add → Add manually** and paste the standard JSON. In the Agent window select **Local**. | Call `inspect_data` in a local task. TRAE documents a restriction on spaces in `command`. Extract the entire app to a path without spaces before copying the config. |
| [Qoder IDE](https://docs.qoder.com/zh/user-guide/chat/model-context-protocol) | Press `Ctrl+Shift+,` and choose **MCP → My Services → + Add**. Merge the standard JSON in the editor and save. | Check the link icon and expand the tool list. Increase **Request Timeout** in the service details if needed for Origin exports. |

For manual entry use the name `echemspan`, transport `stdio`, the absolute executable path in **Command**, and one argument `--mcp`. EchemSpan itself requires no API key. Your client manages credentials for its model.

**WorkBuddy Code IDE example**. Use the escaped command value from EchemSpan.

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

### Kimi Code and Qwen Code

- **[Kimi Code CLI](https://moonshotai.github.io/kimi-cli/en/reference/kimi-mcp.html)**. Replace the quoted path in the command below. Run `kimi mcp list` to check registration, then `/mcp` in a session to check connected servers and loaded tools.
- **[Qwen Code](https://qwenlm.github.io/qwen-code-docs/en/developers/tools/mcp-server/)**. Merge the standard JSON into `%USERPROFILE%\.qwen\settings.json`. Run `qwen` and enter `/mcp` to view tools, check logs or reconnect.

```powershell
kimi mcp add --transport stdio echemspan -- "<EXE_PATH>" --mcp
```

### Verify with a read-only call

Select a tool-capable model. Ask the agent to call `inspect_data` with the absolute path of the [synthetic file](#first-test-with-synthetic-data) and report the method and missing fields without exporting. Look for an actual tool call. Expect `tafel` and a request for `area` if there is no saved area. If tools are missing, check the current agent's bindings, execution host and tool permissions.

The Antigravity and Chinese client setup steps follow the linked documentation. These clients have not been individually tested with this release. A hosted task or web chat that accepts only remote URLs cannot launch this local executable directly.

## Other local agents

Enable access in EchemSpan first. Follow the instructions for your client below. Each client must be able to start a local Windows process. Replace `<EXE_PATH>` with the absolute path of `EchemSpan.exe`. In a shell command, keep the quotes and use normal Windows backslashes. In JSON, escape each backslash. Keep configuration files containing machine-specific paths out of shared repositories.

The steps below follow each client's documentation. This release was tested with Codex and the MCP TypeScript SDK. Verify your own client with the synthetic sample below.

| Client | Setup | Check |
|---|---|---|
| [Claude Desktop](https://modelcontextprotocol.io/docs/develop/connect-local-servers) | Use **Settings → Developer → Edit Config**. Merge the [standard JSON](#standard-json-for-local-mcp-clients) into `%APPDATA%\Claude\claude_desktop_config.json`. | Quit completely, restart and check the tools in chat. |
| [Cursor](https://cursor.com/docs/context/mcp) | Merge the [standard JSON](#standard-json-for-local-mcp-clients) into `%USERPROFILE%\.cursor\mcp.json` for user access, or `.cursor/mcp.json` in a single project. | Reload the editor, enable the server and ask the agent to inspect the sample. |
| [Gemini CLI](https://geminicli.com/docs/tools/mcp-server/) | Merge the [standard JSON](#standard-json-for-local-mcp-clients) into `%USERPROFILE%\.gemini\settings.json`. Start in a folder you trust. | Use `gemini mcp list`, then `/mcp` in the session. Untrusted folders may prevent stdio connections. |
| [Claude Code](https://code.claude.com/docs/en/mcp) | Run the Claude Code command below in a Windows terminal to add a user-level entry. | Run `claude mcp get echemspan` or use `/mcp` in a session. |
| [OpenCode](https://opencode.ai/docs/mcp-servers) | Run the OpenCode command below in the intended workspace. | Run `opencode mcp list`. |
| [GitHub Copilot in VS Code](https://code.visualstudio.com/docs/agents/reference/mcp-configuration) | In a local Copilot session use **Chat: Open Customizations → MCP Servers → Add Server**. Select stdio and **Global → Copilot Global**, or use the dedicated JSON below. | Enable the tools in that session and call `inspect_data`. |

Choose the command for your client. The standalone `--` separates client options from the server command. Pass `--mcp` as the executable's only argument.

```powershell
claude mcp add --transport stdio --scope user echemspan -- "<EXE_PATH>" --mcp
```

```powershell
opencode mcp add echemspan -- "<EXE_PATH>" --mcp
```

For Copilot sessions in VS Code, the user file defaults to `%USERPROFILE%\.copilot\mcp-config.json`. If `COPILOT_HOME` is set, use `mcp-config.json` there. Keep just the first two tools for read-only use. If your client uses a top-level `servers` key, follow its own setup wizard.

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

For other clients with a local server form, enter the name `echemspan`, transport `stdio`, the executable path in the command field, and `--mcp` as one argument. EchemSpan has no HTTP or SSE endpoint. A client that accepts only remote URLs cannot launch it directly. Check where the agent runs when using a remote workspace.

## First test with synthetic data

Use **Download raw file** on the [synthetic Tafel sample](validation/batch-fixtures/group-a/sample.txt) page. Save it to a local folder allowed by your access mode. The Windows ZIP does not contain sample files. This is generated validation data. Give your agent the downloaded file's **absolute local path** and say that its electrode area is **1.13 cm²**. Replace the placeholder in this request with the actual path.

> Analyze the synthetic Tafel file at `<ABSOLUTE_SAMPLE_PATH>` with an electrode area of 1.13 cm². Export an editable Origin project and a PNG preview, then report the fitted exchange current density and the output paths.

The sample with that area should give an exchange current density of approximately **0.729378 mA/cm²**. This example uses automatic fitting. If the file does not record an area and no area preset is set, the agent should ask for one before analysis or export. A verified preset can supply it. Review the fitted branches and range for real experiments.

You can also give the agent a folder path and ask it to analyze compatible samples and export an overlay where supported. The folder is searched recursively, so choose a folder containing only the intended measurements.

## Available tools

| Tool | Purpose |
|---|---|
| `inspect_data` | Identify candidate methods and missing inputs. It does not export files or return raw observations. |
| `analyze_data` | Calculate results with units. It does not return raw data rows or curve arrays. |
| `export_origin` | Reanalyze the selected measurements and create editable OPJU projects and PNG previews. |
| `process_batch` | Analyze a folder or ordered paths, group compatible samples, and export projects and supported comparisons. |

Use the desktop workbench for Excel and PDF export. The four tools do not run arbitrary scripts or accept an output path.

A tool call accepts **one** of `path` or `paths`. The latter is an ordered array of paths. Each must be an absolute path to a local file or folder. An optional `method` and `options` apply to all selected samples in the call. Use separate calls when experiment settings differ.

For an MCP client that exposes tool calls directly, this is an argument object for `analyze_data`. Replace `<ABSOLUTE_SAMPLE_PATH>` with the downloaded local sample path, escaping backslashes for JSON.

```json
{
  "path": "<ABSOLUTE_SAMPLE_PATH>",
  "method": "tafel",
  "options": {
    "area": 1.13
  }
}
```

The service returns both `structuredContent` and equivalent JSON text. Check `status`, each item's `route`, `required`, `candidates`, `metrics` and the `outputs` list as applicable. A `needs_input` result identifies missing fields or ambiguous methods. Confirm them from the experiment record. Do not invent values to make the request pass. `items[].source` identifies the source by root number and relative path. In a multi-sample project, `sample` maps entries to labels such as S01. `outputs[].itemNumbers` identifies the corresponding result entries, numbered from 1.

## Analysis methods and settings

Explicit per-call values take precedence over confirmed file records or inferred program steps, followed by saved defaults. Values in `options` affect the applicable method. Confirm electrode dimensions, mass, cycle counts and fit ranges for each experiment.

| Method | Input | Main settings |
|---|---|---|
| `tafel` | CHI TXT or CSV | `area` in cm² is required. An explicitly named area with cm² units in the header can supply it. The default fit is automatic. For manual fitting, `bounds` contains cathodic low and high, then anodic low and high, in volts. |
| `aurbach` | NDAX | Uses the Aurbach program steps and cutoff conditions. `area` in cm² is optional for normalized annotations. |
| `long_ce` | NDAX, CEX, CSV or XLSX | `activation` is the number of activation cycles. Summary tables require it, with 0 for none. `diameter` in mm is optional. |
| `cycle_profiles` | NDAX or CEX | `diameter` in mm is required. Optional `activation`, `cycles`, `from` and `to` select cycles or the overpotential range. |
| `symmetric_cycle` | NDAX or CEX | Shows the full formal test time in hours and voltage in mV by default. |
| `symmetric_rate` | NDAX or CEX | Shows voltage response and polarization across current stages. |
| `full_cycling` | NDAX or CEX | `mass` is active material mass in mg. If the file provides it, it can be omitted. Optional settings include `formation`, `loading` in mg/cm², and `cycles`. |
| `full_rate` | NDAX or CEX | Uses the same mass and optional formation, loading and cycle settings as full-cell cycling. |

**Selecting profiles**　For `cycle_profiles`, `full_cycling` and `full_rate`, set `"cycles": [1, 2, 5]` in `options` using cycle numbers after activation or formation. For each entry in `items`, check `params.cycles` for the plotted cycles, `params.omitted` for skipped cycles and `params.profileRanges` for inclusive ranges of available cycles. A sample with only two complete cycles still yields profiles for 1 and 2 and reports 5 as skipped.

When `method` is omitted, detection combines the file format, names, recorded steps and measurements. A file can be ambiguous. Check the returned method against the experiment and specify it when needed. Automatic recognition of symmetric cells checks complete alternating cycles and measured voltage plateaus. Some unnamed NDAX data also need a matching timed reversal program. The agent should ask when the evidence is insufficient.

## Folder selection and exports

- A single file request processes only that file. A folder request searches subfolders recursively in name order and skips duplicates, hidden items, links, lock files, saved projects and `EchemSpan导出` subfolders. Unrelated unsupported files are skipped. A request accepts at most 256 valid measurement files.
- EchemSpan accepts local drive files and subfolders. Whole-drive paths, network shares, relative paths, directory links, redirected paths and alternate data streams are rejected.
- Export checks all inputs before writing. Missing settings or invalid data prevent the batch from starting. Changes to a source between analysis and export stop its project.
- In requested-path mode, each source directory gets its own `EchemSpan导出` folder. Compatible samples from different source directories go into separate projects. To combine across directories, use restricted-folder mode with a shared output directory.
- Tafel exports one two-graph project per sample. Other supported samples are grouped by method and destination, up to 32 per project. Available overlays depend on the method. Graph pages and layers retain the dimensions of the new Origin graph or loaded template. Existing OPJU or PNG names are preserved and a new name is chosen.
- Successful results include the OPJU and PNG paths. A `partial` status means that some projects were saved before a later failure. Check the returned paths before retrying. An interrupted export can leave a preview without its project.

## Troubleshooting and privacy

If the agent cannot find the tools, verify that access is enabled, the executable and loader remain together, the copied configuration points to the current executable, and the agent has reloaded its MCP configuration. Check that the agent can start local stdio servers. For a denied path, check the selected access mode and use a permitted ordinary local file or folder.

For `needs_input`, inspect the named file and requested fields, then provide the verified method or experimental values. If Origin export fails, check the local Origin installation, PowerShell and write access to the destination. Save any work already open in Origin before exporting. If a client times out, inspect the output folder before retrying. Large batches can be split into smaller requests.

EchemSpan's server does not listen on a network port. The agent can receive file names, relative paths, experiment parameters, result summaries and output paths. A cloud model or its provider may receive that information. Directory restrictions apply to this MCP service and do not restrict separate filesystem or terminal permissions held by the agent. Origin projects and audit tables may contain measurement data and paths. Inspect them before sharing.
