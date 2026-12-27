# Changes

## 1.5.0

- 预览后连接四端，单端复测，更新前先用新版演练。
- Preview the detected local clients and connect selected profiles after a backup. Probe a single service and confirm an actual session using connection_status. The Windows updater rehearses the new runtime on a copy and checks records and profiles after installation.

## 1.4.0

- 普通结果一键收下，写一句退回，采纳可撤销。
- Accept a simple personal result locally or send it back with one sentence. Adoption is reversible and never counts as verification. Explicit checks and publishing edits remain separate.

## 1.3.0

- 原聊天查进度和结果，手动交接一次确认。
- Use task_context with a task ID, an original request ID or a project to resume in any participating client. Confirm a preview before transferring an open task or returning a reported result to a different peer. Manual queues never send chat messages.

## 1.2.0

- 首页支持本地规则选路、列表对比、打开最近成果、接续任务与运行已批准的本机检查。
- Choose a local shortcut or a manual recipient. Compare two lists, inspect accepted artifacts and run a previously approved offline check. No inference is used for routing.

## 1.1.0

- 启动直达输入框，支持本机编号去重、恢复草稿和单步手动派单。
- Start in the composer. Paste two tab-separated lists or drop local UTF-8 text files, review duplicate rows and save a separate copy. Manual handoffs stay queued until accepted.

## 1.0.0

- 首个稳定版面向 Windows x64 本机单用户。支持单端起步、四端手动接力、逐轮验收、工作流、成果回查、预算及恢复。
- First stable release for a single trusted Windows x64 account. Use the offline starter or connect one or more manual clients. Verify each delivery, preserve prior work and restore to a separate directory. OpenCode automation and unattended updates remain disabled.

## 1.0.0-rc.2

- 第二个候选版修复单端默认选择、停用端转交、重名身份与撤销接入后保留新增服务。补充四端连续接力和完整回归。
- The second candidate excludes disabled targets and rejects ambiguous labels. Disabling an identity also turns its custom executor off. Removing a managed OpenCode entry preserves services added later. The manual four-way scenario includes stale receipts and revised output.

## 1.0.0-rc.1

- 首个候选版冻结任务状态、回执轮次、接口兼容范围与安装恢复流程。修复停用端仍可查询等待结果的问题。
- First release candidate. Freeze task and review semantics, the compatibility matrix and recovery steps. Recheck disabled peers on waits and repeated submissions. Technical preview only.

## 0.15.0

- 更新与恢复页支持稳定版检查、离线验包、本机一致性备份、试迁移、恢复到新目录、历史迁移和脱敏诊断。
- Validate the installer against an independently obtained SHA-256 digest. Local snapshots may contain credentials. Restore into a new paused directory. Transfer selected records only. There is no code signing or unattended installation.

## 0.14.0

- 新增成果与来源清单，支持本机采纳、同名冲突、版本复核、撤销和跨端回查摘要。
- Select a local file or shallow directory. Recheck evidence and compare revisions explicitly. MCP receives approved snapshot identifiers and hashes only. Format checks do not establish correctness or execute files.

## 0.13.0

- 新增可暂停的资料核对与工程修改流程。步骤绑定原任务、项目版本和回执，支持两步并行、条件跳过和人工审批。
- Open Workflows from the top-left menu. Manual steps are persisted with their original IDs. Pausing blocks new dispatches. Engineering work and publication require the existing explicit grants and separate review.

## 0.12.0

- 新建任务可查看分配依据和替代选项，设置项目及执行器每日上限和零费用限制。
- Recommendations are optional. Set independent daily caps for a project and executor. The worker checks capacity in its claim transaction. Unknown charges stop strict mode. A local start count is not a provider invoice.

## 0.11.0

- 新增工作台首页、离线首单、三种模板和独立的本机历史归档。修复长草稿退出确认在离屏模式下崩溃的问题。
- The start screen includes an offline review exercise, three editable templates, and a local history browser. Selected history fields can be archived without entering the shared index or enabling execution.

## 0.10.0

- 执行器与身份分开配置。新增本地 Chat Completions 文本执行器，支持多个实例、账户引用、超时、取消及重复请求保护。
- Use an explicitly confirmed, free loopback Chat Completions service with a separate identity. Model and account references are pinned to a delivery. OpenCode stays manual. Hosted providers are not enabled by this adapter.

## 0.9.0

- 连接管理支持多个手动客户端、OpenCode 配置预览与撤销、独立探针和工具发现记录。
- Register multiple manual identities under Connection management. OpenCode CLI 2.1.0 was checked for native MCP discovery. Model calls and chat sessions are outside this check. Restart hosts and the board after registration.

## 0.8.0

