# Harness Connector

[![Verify](https://github.com/Tianbuyu-wwx/harness-connector/actions/workflows/ci.yml/badge.svg)](https://github.com/Tianbuyu-wwx/harness-connector/actions/workflows/ci.yml)

**0.1.0 · Windows 本地预览**　Codex 决定如何拆分任务并审核结果。Hermes 整理资料，DeepSeek Harness（DSH）检查代码。本地程序负责下载、执行已批准脚本、静默等待和保存回执。一个可用执行端即可开始。

Local-first task dispatch for Codex. One optional worker is enough. Single-user, Windows-first. The offline demo and tests do not require provider credentials.

## 开始

Python 3.11+。从仓库根目录用 PowerShell 运行。核心只使用标准库，无需启动桌面或 Docker。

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

开发验证运行 `python -B -m unittest discover -s tests -v`。暂存后运行 `python -B tools/audit.py` 检查公开内容。每个版本见 [变更记录](CHANGELOG.md)。核心依 [MIT](LICENSE) 发布。
