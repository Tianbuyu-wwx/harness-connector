# 工作台使用与兼容性 / Workbench guide

## 0.9.0

连接管理支持多个手动客户端、OpenCode 配置预览与撤销、独立探针和工具发现记录。

打开连接管理，选择新增并填写短身份，保存后预览配置。选择可信 EXE 才能查询版本。OpenCode 选择实际 JSON 或 JSONC，确认后备份到本机 registration/backups 并接入。其他客户端可复制标准输入输出命令。重启工作台与客户端，在项目中运行 `opencode mcp list`，首次查询可能仍在加载。全局与项目设置可能叠加，冲突时先核对实际工具来源。服务探针只运行工作台自带程序，客户端上次发现也不能证明当前聊天可用。DSH desktop 和 ACP 共用任务身份，配置分别检查。卸载前在这里撤销自行添加的 OpenCode 配置，移除身份保留历史。仅限同一可信操作系统账户。

Register multiple manual identities under Connection management. OpenCode CLI 2.1.0 was checked for native MCP discovery. Model calls and chat sessions are outside this check. Restart hosts and the board after registration.

## 0.10.0

执行器与身份分开配置。新增本地 Chat Completions 文本执行器，支持多个实例、账户引用、超时、取消及重复请求保护。

在连接管理中增加一个标准 MCP 身份，选中后打开「模型与执行器」。输入本机服务地址和模型，只能引用以 HC_MODEL_ 开头的环境变量。必须自行确认该服务免费且不转发。重启工作台后选择此端，勾选自动执行并逐单核对发送材料。仅本人可发起纯文字请求，不能读取工程或调用工具。回执必须为包含 status、answer、evidence、next_step 的 JSON。配置变化、拒绝、超时或中断均停止，按原任务查看结果。OpenCode CLI 的权限与会话隔离尚未通过自动执行验收，保留手动接入。

Use an explicitly confirmed, free loopback Chat Completions service with a separate identity. Model and account references are pinned to a delivery. OpenCode stays manual. Hosted providers are not enabled by this adapter.

## 0.11.0

新增工作台首页、离线首单、三种模板和独立的本机历史归档。修复长草稿退出确认在离屏模式下崩溃的问题。

首页可继续上次项目，或在收件箱直接创建工作。离线体验在共享库中生成一条明确标记的示例任务，核对 6 条中重复的 P03 后自行验收。使用左上菜单查看版本对比、权限和设置。历史浏览按来源分页，选择个人或旧版条目后预览归档字段。副本带原编号，重复归档同一版本不会新增记录。原库保持只读，归档不进入共享检索。

The start screen includes an offline review exercise, three editable templates, and a local history browser. Selected history fields can be archived without entering the shared index or enabling execution.

## 0.12.0

新建任务可查看分配依据和替代选项，设置项目及执行器每日上限和零费用限制。

新建任务中打开「建议与预算」。手动候选依据最近的工具发现，工程候选需匹配授权、文件和命令。按本机执行、繁忙程度和当前选择排序，只有主动选用才会改变接收端。每次只保存当前项目及当前执行器的限制，改派后请复核。上限填 0 禁止自动模型执行。严格模式不允许费用未知的自动调用。免费本机服务依赖用户核实，不提供服务商账单保证。取消、中断也占用已启动次数。未做真人效率对比，推荐默认不会替你派单。

Recommendations are optional. Set independent daily caps for a project and executor. The worker checks capacity in its claim transaction. Unknown charges stop strict mode. A local start count is not a provider invoice.

## 0.13.0

新增可暂停的资料核对与工程修改流程。步骤绑定原任务、项目版本和回执，支持两步并行、条件跳过和人工审批。

左上菜单选择「多步工作流」。两批材料可分别手动派发，验收后再合并、交给另一身份核对。若无需补充，填理由跳过条件步骤。暂停只阻止新步骤。结果未知先查原编号，已取消的步骤最多重新安排两次。工程流程须先用项目授权副本完成修改和测试，再关联同一项目版本的任务编号。最后一步检查已写回的实际状态，流程自身没有执行、授权或写回权限。