- Added revisioned project goals, local note acceptance, source checks and a shared resume view. Unconfirmed notes cannot silently become lasting project decisions.
- Separated returns, evidence, review and write-back. Revisions keep the same task ID. Review records are bound to an execution round. Added handoff previews, work-key deduplication, a priority inbox, global counts and bounded paging.
- Added guarded migration from the unversioned workbench store with a backup and no automatic replay. Personal queues stay separate. See [upgrade and rollback](docs/continuity.md#english).
- Added an offline three-peer example and verification of installed review and previous-installer upgrades.

## 0.6.0

- Added an offline, per-user Windows x64 installer with private CPython and desktop libraries. Kept the separate MIT and GPLv3 source downloads.
- Detect Codex, Hermes and DSH, register local stdio profiles, and report conflicts without replacing user-managed services. Added Start menu repair, reversible registration and clean Windows installation tests.

## 0.5.1

- Discover the installed Windows desktop applications and read their icons from local package resources, executables or icon files. Cache results in memory for the session. Use an independent fallback per peer.
- Use the same discovery in the workbench, dispatch form, handoff timeline, permissions, personal board and optional progress notification. Show detection status separately from CLI availability and running processes.
- Test missing apps, damaged resources, handle cleanup, local shortcuts and the extracted desktop. The release includes no standalone third-party app icon files.

## 0.5.0

- Restore the three-peer Windows workbench. Any pair of Codex, Hermes and DSH can exchange tasks, revisions, progress and evidence. Add local stdio mailboxes for other MCP hosts.
- Make manual handoff the default for text. Add standalone setup, an offline demo and an optional worker. Keep the personal Codex queue and its previous records available separately.
- Enable scoped file grants, working copies, relocation, multi-copy comparison, conflict selection, Python diagnostics, offline tests, reviewed write-back and undo through the optional desktop.
- Publish Chinese and English guides with reviewed screenshots, architecture diagrams and examples. Check the two archives and test the shared workflow without model credentials.

## 0.4.2

- The Windows release check in 0.4.1 compared path strings and failed in hosted CI. The tag remains in history without a release. Check that the registered entry points to the same file, accepting path aliases and rejecting unrelated copies.
- Launch the registered MCP command from outside the extracted directory before and after reinstall. Verify the version and selected endpoint through the actual protocol.

## 0.4.1

- Fixed Windows PowerShell 5.1 stopping setup when the Python launcher could not find a requested version. Probe supported interpreters on PATH and in standard installation folders, skipping WindowsApps aliases.
- Validate explicit interpreter selection without falling back. Added Windows regression tests for failed launcher discovery and read-only checks.
- Exercise the documented PowerShell setup and repeat installation from the extracted release with temporary Codex and connector profiles in CI.

## 0.4.0

- Added persistent Hermes-only, DSH-only, local-only and automatic modes to Windows setup and the optional desktop. Disabled endpoints are skipped by discovery, quota lookup and dispatch. The MCP API can read but cannot modify this setting.
- Waiting for an existing process no longer occupies the serial execution lane. Prevent duplicate watchers of the same process even under different recipe names.
- Reap finished workers in long-running MCP servers without blocking client disconnect.
- Added upgrade, MCP, process-lifetime and desktop mode tests. Validate all four modes against extracted packages.

## 0.3.1

- Show approved action names, types and expiry in Codex and the desktop without including paths, parameters or credentials.
- Start an approved local action from the dashboard and block duplicate submissions of an in-flight recipe.
- Added a full Qt action-selection test and coverage for revocation and duplicate dispatch.

## 0.3.0

- Fixed Hermes startup on installations that re-execute Python. Read task data after bootstrap and reject empty input before invoking a model.
- Added structured response guidance, blocked tool markup, and verified a real research handoff with an independently checked count.
- Added a Windows setup helper, tested extracted release payloads in CI, documented migration and rollback, and improved task pagination and download access.
- Verified standalone command execution and an external waiting task beyond five minutes without a model call.

## 0.2.1

- Fixed YAML quoting for the Windows GUI dependency installation. The 0.2.0 workflow failed to parse before jobs started.
- Release preflight now parses the workflow with PyYAML. Branch pushes and pull requests run CI without a second tag-only run.

## 0.2.0

- Added a separate GPLv3 Windows dashboard with compact layouts, status filters, read-only quota lookup and receipt review handoff.
- Added local MCP and skill registration, safe reinstallation, a desktop shortcut and reproducible split source packages.
- Verified GUI navigation against a disposable real task database. Added a dependency-only cache for the Windows GUI CI job.
- Existing installations and private task data remain separate.

## 0.1.0

- Added a Windows-first Codex task queue with separate return and review, six MCP tools and an offline CLI demo.
- Added one-turn Hermes and DSH adapters with per-endpoint OpenCode Go quota checks. Text-only responses retain an explicit missing-evidence marker.
- Added named local download, Python and process-monitor recipes. Model calls are unnecessary while waiting.
- Added offline unit and integration coverage plus a staged-file privacy check for Windows and Linux CI.
- Preview limitations include default Windows profile layouts, no automatic project write-back, and provider-dependent response formatting.
