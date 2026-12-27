# 0.8.0 项目接续与升级

## 升级已有机器

1. 先暂停自动接单，核对进行中、结果未知、写回或撤回中的任务。需要恢复的写回先由原版本处理。关掉桌面、工作进程和所有仍在使用旧 MCP 的客户端。保留旧程序包。
2. 另存完整数据根目录和三端配置，包含数据库旁的 WAL 等文件、项目原件备份及个人队列。数据根目录由 `HC_HOME` 指定，Windows 默认在本地应用数据的 HarnessConnector 内。保持原有路径，备份保存在受控位置。自定义旧桥接应先核对启动路径和名称，避免并行运行两个版本。
3. 安装新版后首次打开共享工作台，或使用新版核心打开共享库。程序独占写事务，在原库旁生成 `before-08-<随机标识>`，其中包含 SQLite 一致性备份、现有 originals、results、display.json、peers.txt 和 SHA-256 清单。检查通过才提交共享库结构版本 8。遇到旧进程、未知结构、空间不足或校验失败时停止，保留现场。不要直接修改版本号。再次启动不会再次升级。
4. 核对原编号、项目、最近结果和配置，再逐一重启客户端。旧版完成的任务标为历史结果，不补造通过记录。旧队列里的自动请求会暂停为阻塞，请先核对外部结果。个人 HC- 队列和共享 T- 库仍独立。程序不会合并个人历史。

## 退回旧版

停止所有进程，完整另存当前目录，尤其是升级后新增的任务和写回记录。用 manifest.json 逐项核对备份，缺失或不一致时停止。以空目录恢复旧 workbench，恢复备份中的同名文件和目录，切勿混入新库的 WAL、SHM。使用升级前的完整副本恢复其他必要文件或配置，在原位置启动原版，复核历史任务和项目。先恢复未结束的文件操作，数据库回退本身不会撤销项目文件更改。升级后新增记录保留在另存副本，不会自动降级合并。

## 三端和桌面操作

- 用 `python examples/continuity_demo.py` 在一次性目录演示派发、接手、退回、再审和换端接续。样例在本地重算两批文献，期望 6 条、5 篇、重复 P03。无需模型、图形库或用户项目。
- Codex、Hermes、DSH 使用相同工具。先用 `project_resume` 了解目标、卡片修订、已确认记录和在途任务。用 `task_list` 的 mine、review、all 等视图查找任务，传回 cursor 翻页，数据变化时重读首页。用 `task_get` 加 round 查旧轮次。
- 在项目页建立目标并逐行写验收条件。派单时可带 goal_id、goal_revision。普通任务默认手动且需要验收。对同一实际操作使用同一 work_key，网络重发保留原 request_id 和内容。确实要独立复核时使用新请求并写 independent_reason。工程任务不能以此绕过防重。
- 交接时先用 `task_handoff_preview` 查看接收端内容与自动模式影响，明确选择本轮材料。提交 transfer 时传回 preview 和相同字段。默认不转发上轮材料。不要把密钥、私人路径或个人队列内容写进共享字段。
- finish 只归还结果。指定的非执行端或本机用户调用 `task_review`，传 id、version、项目 rev、round（delivery.n）、唯一 request_id、note 和 decision。approve 时 checks 每行对应一条验收依据。return 写明缺项，沿用编号建立手动补充轮。correct 撤回批准，重新核对。原始回执、机器检查、审核和写回分别保留。工程写回仍需当前副本的有效测试凭据和原件检查。
- 通过 `project_note_propose` 提出项目记录，本机确认后供其他端接续。对照本地文件时只记录引用与摘要校验值，文件不可用时先检查存储设备。更新目标或项目卡后核对受影响任务。达到目标需要用户确认。
- 无界面时可从标准输入向 `python workbench/local.py task_review` 提供同一 JSON 参数。另支持 goal_save、project_resume、project_notes_list、note_decide。记录决定传 project、k 和 decision。本机入口不注册成 MCP 服务，请勿交给不受信任的调用者。

## 桌面快捷操作

- 从列表筛选菜单打开「常用筛选」，输入名称即可保存项目、状态、负责人和搜索词。新建目标可套用资料核对、工程修复、实验复核模板。
- 在记忆页勾选多条记录，可一并采纳、驳回或撤销。有一条状态不合适时整批取消。审核窗选择过去的轮次，可查看与本轮的逐行差异。
- 项目概览的「导出摘要」只输出计数、状态和操作建议，去掉自由文本、个人标识和真实任务编号。先预览，再另存为新文件。
- 在运行设置查看个人待验收数量。在桌面派单的工作标识中填入已有 HC- 编号可在本机核对状态，不会新建共享单。此提示不能保证两个独立队列原子互斥。

## English

Stop old clients and workers, settle interrupted writes and save a complete offline copy of the data directory and client profiles. Keep the previous binaries. Opening a supported legacy shared database takes a consistent backup beside it under `before-08-*`, including a checksum manifest, before committing schema 8 in place. Do not run old clients alongside the new ones. Historical completions are not retroactively approved. Check blocked work manually before retrying. Personal and shared queues stay separate.

To roll back, stop all processes, save the upgraded state separately, verify each backup hash and restore the previous workbench in a clean directory without newer SQLite sidecars. Restore previous profiles and binaries as needed. Check original files separately. Changes made since upgrade cannot automatically be merged into an older store.

Run `python examples/continuity_demo.py` offline. Start each session with project_resume and task_list. Use explicit handoff previews, stable request identifiers and per-round task_review decisions. Returning a result creates a manual round under the same ID. Record evidence per criterion. Only confirmed notes become shared context. Local user decisions are also available through workbench/local.py with JSON on stdin.
