# 当前会话模型指纹

独立的本地 Codex 插件。在要测的那条会话中用 @ 选择「当前会话模型指纹」，然后发送「检测当前会话的模型指纹」。

插件让该会话的助手依次产生三道数字题的回答，再用自带的 lm-detector 参考库评分。使用 ChatGPT 登录或 API 登录，都沿用你当前会话的模型与路由。输出包括库内候选和有效样本数。同一会话的回复共享上下文，结果以排名呈现。

## 安装

在仓库根目录运行以下命令。先用可用的 Python 3.13 准备独立运行环境，再把仓库作为本地 Codex 插件库添加。

```
python -X utf8 ./plugins/current_chat_fingerprint/launch.py --prepare
codex plugin marketplace add .
codex plugin add current-chat-fingerprint@model-fingerprint-local
```

本机的运行环境位于 D:\Dev\current-chat-fingerprint-runtime。Codex 管理插件安装缓存。插件通过自己的 stdio MCP 服务评分，运行时无需安装 Cockpit。
