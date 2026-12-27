# Harness Connector

[![Verify](https://github.com/Tianbuyu-wwx/harness-connector/actions/workflows/ci.yml/badge.svg)](https://github.com/Tianbuyu-wwx/harness-connector/actions/workflows/ci.yml)

**0.4.2 · Windows 本地预览**　Codex 决定如何拆分任务并审核结果。Hermes 整理资料，DeepSeek Harness（DSH）检查代码。本地程序负责下载、执行已批准脚本、静默等待和保存回执。一个可用执行端即可开始。

Local-first task dispatch for Codex. One optional worker is enough. Single-user, Windows-first. The offline demo and tests do not require provider credentials.

## 安装和桌面

从 [Releases](https://github.com/Tianbuyu-wwx/harness-connector/releases) 下载 core 源码包并核对 SHA256SUMS，解压到长期保留的目录。可选的 desktop 源码包解压到同一位置。Windows 支持 Python 3.11 或 3.12。解压后打开 PowerShell，使用 `.\Setup.ps1` 安装核心。使用 `.\Setup.ps1 -Desktop` 会额外创建独立环境并安装桌面依赖。可先运行 `.\Setup.ps1 -CheckOnly` 检查环境，不会写入配置。系统的 Python 启动器失效时会继续查找 3.12 或 3.11。指定解释器时用 `.\Setup.ps1 -Python "<python.exe 的完整路径>"`。详见[安装排错](docs/operations.md#安装更新和移除)。

已有合适环境也可以直接使用下列命令。桌面安装只需选第二组。

```powershell
# 仅核心
python -I -B tools/install.py

# 核心和桌面
python -m pip install -r desktop/requirements.txt
python -I -B tools/install.py --desktop
```

安装器先备份用户配置并注册 MCP 服务和路由技能。重新连接 Codex 后在对话里直接给任务。桌面快捷方式“Codex 任务台”按需查看进度、回执和额度，在“新任务”里可以直接运行已批准的本地配方，或复制给 Codex 的指令。安装器不会自动更新、注册开机启动或更改旧项目库。可选桌面源码依 [GPLv3](desktop/LICENSE) 发布，PyQt5 及其依赖由用户独立安装。

## 选择一个执行端

| 目标 | Windows PowerShell 安装命令 |
| --- | --- |
| 只用 Hermes 处理资料 | `.\Setup.ps1 -Endpoint hermes` |
| 只用 DSH 排查代码 | `.\Setup.ps1 -Endpoint dsh` |
| 只执行已批准的本地任务 | `.\Setup.ps1 -Endpoint local` |
| 两端按安装情况自动发现 | `.\Setup.ps1 -Endpoint auto` |

需要看板时再加 `-Desktop`。已经安装后，从“接单与额度”切换，或运行 `python hc.py endpoint hermes`。禁用端不探测、不查额度、不接收模型任务。缺少执行端时由主会话接回，已批准的本地运行、下载和监测仍然可用。已有进程的监测不占用模型和脚本的执行位置。

从原 dsh-hermes-link 切换请读 [迁移与回退](docs/migration.md)。新版不会导入旧会话或读取已有任务库。

## 开始

建议 Python 3.12。从仓库根目录用 PowerShell 运行。核心只使用标准库，无需启动桌面或 Docker。

```powershell
python -I -B -X utf8 hc.py connector_status
$task = '{"kind":"demo","title":"offline","request_id":"demo-001"}' | python -I -B -X utf8 hc.py dispatch - | ConvertFrom-Json
@{ id = $task.id } | ConvertTo-Json -Compress | python -I -B -X utf8 hc.py task_wait -
```

把 `hc.py serve` 作为本机 stdio MCP 服务只接给 Codex。使用绝对路径和可信解释器。参见 [工作流与配置](docs/operations.md) 及 [路由技能](skills/codex-harness-routing/SKILL.md)。不要把控制面暴露给执行端。

| 任务 | 处理方式 |
| --- | --- |
| research / code | 给 Hermes 或 DSH 单次发送限定材料。默认 OpenCode Go deepseek-v4.1-flash。先查实际接单端额度，再进入队列，启动前复核。 |
| download | 使用已批准的公开 HTTPS 直链清单，逐个下载、记录摘要，复用已核验缓存。 |
| run / watch | 运行可信 Python 入口，或只等待一个 Windows 进程退出。等待时不调用模型。 |
| demo | 离线示例，用于检查安装、事件与总审流程。 |

结果返回为 `returned`，需要 Codex 核对证据并登记审查结论。不会自动写回源码。核心需要用户本机已有的执行端和凭据，不随包分发。当前适配器基于默认 Windows 安装布局，其他版本需要验证。模型请求可能计费，额度预检不能保证供应商不会另外计费。详见 [隐私与信任边界](SECURITY.md)。

发行包检查会在 Windows 上使用临时配置实际安装、启动注册的 MCP 服务并复测重装。使用文件身份核对入口，兼容同一目录的不同路径写法。

开发验证运行 `python -B -m unittest discover -s tests -v`。暂存后运行 `python -B tools/audit.py` 检查公开内容。发布环境安装 PyYAML 后用 `python -B tools/audit.py --release` 同时解析工作流。每个版本见 [变更记录](CHANGELOG.md)。核心依 [MIT](LICENSE) 发布。
