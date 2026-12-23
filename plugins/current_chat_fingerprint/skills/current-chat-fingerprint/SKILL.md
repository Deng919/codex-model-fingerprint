---
name: current-chat-fingerprint
description: 检测当前 Codex 会话的模型指纹。用户要求识别正在回答本会话的模型、检查当前 API 路由的模型或明确调用这个插件时使用。
---

1. 在调用本技能的原会话内，调用独立插件的 `detect_current_chat_model` 工具。该服务名是 `current-chat-fingerprint`。开始前可用本机 shell 只读取环境变量 `CODEX_THREAD_ID`（PowerShell 用 `$env:CODEX_THREAD_ID`），作为 `thread_id` 传入首次调用。拿不到就省略。后续题目只提交三项采样参数。
2. 工具返回 `awaiting_sample` 时，由当前助手直接根据本题生成数字串，把它原样作为 `reply` 连同 `run_id` 和 `probe_id` 交回同一工具。每次调用只提交当前题。采样过程中留在本会话，不换模型、登录或提供方。数字由当前模型直接生成，不用代码、子代理、其他会话或外部 API 代答。
3. 继续直到 `completed`。先报告 `session` 里的登录方式、脱敏账号或 API 提供方、请求模型。账号缺失时写「账号未确认」，其余缺失项省略。再报告首选候选、有效样本数、参考库日期，其他候选按需放在详情中。若结果带有 reference_note，一并简短说明。样本不足时说明缺少有效样本，会话内匹配排名不认证后端身份。

调用检测不需要输入模型、API 地址、账号或密钥。若此会话未连接插件工具，直接说明连接状态，不用其他会话的结果替代。
