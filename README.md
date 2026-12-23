# Codex 模型指纹检测

独立 Codex 插件，用 lm-detector 检测当前会话的模型指纹。仓库同时提供可选的 Windows 面板，用于批量检测 Cockpit Tools 中已登录的 Codex 账号。

## 独立的 Codex 插件

可从本仓库的插件库安装「当前会话模型指纹」。独立插件的入口和安装命令见 [插件说明](plugins/current_chat_fingerprint/README.md)。

## 通过已有 MCP 在当前对话中测

在已启用 `cockpit-model-fingerprint` 的 Codex 对话里说「检测当前对话用的模型」。客户端调用 `detect_current_chat_model`，由同一个对话依次产生三题样本，自动提交并显示最匹配的候选。以 ChatGPT 登录或配置 API 登录时，采样都由发起检测的当前对话承担。检测启动后保持该对话的模型和提供方选择。

每题会用一个临时题号关联到同一次检测。共享上下文的样本用于库内排序，结果包含候选和有效样本数。通过独立账号请求采集对应数量有效回复时，可在下面的一键面板中查看校准置信度。

若已运行的客户端还显示旧工具列表，重连 MCP 服务再发起检测。

## 一键检测

1. 双击本目录的 [Open-Fingerprint-Panel.cmd](Open-Fingerprint-Panel.cmd)。也可在已启用 `cockpit-model-fingerprint` 的客户端调用 `open_fingerprint_panel`。
2. 选择或输入模型，默认 `gpt-6.3-astra`。勾选账号，点「开始检测」。
3. 每题返回后更新该账号的候选和样本数。表格显示当前是「仅排名」「未校准」「未评分」还是已有百分比。三个有效样本才有校准置信度，点选账号可查看原因。后续题目中断时保留已经收集的候选与样本。

面板通过 Cockpit 自带的测试窗口发送原始数字挑战。检测期间让 Cockpit 保持运行，避免在它的测试窗口手动切换模型或账号。已有测试运行时，面板会停在发送前。API Key 条目按现有 Cockpit 账号测智入口的范围标为不可测。每个选中的账号最多发送三题，确定不支持模型或授权失败时停止该账号的后续题目。点击「停止后续题目」会让已提交的一轮自然结束，再整理结果。

## 部署

- 项目位于 `D:\Dev\cockpit-model-fingerprint`。适配已验证的 Windows Cockpit Tools 1.6.3。
- 面板通过随应用安装的 `cockpit-cli-bundled.exe` 读取账号列表，通过 Windows 无障碍接口填写和启动测试。按实际保存的模型名和账号集合校验批次，再以只读方式读取本次批次的回答。
- MCP 服务使用同一 venv，命令为 `D:\Dev\cockpit-model-fingerprint\.venv\Scripts\python.exe`，参数为 `-X`、`utf8`、`D:\Dev\cockpit-model-fingerprint\server.py`，传输为 stdio。
- 如需重建环境，使用 `D:\CodexTools\python\Scripts\python.exe -m venv .venv`，再运行 `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`。
- 运行 `.\.venv\Scripts\python.exe smoke_test.py` 验证 MCP，运行 `.\.venv\Scripts\python.exe -m unittest -v test_detection` 验证批测与账号、模型校验。

## 参考库

独立 Codex 插件每次检测前检查上游并缓存校验通过的数据。同一轮固定使用开始时选定的版本。Cockpit 面板和兼容 MCP 使用内置的 [lm-detector 2026-12-18 参考库](https://lm.ikale.io/data/bundle.json)。该快照包含 84 项，其中包括 `gpt-6.3-astra` 和 `gpt-5.6-luna`。加载前校验探测二进制文件的 SHA-256。评分器来自 [cpr-jzjc v2.2.1 指定的 lm-detector 提交](https://github.com/Ikaleio/dubias/tree/70159b7536a2ceb55c478c8c9472da81d3627e59/sdk/python)。[SDK 许可](plugins/current_chat_fingerprint/runtime/vendor/lmfpd/LICENSE) · [参考数据许可](plugins/current_chat_fingerprint/runtime/reference/LICENSE) · [项目记忆](MEMORY.md)
