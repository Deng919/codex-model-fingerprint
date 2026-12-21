# Cockpit 模型指纹检测

这是可由 Cockpit Tools 管理的本地 stdio MCP 服务。它复用 cpr-jzjc v2.2.1 内置的 lm-detector 参考库快照和同一上游提交的 Python SDK。参考库包含 75 个候选，其中包括 `gpt-5.6-luna`。

## 使用

1. 打开 Cockpit Tools → MCP 管理，在本机库中找到 `cockpit-model-fingerprint`，为希望调用它的客户端启用。
2. 调用 `generate_fingerprint_challenges`。对每道生成的原始提示词，用同一个待测模型分别发起独立请求。可以使用 Cockpit 的「账号测智」自定义题目逐个发送，也可以使用自己的模型客户端。
3. 调用 `score_model_fingerprint`，传入每道对应的 `expected_count` 和最终回答原文 `text`。结果会列出前五个候选、样本诊断和参考库版本。三个有效样本才有参考库内置信度。

评分在本机进程内完成。服务提供生成题目和评分两个工具，调用参数是原始文本与数字个数。账号选择、样本发送由用户或已有客户端负责。

## 本机部署

- 源码与数据在 `D:\Dev\cockpit-model-fingerprint`。
- 运行命令为 `D:\Dev\cockpit-model-fingerprint\.venv\Scripts\python.exe`，参数为 `-X`、`utf8`、`D:\Dev\cockpit-model-fingerprint\server.py`，传输为 stdio。
- 如需重建环境，用 `D:\CodexTools\python\Scripts\python.exe -m venv .venv`，再运行 `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`。
- 用 `.\.venv\Scripts\python.exe smoke_test.py` 走真实的 stdio MCP 握手及工具调用。

## 来源

- [cpr-jzjc v2.2.1 内置数据](https://github.com/Victor-Tau/cpr-jzjc/tree/v2.2.1/vendor/lmfpd)。原始 `bundle.json` 以 SDK 本地加载要求的 `unified_bank.json` 文件名存放。指纹库 SHA-256 在加载前校验。
- [lm-detector Python SDK](https://github.com/Ikaleio/dubias/tree/70159b7536a2ceb55c478c8c9472da81d3627e59/sdk/python)。SDK 许可见 [vendor/lmfpd/LICENSE](vendor/lmfpd/LICENSE)，参考数据许可见 [reference/LICENSE](reference/LICENSE)。项目交接与验证记录见 [MEMORY.md](MEMORY.md)。