Open Workflows from the top-left menu. Manual steps are persisted with their original IDs. Pausing blocks new dispatches. Engineering work and publication require the existing explicit grants and separate review.

## 0.14.0

新增成果与来源清单，支持本机采纳、同名冲突、版本复核、撤销和跨端回查摘要。

左上菜单打开「成果与来源」。选文件或目录后先查看路径、摘要和覆盖范围，再采纳。目录仅记录首层名称、大小和修改时间，普通 Git 仓库另核对可读的 HEAD。文本按 UTF-8，DOCX 读取元数据页数，XLSX 核对工作表结构，CSV 检查列宽，PDF 与 EXE 只核对标记或文件头。代码执行和安装器启动证据另走授权测试与发行验收。已验收任务可关联快照，其他端通过 task_get 查看指纹。文件是否仍相同需在本机点击重新核对，离线与已撤销均不算有效。

Select a local file or shallow directory. Recheck evidence and compare revisions explicitly. MCP receives approved snapshot identifiers and hashes only. Format checks do not establish correctness or execute files.

## 0.15.0

更新与恢复页支持稳定版检查、离线验包、本机一致性备份、试迁移、恢复到新目录、历史迁移和脱敏诊断。

左上菜单打开「更新与恢复」。退出其他端、结束自动任务，保存本机快照。快照包含敏感配置，仅限本人保管。程序检查空间与数据库、试迁移并核对文件摘要。通过 GitHub 查看稳定版，或用独立取得的摘要核对离线 EXE。关闭程序后手动安装，重启各端并逐端测试。需要回退时使用原版本配套快照，先保留升级后的新库。恢复副本暂停接单并撤销工程授权，不覆盖原库和客户端配置。换机只在本机历史中选择记录、核对导出字段，另一台机器导入本机归档。请人工检查自由文本是否含隐私。

Validate the installer against an independently obtained SHA-256 digest. Local snapshots may contain credentials. Restore into a new paused directory. Transfer selected records only. There is no code signing or unattended installation.

## 1.0.0-rc.1

首个候选版冻结任务状态、回执轮次、接口兼容范围与安装恢复流程。修复停用端仍可查询等待结果的问题。

新增单独启用 OpenCode 的端到端测试，关闭其余三个身份，由本机用户派发、OpenCode 协议入口接单和返回、本机用户验收。重新登记后原请求仍指向原编号。详见 [兼容范围与恢复手册](compatibility.md)。此版为预发布，未做真人试用。

First release candidate. Freeze task and review semantics, the compatibility matrix and recovery steps. Recheck disabled peers on waits and repeated submissions. Technical preview only.

## 1.0.0-rc.2

第二个候选版修复单端默认选择、停用端转交、重名身份与撤销接入后保留新增服务。补充四端连续接力和完整回归。

停用原三端且仅启用 OpenCode 时，派单界面自动定位到唯一可选身份。停用后重新启用不会恢复模型自动执行。若 OpenCode 的托管命令已经修改，保留现有文件，需手动核对。四端测试涵盖同一任务连续转交、退回补交、未选材料隔离及审核后文件变化。此版仍为预发布。

The second candidate excludes disabled targets and rejects ambiguous labels. Disabling an identity also turns its custom executor off. Removing a managed OpenCode entry preserves services added later. The manual four-way scenario includes stale receipts and revised output.

## 1.0.0

首个稳定版面向 Windows x64 本机单用户。支持单端起步、四端手动接力、逐轮验收、工作流、成果回查、预算及恢复。

从首页运行离线去重或连接客户端。保留原三端身份、任务编号与配置，工作台标题更新为协作工作台，旧入口继续有效。升级前结束在途执行并备份，先核对 SHA-256，再手动安装。第一次启动后重开各客户端并核对工具。真实聊天、付费推理、真人试用与 24 小时运行不计入已验收范围。

First stable release for a single trusted Windows x64 account. Use the offline starter or connect one or more manual clients. Verify each delivery, preserve prior work and restore to a separate directory. OpenCode automation and unattended updates remain disabled.

## 1.1.0

