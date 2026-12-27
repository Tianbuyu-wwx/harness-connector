# Harness Connector

[桌面操作指南](docs/workspace.md) · [1.0 兼容范围与恢复手册](docs/compatibility.md) · [技术验收](docs/validation.md)

**中文** · [English](README.en.md)　|　[下载](https://github.com/Tianbuyu-wwx/harness-connector/releases/latest) · [开始](#开始) · [接入客户端](#接入客户端) · [从旧版迁移](docs/migration.md)

[![Verify](https://github.com/Tianbuyu-wwx/harness-connector/actions/workflows/ci.yml/badge.svg)](https://github.com/Tianbuyu-wwx/harness-connector/actions/workflows/ci.yml)　**1.0.0** · Windows 优先 · 本机单用户 · 核心 MIT · 可选桌面 GPLv3

**从一个客户端开始，在同一张任务板上接续工作。** 支持 Codex、Hermes、DeepSeek Harness（DSH）和 OpenCode 的手动协作。 任意两端都能发起、接手和转交任务，沿用同一份项目说明、进度和核验记录。支持 stdio MCP 的其他客户端也能加入。

例如，DSH 发现文献导入测试失败，Codex 核对影响后转交 Hermes 整理回归清单。打开这条任务，就能看到谁在处理、已经查了什么、下一步还要做什么。

![工作台显示 DSH 返回的文献去重结果，处于待验收状态，右侧可检查条件及执行端报告](docs/images/workbench-v100.png)

**0.8 新功能**　打开「项目概览」查看目标、限制、已采纳记忆和下一步。结果返回后进入「待验收」，可以逐条核对或退回补充，保留原任务编号。升级前关闭旧客户端并备份数据。[接续、验收与回退说明](docs/continuity.md)

*Windows 实拍，使用隔离的演示任务库，全程未调用模型。*

**应用图标自动识别。** 打开工作台时，程序从本机安装的 Codex、Hermes 和 DSH 读取图标。未安装或图标不可读时，该端保留通用图标，仍可手动交接。可在“我的电脑 → 三端与运行”查看[识别状态](docs/operations.md#应用图标)。

## 开始

**[下载 Windows x64 一键安装包](https://github.com/Tianbuyu-wwx/harness-connector/releases/download/v1.0.0/Harness-Connector-1.0.0-windows-x64.exe)**　·　[校验清单](https://github.com/Tianbuyu-wwx/harness-connector/releases/download/v1.0.0/SHA256SUMS)

1. 在 Windows 10 或 11 双击 EXE，点 **安装并打开**。内置 Python 和桌面依赖，支持离线安装，仅安装到当前用户。安装包尚未签名，请核对下载来源和 SHA-256。
2. 工作台顶部会显示 Codex、Hermes 和 DSH 的配置结果。重新打开已配置的客户端即可加载 MCP。未检测到客户端也能打开工作台。以后安装客户端，运行开始菜单里的 **Harness Connector → 重新连接**。
3. 点 **新建任务**，选接收端，写下要求并派发。例如让 DSH 核对两批文献编号，再由 Hermes 复核结果。默认手动接单。自动执行需使用已登录的客户端和相应权限。

[安装范围、备份与卸载](docs/windows.md) · [接入其他客户端](docs/operations.md#其他-mcp-客户端)

<details>
<summary>源码安装和离线示例（已安装 EXE 可跳过）</summary>

准备 Windows 和 Python **3.11 或 3.12**。从[发行页](https://github.com/Tianbuyu-wwx/harness-connector/releases/latest)下载 `core` 压缩包。需要图形界面就把同版本的 `desktop` 包解压到同一目录。用 `Get-FileHash` 对照 `SHA256SUMS`，在包含 `Setup.ps1` 的目录打开 PowerShell。

**桌面首次体验。** 打开首页，点「离线体验」，核对 6 条记录中重复的 P03，确认去重后剩下 5 条。验收结果保存在共享工作台。原有“三端工作台”快捷方式仍可使用。

**命令行试一单。** 只需核心包，无需安装三个客户端、配置密钥或启动 Docker。

```powershell
python -I -B -X utf8 examples/peer_demo.py
```

脚本在本机 `inbox` 创建一条 Demo 任务，用两个端的身份依次派发、接单、报告 60% 进度和结项。终端应显示 `Hermes received: Total = 6 · Unique = 5 · Duplicate = P03`。保留输出的 `T-` 编号，打开工作台后可以搜索它，查看每一步的记录。

**选择安装方式。** 下表命令选一条运行。安装目录需要长期保留。

| 想怎么用 | PowerShell | 会发生什么 |
| --- | --- | --- |
| 先用三端工作台，或只连 Hermes 和 DSH | `.\Setup.ps1 -Standalone -Desktop` | 安装桌面依赖，创建“三端工作台”快捷方式，保留现有客户端配置 |
| 工作台也接入 Codex | `.\Setup.ps1 -Desktop` | 另备份并注册 Codex 的 MCP 配置和路由技能 |
| 只用 MCP 手动交接 | `.\Setup.ps1 -Standalone` | 检查 Python，接着按下节生成各端配置 |
| 无界面自动接单 | `.\Setup.ps1 -Standalone -Worker` | 安装 Windows 工作进程依赖，模型与项目另行配置 |

安装桌面或工作进程会创建 `.venv` 并下载依赖。已有环境可以先运行 `.\Setup.ps1 -CheckOnly`。[指定 Python、更新和卸载](docs/operations.md#安装更新和移除)

</details>

## 接入客户端

使用 EXE 时，已识别的端自动配置。请在各端调用 `project_list` 核对 `client`，再尝试互派任务。

<details>
<summary>源码安装或其他 MCP 客户端的手动配置</summary>

使用桌面或工作进程环境时，在安装目录运行以下命令。仅核心安装请把 `.\.venv\Scripts\python.exe` 换成 `python`。

```powershell
.\.venv\Scripts\python.exe -I -B -X utf8 tools/install.py --client hermes
.\.venv\Scripts\python.exe -I -B -X utf8 tools/install.py --client dsh
```

1. 每条命令只打印该端的 MCP 配置。分别将 `harness_workbench` 下的 `command` 和 `args` 填入对应客户端的本地 stdio 服务，保留其他配置。客户端支持 `mcpServers` 时可直接合并该条目。输出含本机路径，请勿公开。
2. 重新连接，在每端调用 `project_list`，检查返回的 `client` 分别为 `hermes`、`dsh`。Codex 可用同样的 `--client codex`，已用安装器注册时跳过。
3. 在发起端说“用 harness_workbench 把两批清单的去重检查派给 DSH，手动接手，附上验收标准”。在接收端说“查看分给我的任务，接手这条，核对后附证据结项”。也可以直接从桌面点 **新建任务**。
4. 其他 MCP 客户端可以[登记独立名称](docs/operations.md#其他-mcp-客户端)。所有端使用同一个本机账户和状态目录。名称标识任务归属，只接入可信客户端。

</details>

<details>
<summary>看实际派单窗口，了解哪些操作会调用模型</summary>

<p align="center"><img src="docs/images/dispatch-v050.png" width="520" alt="选择项目、操作、接收端和验收标准，自动执行默认关闭"></p>

文字任务默认手动接手。勾选自动执行后，接收端可通过本机适配器处理材料，无需常开桌面程序。Hermes 和 DSH 的自动模型任务使用 OpenCode Go `deepseek-v4.1-flash`，入队前和执行前均检查接收端额度。Codex 使用本机 CLI 的登录和受限调用参数。外部 MCP 客户端手动接手，连接器不会为其启动自定义程序。

</details>

## 使用案例

| 从哪开始 | 怎样交接 | 从哪里验收 |
| --- | --- | --- |
| Hermes → DSH | 整理两份文献编号，交给 DSH 核对重复项 | 在同一任务查看 6 条记录、5 篇、P03 和复现命令 |
| DSH → Codex → Hermes | DSH 标出测试失败位置，Codex 判断影响，再转给 Hermes 整理跟进清单 | 进度记录保留每次转交的说明和下一步 |
| 本机项目有多个副本 | 在“版本对比”核对路径和差异，合并独立修改，逐项选择冲突版本 | 项目工作台对当前副本复验，检查差异后确认整组写回，可撤回 |
| 习惯由 Codex 统筹 | Codex 安排资料整理、代码排错或调用已批准的下载、运行、监测配方 | 三端任务用 `T-` 编号。原有 `HC-` 个人任务可从“设置 → 打开 Codex 个人队列”审核 |

**结果如何返回**　Hermes 把两批论文编号交给 DSH 核对。点开已完成的任务，就能看到重复编号和[复现命令](examples/check_batch.py)。

![Hermes 派发，DSH 接单后返回结果。6 条记录去重后保留 5 篇，重复编号为 P03](docs/images/receipt-v050.png)

## 工作原理

```mermaid
flowchart TB
  C[Codex] <--> W["任务中心 · stdio MCP"]
  H[Hermes] <--> W
  D[DSH] <--> W
  M[其他 MCP 客户端] <--> W
  W <--> Q[("SQLite · 任务与项目卡")]
  UI["桌面 · 授权与审核"] <--> Q
  Q <-->|自动任务| A[按需工作进程]
  A <-->|指定材料| L[接收端模型]
  A <-->|批准的检查| T[断网 Docker 容器]

  UI -->|确认写回| P[原项目文件]
  style W fill:#5044c8,color:#fff,stroke:#382ba3
  style Q fill:#eeecff,color:#2f246c,stroke:#8477db
  style A fill:#dcf5ed,color:#11523f,stroke:#41a488
```

- **日常协作**只用本机数据库。每个 MCP 客户端启动自己的 stdio 进程。无常驻 HTTP 服务，手动交接不唤醒模型。
- **工程功能按需开启**。在“项目权限”指定目录、接收端、文件、操作和有效期。运行测试还要选本地 Python 镜像与固定命令。修改落在工作副本，原项目写回需本机审核。Python 跨文件检查能发现部分参数和返回字段问题，仍需测试覆盖实际行为。
- **隐私与边界**。共享库可能包含材料、路径、源码副本和日志。模型任务会把指定内容发给对应供应商。请先看[权限与安全说明](SECURITY.md)。发布包不包含个人配置、模型密钥、数据库、缓存或真实项目。

[操作手册与 MCP 参数](docs/operations.md) · [迁移与回退](docs/migration.md) · [版本记录](CHANGELOG.md) · [核心许可](LICENSE) · [桌面许可](desktop/LICENSE) · [Lucide 图标许可](desktop/ui4/LUCIDE-LICENSE)
