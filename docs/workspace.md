# 工作台使用与兼容性 / Workbench guide

## 0.9.0

连接管理支持多个手动客户端、OpenCode 配置预览与撤销、独立探针和工具发现记录。

打开连接管理，选择新增并填写短身份，保存后预览配置。选择可信 EXE 才能查询版本。OpenCode 选择实际 JSON 或 JSONC，确认后备份到本机 registration/backups 并接入。其他客户端可复制标准输入输出命令。重启工作台与客户端，在项目中运行 `opencode mcp list`，首次查询可能仍在加载。全局与项目设置可能叠加，冲突时先核对实际工具来源。服务探针只运行工作台自带程序，客户端上次发现也不能证明当前聊天可用。DSH desktop 和 ACP 共用任务身份，配置分别检查。卸载前在这里撤销自行添加的 OpenCode 配置，移除身份保留历史。仅限同一可信操作系统账户。

Register multiple manual identities under Connection management. OpenCode CLI 2.1.0 was checked for native MCP discovery. Model calls and chat sessions are outside this check. Restart hosts and the board after registration.

## 0.10.0

执行器与身份分开配置。新增本地 Chat Completions 文本执行器，支持多个实例、账户引用、超时、取消及重复请求保护。

在连接管理中增加一个标准 MCP 身份，选中后打开「模型与执行器」。输入本机服务地址和模型，只能引用以 HC_MODEL_ 开头的环境变量。必须自行确认该服务免费且不转发。重启工作台后选择此端，勾选自动执行并逐单核对发送材料。仅本人可发起纯文字请求，不能读取工程或调用工具。回执必须为包含 status、answer、evidence、next_step 的 JSON。配置变化、拒绝、超时或中断均停止，按原任务查看结果。OpenCode CLI 的权限与会话隔离尚未通过自动执行验收，保留手动接入。

Use an explicitly confirmed, free loopback Chat Completions service with a separate identity. Model and account references are pinned to a delivery. OpenCode stays manual. Hosted providers are not enabled by this adapter.
