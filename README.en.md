# Harness Connector

[中文](README.md) · **English**　|　[Download](https://github.com/Tianbuyu-wwx/harness-connector/releases/latest) · [Quick start](#quick-start) · [Connect clients](#connect-clients) · [Migration](#migration)

[![Verify](https://github.com/Tianbuyu-wwx/harness-connector/actions/workflows/ci.yml/badge.svg)](https://github.com/Tianbuyu-wwx/harness-connector/actions/workflows/ci.yml)　**1.0.0** · Windows first · Single user · MIT core · Optional GPLv3 desktop

[Workbench guide](docs/workspace.md) · [1.0 compatibility and recovery](docs/compatibility.md#english) · [Technical validation](docs/validation.md#english)

**Start with one client and keep a shared task board.** Connect Codex, Hermes, DeepSeek Harness (DSH) or OpenCode for manual handoffs. Each can assign work, report progress, pass a task on and return evidence under the same ID. Other local stdio MCP clients can join too.

For example, DSH reports a failing import test. Codex checks the impact and hands the task to Hermes to prepare a regression checklist. Open the task to see who owns it, what they have checked and what comes next.

![An unverified result from DSH is waiting for review in the shared inbox.](docs/images/workbench-v100.png)

**New in 0.8** · Open 项目概览 for project goals, confirmed notes and the next action. A returned result stays in 待验收 until reviewed. Request changes under the same ID without paying for another run. [Review, resume and upgrade safely](docs/continuity.md#english). Close old clients and back up your state before upgrading.

*Captured on Windows in Chinese, using an isolated demo database and no model calls.*

**Automatic app icons.** The workbench reads the icons of installed Codex, Hermes and DSH desktop apps locally. A missing or unreadable icon falls back to a generic symbol for that peer. Manual handoffs stay available. Check **我的电脑 → 三端与运行** for detection status. Reopen the workbench after installing or updating an app.

## Quick start

**[Download the Windows x64 installer](https://github.com/Tianbuyu-wwx/harness-connector/releases/download/v1.0.0/Harness-Connector-1.0.0-windows-x64.exe)** · [SHA-256 checksums](https://github.com/Tianbuyu-wwx/harness-connector/releases/download/v1.0.0/SHA256SUMS)

1. On Windows 10 or 11, open the EXE and click **Install**. The per-user installer includes a private Python runtime and desktop libraries. It works offline. The installer is unsigned. Verify the source and checksum before running it.
2. The first launch shows registration results for Codex, Hermes and DSH. Reopen configured clients to load their MCP tools. You can open the workbench without any clients. For clients installed later, use **Start → Harness Connector → Reconnect clients**.
3. Select **新建任务** in the Chinese desktop UI, choose a recipient and send a task. For example, have DSH check for duplicate paper IDs and Hermes review the results. Execution is manual by default. Automatic jobs require client access and relevant permissions.

[Installation, backups and removal](docs/windows.md#english)

<details>
<summary>Source installation and offline example (skip if you used the EXE)</summary>

Use Python **3.11 or 3.12** on Windows. Download the `core` archive from [Releases](https://github.com/Tianbuyu-wwx/harness-connector/releases/latest). For the UI, get the matching `desktop` archive. Compare `Get-FileHash` with `SHA256SUMS`, extract both into one permanent folder and open PowerShell next to `Setup.ps1`.

**Try one handoff first.** Only the core is required. You can run this without credentials, installed clients or Docker.

```powershell
python -I -B -X utf8 examples/peer_demo.py
```

The script adds a Demo task to the local `inbox`, acts as both peers, reports 60% progress and closes the task with evidence. Look for `Hermes received: Total = 6 · Unique = 5 · Duplicate = P03`. Search the board for the printed `T-` ID to see its history.

Choose one setup command.

| Goal | PowerShell | Effect |
| --- | --- | --- |
| Desktop, with or without Codex | `.\Setup.ps1 -Standalone -Desktop` | Installs UI dependencies and creates a **三端工作台** shortcut. Leaves client settings alone. |
| Desktop with Codex registration | `.\Setup.ps1 -Desktop` | Also backs up and registers the Codex MCP entries and routing skill. |
| Manual MCP handoffs only | `.\Setup.ps1 -Standalone` | Checks Python. Use the settings below for each client. |
| Headless Windows worker | `.\Setup.ps1 -Standalone -Worker` | Installs worker dependencies. Configure model access or project permissions separately. |

Desktop and worker setup create a `.venv` and download dependencies. Check prerequisites with `.\Setup.ps1 -CheckOnly`. To choose an interpreter, add `-Python` followed by its full path.

</details>

## Connect clients

The installer registers detected clients. Reopen them and call `project_list` in each to verify its `client` identity before sending work.

<details>
<summary>Manual settings for source installs and other MCP hosts</summary>

From the install folder, print one configuration per client. For core-only mode, replace `.\.venv\Scripts\python.exe` with `python`.

```powershell
.\.venv\Scripts\python.exe -I -B -X utf8 tools/install.py --client hermes
.\.venv\Scripts\python.exe -I -B -X utf8 tools/install.py --client dsh
```

1. Add the printed `harness_workbench` entry to the matching client's local MCP settings. Use its `command` and `args` for stdio or merge the entry into `mcpServers`. Keep unrelated entries. The output contains local paths, so keep it private.
2. Reconnect. Call `project_list` from each host and verify `client` is `hermes` or `dsh` as appropriate. For Codex, use `--client codex` or the automatic registration above.
3. Ask the sender to create a manual deduplication task for DSH. In DSH, ask for “my open tasks”, accept the task and finish with evidence. The desktop **新建任务** button also creates tasks.
4. For another MCP host, add a mailbox name such as `editor` to `%LOCALAPPDATA%\HarnessConnector\workbench\peers.txt`, one per line. Additional names are supported through the connection manager or the legacy text file. Use 1–14 lowercase letters, digits, hyphens or underscores, starting with a letter. Restart all peers and run the same command with `--client editor`. All clients must share the same account and state directory. Mailbox names are routing labels, with no independent authentication.

</details>

<details>
<summary>See the dispatch form and automatic execution options</summary>

<p align="center"><img src="docs/images/dispatch-v050.png" width="520" alt="Choose a project, operation, peer and acceptance criteria. Automatic execution is unchecked."></p>

Text tasks default to manual handoff. The checkbox opts into a background model request. The Hermes and DSH adapters use OpenCode Go `deepseek-v4.1-flash` and check the target quota before queueing and again before inference. Codex uses its installed CLI with a restricted invocation and its own login. Other clients handle tasks over MCP manually. No arbitrary client launcher is registered.

</details>

## Workflows

| Scenario | What to do | What you can verify |
| --- | --- | --- |
| Hermes → DSH | Compare two paper lists | The receipt shows six entries, five unique IDs, P03 and a reproduction command. |
| DSH → Codex → Hermes | Report a failed test, assess its impact and hand off follow-up work | Each transfer keeps the note, owner and next step in the timeline. |
| Multiple project copies | Compare paths and changes, merge independent edits and choose a side for each conflict | Run tests on the current snapshot, inspect the diff, confirm grouped write-back or undo it. |
| Codex-led personal workflow | Delegate research and debugging, or invoke approved download, run and watch recipes | Shared tasks use `T-` IDs. Open **设置 → 打开 Codex 个人队列** for the separate `HC-` review queue. |

**Reading a result**　Hermes sends two paper lists to DSH for comparison. Opening the completed task reveals the duplicate ID and the command to [reproduce the count](examples/check_batch.py).

![DSH returns the result to Hermes. Six entries represent five unique papers. P03 appears twice.](docs/images/receipt-v050.png)

## Architecture

```mermaid
flowchart TB
  C[Codex] <--> W["Task hub · stdio MCP"]
  H[Hermes] <--> W
  D[DSH] <--> W
  M[Other MCP clients] <--> W
  W <--> Q[("SQLite · tasks and briefs")]
  UI["Desktop · review & grants"] <--> Q
  Q <-->|Auto tasks| A[On-demand worker]
  A <-->|Selected input| L[Target model]
  A <-->|Approved check| T[Offline Docker container]

  UI -->|Write back| P[Project files]
  style W fill:#5044c8,color:#fff,stroke:#382ba3
  style Q fill:#eeecff,color:#2f246c,stroke:#8477db
  style A fill:#dcf5ed,color:#11523f,stroke:#41a488
```

Each MCP host starts its own stdio process. Manual tasks stay in a local database. The connector runs no HTTP listener. Closing the board leaves active work running until the worker becomes idle.

**Project tools are optional.** Open **项目权限** to grant specific files, operations, peers and an expiry. For tests, select a cached Python image and fixed command. Edits land in a working copy. The operator reviews write-back locally. Python diagnostics can flag some parameter and return-field mismatches. Tests still need to cover behavior.

**Privacy.** Only connect trusted clients on one account. The shared database can contain task inputs, file paths, code and logs. Model requests send selected material to the provider. Keep state, credentials and caches out of public reports. The personal queue's approved scripts run with the permissions of the current user.

## Migration

Keep old work and credentials in place. Finish any pending jobs, install in a separate folder, and test both directions before disabling the old bridge. The workbench does not import old chat sessions or project permissions. Existing 0.4.x personal records remain in their own queue. Reinstall the previous version to restore its managed Codex entry after outstanding work finishes. [Migration details in Chinese](docs/migration.md)

[Operations (中文)](docs/operations.md) · [Security (中文)](SECURITY.md) · [Changelog](CHANGELOG.md) · [Core license](LICENSE) · [Desktop license](desktop/LICENSE) · [Lucide license](desktop/ui4/LUCIDE-LICENSE)
