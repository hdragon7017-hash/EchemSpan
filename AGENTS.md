# 单一维护版本

本项目只维护一个版本，后续需求直接修改现有源码和工程。继承上级 AGENTS.md 的其余工作要求。

- 程序固定输出为 `dist/EchemSpan.exe`，构建中间文件位于 `build/`。
- 不创建 `dist/v*`、按版本命名的源码副本、历史可执行文件或多套桌面快捷方式。
- 桌面入口固定为 “EchemSpan”（名称不含版本号），指向上述唯一程序；更新后复用这个入口。
- README 和 validation 内的当前验证记录直接更新，避免保留不同版本的说明和成品。
- 保留现有单文件分析、批量分析和 Excel 导出功能。未经用户明确要求，不删除实验数据或用户导出结果。
- 程序正在运行且无法替换时，不强制结束用户会话；保留待替换的新程序并说明需要关闭程序后再更新。

## GitHub 发布

- 后续功能更新默认只在本地开发、验证和打包。只有用户明确要求把当次更新推送到 GitHub 时，才执行推送；之前某次的发布授权不延续。

## Local file creation and editing

- For any request to create or modify a file or other deliverable, create or edit the actual file directly in the local filesystem by default. If the user provides a path, use that path; otherwise save it in the current project/workspace in an appropriate location.
- Do not operate the user's computer or manipulate a graphical application to create or edit the deliverable unless the user explicitly asks you to operate the computer or use that application.
- Return the completed local file or a link to it, rather than only giving instructions for the user to create it themselves.
- This default applies to documents, presentations, spreadsheets, images, code, and other file deliverables, subject to filesystem permissions and any more specific user instruction.

## 分析功能验收

- 每次修改分析或绘图功能后，用实测或合成数据从用户实际使用的导入入口走一遍，核对曲线、数值和本次变更涉及的导出。要求导入即显示时，验收过程中不得额外点击计算按钮。

- 对称电池绘图审核先展示全时长图，再附局部放大图。局部放大只在明确指定坐标范围时生成。
