# 1.0 兼容范围与恢复手册

面向 Windows x64 单用户。桌面由安装包提供。核心 Python 3.11、3.12 的 Windows 与 Ubuntu 测试不代表其他操作系统具备桌面或自动执行能力。

## 兼容范围

| 入口 | 本版验证范围 | 仍需用户确认 |
| --- | --- | --- |
| Codex | 安装器生成的 TOML，核心与共享工作台分别握手 | 账号与已有聊天能否加载新配置 |
| Hermes | YAML 注册与撤销，安装入口和手动收发 | 环境隔离、客户端实际加载和用量 |
| DeepSeek Harness | desktop 与 ACP 两份配置分别握手，均为 dsh | 两个进程各自的当前会话 |
| OpenCode CLI 2.1.0 | 隔离目录内原生发现工具，手动配置与撤销，协议交接 | 原会话、项目覆盖、真实模型调工具与自动执行 |
| 本机 HTTP | 独立身份，回环地址，Chat Completions 文本回执 | 服务可信、免费且不会转发的前提由操作者核实 |
| 工程检查 | 明确授权的副本、固定本机镜像、逐项审核和独立写回 | 自有镜像、命令与文件的适用性 |

所有身份共享同一操作系统账户的信任边界。材料选择约束交接载荷，无法阻止同账户程序自行访问本机文件。停用只影响遵守协议的工作台。新程序发现工具后仍应在原聊天执行一次只读查询。OpenCode 客户端与 OpenCode Go 服务商的设置互相独立。

## 冻结的行为

- 保留原身份与 peers.txt。MCP 使用标准输入输出。以 tools/list 返回的 schema 为准。新增响应字段可忽略。任务更新必须携带最新任务 version 和项目 rev。新派单使用 request_id，同号不同内容拒绝。共享库结构版本 8，扩展表按需创建。不要手改版本或使用多个不同版本同时写入。
- queued 等待接单，handoff 等待接手，running 已开始，blocked 需核对，done 已返回，cancelled 已取消。验收另看 review_state。审核绑定交付轮次。补交沿用任务编号。自动执行失败或失联时先查原单，禁止自行重放。审批、工程写回和模型回执是不同证据。
- 预算按启动次数统计。零费用限制只允许已明确登记的免费执行器和本机计算。未验证服务商账单。工作流不会自行扩大授权。成果快照是采纳时的记录，重新核对只在本机发生。

## 升级与回退

1. 保存任务编号，退出旧客户端，等待自动任务和工程写回结束。旧版缺少更新页时关闭全部相关进程，保留完整数据目录、客户端配置和对应原安装包。检查本机剩余空间。不同库分别盘点。个人和旧版库不会被共享库合并。
2. 在「更新与恢复」先生成本机快照。含配置的备份可能含凭据，只留在受控磁盘。换机只使用历史页面的选择性导出，逐条审查预览字段。脱敏诊断仅含版本、计数、暂停状态和空间。
3. 从项目 Releases 下载 Windows 安装器和校验清单。建议独立核对 GitHub 提供的文件摘要。无代码签名与无人值守升级。程序只检查摘要和备份，关闭所有相关程序后自行运行确认过的安装器。安装到原位置并重新启动各端，在连接管理逐端核对标识、版本与工具。先做离线任务，再恢复接单。
4. 恢复时先保存升级后新增内容。在「更新与恢复」选择本机快照。程序另建暂停的恢复目录，保留原状态目录和全部原配置。用副本核对任务与回执。若需切回，关闭所有相关进程，将当前状态目录完整另存，用通过检查的副本作为 HC_HOME 并确保各入口使用同一目录。旧程序需配套升级前数据库，不能直接使用新库。工程权限和执行器重新审核后再启用。
5. 仅在明确核对差异后恢复客户端配置。已修改的托管区需要手动处理，避免覆盖后续编辑。自行添加的 OpenCode 服务应在卸载前撤销接入。状态不明时保留所有目录与清单，避免反复安装或重试。

## 验收边界

技术验收使用合成任务和隔离账户目录。安装器验证四个身份十二个手动收发方向，使用各自的协议入口。OpenCode 另验原生工具发现。真人试用、真实付费推理、跨账户自动调度、物理断电、连续 24 小时运行均不计入已验证范围。

## English

The supported desktop target is Windows x64 under one trusted OS account. Start with the offline exercise, check the returned evidence and review the original delivery. Use the connection manager to add manual clients. Test each session after restarting. An independent probe cannot attest to the state of an existing chat.

Stop old writers. Save a local snapshot and the old installer. Verify the release digest and install manually. Restore to a new paused directory, validate IDs and receipts, then align all clients to the same data directory. Restore older programs only with their pre-upgrade state. Never send a local snapshot containing credentials. Use reviewed, selected history exports when changing machines. No unattended updates or code-signing claim.
