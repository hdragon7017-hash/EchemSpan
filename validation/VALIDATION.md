# 验证指南

在项目根目录使用合成或获授权的测试数据进行验证。不要将实验数据或本地路径提交到公开仓库。以下命令是复现入口，不代表已在当前环境运行或通过。

- Python 测试：`python -m unittest discover -s tests`。
- 前端测试：`node --test prototype/tests/*.test.cjs`。
- 原生工作区与 Python 对照：`python validation/check_native_workspaces.py ROUTE FILE [FILE ...]`。`ROUTE` 可为 `tafel`、`half`、`ace`、`profiles`、`full_cycling`、`full_rate` 或 `symmetric`。测试前需构建原生引擎并准备对应格式的合成输入；倍率与循环类型由参数显式选择。
- Windows x64 构建与测试：从 `prototype` 目录运行 `cargo test --release --locked` 和 `cargo build --release --locked`。构建计算库可从项目根目录运行 `./prototype/build-compute.ps1`。
- Origin 导出检查需要已安装的 Origin 和相应环境；参见 `validation/check_origin_workflow.py` 的参数。应在临时目录使用合成数据，检查保存、只读重开及曲线坐标。

检查结果取决于输入、依赖与系统环境。记录复现结果时应注明版本、输入来源、命令及未覆盖的路径，避免披露私人数据。
