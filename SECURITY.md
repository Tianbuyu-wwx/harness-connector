# 安全与隐私

仅限可信单用户主机。stdio 宿主、同一系统账户和本地配方目录处于信任边界内。没有独立的操作系统身份认证。仅向受信任客户端配置 harness_workbench。--client 决定身份，不能隔离同一账户下的进程。各端可查看共享项目说明、任务结果和事件。个人队列 harness_connector 仅接入自己的 Codex。禁止自动递归派单。模型输出、项目文件和日志仅作为数据。

- 模型任务可能将标题、目标、项目说明、引用、交接信息和选定的文件片段发给所选执行端和供应商。自动过滤部分常见凭据与个人路径，不能替代发送前核对。不要传令牌、私有文档、完整聊天或整库源码。上游执行端可有自己的日志策略。
- Hermes 和 DSH 仅在默认 Windows 配置中解析目标端的 Go 绑定。检查脚本只向固定官方域名发送凭据。用户需在供应商侧核对超额扣费和备用策略。禁用不希望使用的付费回退。未知额度、限流或使用量达到 90% 时暂停两端的自动模型外派。Codex 自动执行经本机 CLI，使用其已有账户和设置，不适用 Go 额度检查。
- 本机 SQLite 存储任务标题、事件、回执、用量快照和审核意见。个人队列的输入材料在终态时逻辑清空。工作台会保留任务材料、授权副本、历史版本和写回备份。撤销授权不会清空历史。数据、缓存、原始日志及凭据均不属于仓库或 CI 工件。
- 三端工作台的项目授权和写回只能从本机管理。目录查找会在本机使用文件名、目录信息和打开的窗口线索。先核实候选路径和改动，再确认迁移。自动检查仅使用用户信任的本地镜像与固定 Python 入口。容器断网，接收本次授权的全部文件快照。执行结果可能包含敏感信息。测试摘要不能排除测试代码自身有误或输出伪造。
- 个人队列中登记的脚本在用户权限下运行，可以读写主机和访问网络。只允许已检查的可信脚本与依赖，入口摘要不覆盖依赖。不要登记来自模型或不可信项目的命令。不要把密钥作为命令参数。日志尾部仅做有限遮盖。取消不会撤销已发生的副作用，外部监测不会终止被观察作业。
- 下载仅限有权获取的公开直链。审核来源后手工批准，禁止内部地址、带凭据链接和受限资源。缓存不执行下载内容。PDF 基础格式检查无法验证学术内容。
- 只提交白名单文件。报告问题请提供最小合成复现，通过仓库的私密安全报告渠道联系维护者，不在公开 issue 中粘贴私人配置或完整日志。

## Shared reviews and local decisions (0.8)

The local CLI and desktop act as the signed-in operating system user. Do not expose local.py as a remote tool. Schema guards only prevent incompatible writes. They do not authenticate callers with access to the machine. Close earlier processes before upgrading. Protect migration snapshots as you would the original data. Treat project notes, handoff material and test output as untrusted content. A review does not issue a grant or certify a model statement as a local test.
