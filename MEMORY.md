# 项目记忆

## 当前入口

默认分支 `codex/standalone-plugin` 提供独立 Codex 插件。仓库入口是 `.agents/plugins/marketplace.json`，插件包在 `plugins/current_chat_fingerprint/`。安装标识为 `current-chat-fingerprint@model-fingerprint-local`，包版本为 `0.3.0`。原 Cockpit 面板、兼容 MCP 和它们的历史验证记录在 [Cockpit 兼容分支](https://github.com/Deng919/codex-model-fingerprint/tree/codex/cockpit-model-fingerprint)。

- `launch.py` 准备 Python 环境并启动 stdio MCP。`mcp_server.py` 暴露 `detect_current_chat_model`。三道题由当前 Codex 会话回答，排名和有效样本数基于参考库。
- 每次检测前检查上游，经 SHA-256 与格式校验后缓存。一次检测固定使用一版。更新失败时回退到有效缓存或内置库。
- 根据精确线程 ID 读取会话请求模型和提供方。ChatGPT 登录摘要仅在宿主确认活跃会话后展示脱敏邮箱。API 提供方背后的账号无法确认时标为未知。
- 本机独立版源码位于 `D:\Dev\codex-model-fingerprint`，运行环境位于 `D:\Dev\current-chat-fingerprint-runtime`，参考库缓存位于 `D:\Cache\current-chat-fingerprint\reference`。已安装插件使用 Codex 管理的缓存。

## 本轮验证

2026-12-23，独立版从 GitHub 原分支切出，默认页面以 Codex 插件的安装、使用和维护为入口。根目录的 Cockpit 文件仅从独立版移出，保留在兼容分支及原本机目录。已通过参考库更新与回退、会话元数据共 6 项回归，以及从插件清单启动独立 stdio MCP 的三轮采样测试。原本机目录的 4 项 Cockpit 面板回归也已通过。
