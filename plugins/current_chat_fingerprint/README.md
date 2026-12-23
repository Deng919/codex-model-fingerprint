# 当前会话模型指纹

独立的本地 Codex 插件。在要测的那条会话中用 @ 选择「当前会话模型指纹」，然后发送「检测当前会话的模型指纹」。

插件让该会话的助手依次产生三道数字题的回答，再用本地 lm-detector 参考库评分。使用 ChatGPT 登录或 API 登录，都沿用你当前会话的模型与路由。输出包括库内候选和有效样本数。同一会话的回复共享上下文，结果以排名呈现。

## 会话信息

检测结果展示 Codex 记录的请求模型和提供方。仅当正在运行的 Codex 宿主能确认该活跃会话的 ChatGPT 登录时，结果才显示脱敏邮箱，例如 `al***ce@example.com`。API 网关背后的账号，以及客户端无法确认的账号，显示为「账号未确认」。请求模型来自会话记录，指纹候选来自采样评分。

## 参考库更新

每次启动检测时，插件请求上游清单。版本变化后才下载数据，校验 SHA-256 和文件兼容性，再写入本机缓存。三题固定使用启动时选出的同一版本。若本次无法验证更新，使用上一次校验通过的缓存，首次离线时使用随插件附带的快照。结果会注明所用库日期以及回退情况。

本机缓存位于 D:\Cache\current-chat-fingerprint\reference。更新请求只读取上游发布文件，样本评分在本机完成。

## 安装

在仓库根目录运行以下命令。先用可用的 Python 3.13 准备独立运行环境，再把仓库作为本地 Codex 插件库添加。

```
python -X utf8 ./plugins/current_chat_fingerprint/launch.py --prepare
codex plugin marketplace add .
codex plugin add current-chat-fingerprint@model-fingerprint-local
```

本机的运行环境位于 D:\Dev\current-chat-fingerprint-runtime。Codex 管理插件安装缓存。插件通过自己的 stdio MCP 服务评分，运行时无需安装 Cockpit。