启动直达输入框，支持本机编号去重、恢复草稿和单步手动派单。

在首页输入要求后按 Ctrl+Enter，Enter 换行。普通文字任务只加入手动队列，完整表单、模板与历史在「更多」。草稿存于本机工作台目录，项目切换移除附件。粘贴两列编号、两批用空行隔开的文本，或添加最多两份 UTF-8 TXT、TSV 或 CSV。选择「本机去重」，查看重复位置并复制或另存。每份最多 1 MiB、两万行。CSV 和 TSV 只有一个已识别的编号标题时跳过标题，否则多列时先选列。大小写与前导零保留，首尾空白忽略。

Start in the composer. Paste two tab-separated lists or drop local UTF-8 text files, review duplicate rows and save a separate copy. Manual handoffs stay queued until accepted.

## 1.2.0

首页支持本地规则选路、列表对比、打开最近成果、接续任务与运行已批准的本机检查。

选择自动或省钱优先。第一行写「对比」或「去重」，下面粘贴两列编号。输入「继续上次」「打开最近成果」「运行检查」试用本机动作。成果展示校验结果，普通文本预览前 16 KiB，不执行文件。运行检查只接受本项目唯一获准的固定命令，多个命令请用完整表单。普通文字按近期发现和未结工作建议手动接收端，写「交给 Hermes」可指定。切换至手动派单可固定接收端。首页不调用模型，完整表单的自动模型任务可能产生费用。

Choose a local shortcut or a manual recipient. Compare two lists, inspect accepted artifacts and run a previously approved offline check. No inference is used for routing.

## 1.3.0

原聊天查进度和结果，手动交接一次确认。

在当前聊天说「继续刚才的任务」或「把这份结果交给 Hermes 补来源」。宿主需要提供本轮对话已有的任务编号、原请求号或项目。多项按标题选，工作台不读取聊天记录。task_context 返回 transfer 时确认预览后调用 task_update，返回 revise 时确认后调用 task_review。待审普通结果可原编号转给另一端，历史材料不自动追加。桌面点「转交」预览，支持的本机程序可打开，其他端复制接手指令后自行粘贴发送。等待人工接手不计为已执行。

Use task_context with a task ID, an original request ID or a project to resume in any participating client. Confirm a preview before transferring an open task or returning a reported result to a different peer. Manual queues never send chat messages.

## 1.4.0

普通结果一键收下，写一句退回，采纳可撤销。

首页手动派发的普通结果提供「收下」「让它补充」和「逐项核对」。收下后可撤销，状态为 adopted，核验状态仍是 reported。补充沿用原编号，等待原端手动接手。目标与工程任务仍需核对，明确匹配的本机检查才带入依据，其余留空。差异预览仅供查看，写回要重新比对原件。右下角提醒只在自动任务返回或受阻时出现。

Accept a simple personal result locally or send it back with one sentence. Adoption is reversible and never counts as verification. Explicit checks and publishing edits remain separate.

## 1.5.0

预览后连接四端，单端复测，更新前先用新版演练。

交互安装后在「连接」中勾选已发现的端，一次确认即备份和接入。已有配置直接复用。复测可只选一个端。探针、工具发现和最近一次会话回应分开显示，旧聊天按提示重连或重开。手动派单可用 Ctrl+Shift+Enter 同时复制接手短句。首页可直接转交和要求补充，手动接手仍需粘贴发送。

从此版开始，标准 Windows 安装可在「更多 → 更新与恢复」检查更高稳定版。确认后下载并比对 GitHub 摘要，未验证代码签名。占用、在途任务、空间不足或历史不一致会阻止安装。通过新版副本演练后保留配置安装，重开时复核任务与本机服务。自定义目录、旧版和离线环境请使用手动安装。恢复先备份现状，再生成单独的暂停副本。静默部署保留内置三端注册，参数 /KEEPCLIENTS=1 可跳过。

Preview the detected local clients and connect selected profiles after a backup. Probe a single service and confirm an actual session using connection_status. The Windows updater rehearses the new runtime on a copy and checks records and profiles after installation.
