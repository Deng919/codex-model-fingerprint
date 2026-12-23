# Codex 模型指纹检测

「当前会话模型指纹」是一个独立的 Codex 插件。它在当前会话中采集三份数字样本，用本地 lm-detector 参考库给出模型候选。支持 ChatGPT 登录和 API 登录，沿用这条会话的模型和提供方。

## 安装与使用

需要支持本地插件的 Codex 和 Python 3.13。克隆本仓库后，在仓库根目录运行：

```text
python -X utf8 ./plugins/current_chat_fingerprint/launch.py --prepare
codex plugin marketplace add .
codex plugin add current-chat-fingerprint@model-fingerprint-local
```

在要测的 Codex 会话里输入 `@`，选择「当前会话模型指纹」，发送「检测当前会话的模型指纹」。

结果会显示最匹配的模型、其他候选、有效样本数和参考库日期。若可确认，还会显示登录方式、脱敏账号或 API 提供方以及请求模型。会话采样共享上下文，结果以库内匹配排名呈现。

## 参考库

每次检测前查询 [Dubias 发布的参考库](https://lm.ikale.io/data/bundle.json)。有更新时下载并校验，同一轮固定使用一版。联网或校验失败时，使用最近验证通过的缓存。首次离线时使用插件内置快照。评分在本机完成。

## 开发

- [插件包](plugins/current_chat_fingerprint)包含清单、调用技能、MCP 服务和评分数据。
- [插件库清单](.agents/plugins/marketplace.json)定义 Codex 的安装入口。
- 先准备插件的 Python 环境，再用该环境运行 `python -m unittest discover -s tests -v` 和 `python tests/smoke_test.py`。
- [项目记忆](MEMORY.md) · [评分器许可](plugins/current_chat_fingerprint/runtime/vendor/lmfpd/LICENSE) · [参考数据许可](plugins/current_chat_fingerprint/runtime/reference/LICENSE)

历史账号批测面板见 [Cockpit 兼容分支](https://github.com/Deng919/codex-model-fingerprint/tree/codex/cockpit-model-fingerprint)。
