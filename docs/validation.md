# 1.0 技术验收 / Technical validation

测试数据均为合成样例。在新的临时目录中执行，不向个人队列或在用的工作台派发测试单。下载与升级步骤见[兼容范围与恢复手册](compatibility.md)。

## 可重放的检查

| 场景 | 对应测试 | 观察对象 |
| --- | --- | --- |
| 手动派发、逐轮验收、退回和并发决定 | test_workbench、test_continuity、test_contract | 原编号、回执轮次、任务版本、审核状态 |
| 四个身份连续交接 | test_handoff | OpenCode → Codex → Hermes → DSH，旧材料未自动转发，迟到回执被拒 |
| 增删接入与撤销 | test_connections、test_windows_clients | 重名、路径冲突、JSONC、后续编辑、重复接入与停用 |
| 本机执行与预算 | test_executors、test_budget | 模拟服务器收到的请求数、重定向和拒绝、并发启动上限 |
| 工作流、成果和恢复 | test_flows、test_artifacts、test_recovery | 事务回滚、原任务续查、摘要变化、磁盘不足、损坏和锁定 |
| 首页与选择器 | test_single_desktop、test_workbench_desktop | 只启用 OpenCode、六身份、窗口重开和键盘操作 |
| 源码包与安装器 | tools/check_bundle.py、installer/verify.ps1 | 从实际产物加载，配置保留，十二方向往返，重装与卸载 |

基础回归命令为 `python -B -m unittest discover -s tests -v`。部分测试仅在 Windows 和对应可选依赖齐备时执行。Windows 发布任务在干净的托管系统下载标签对应的 EXE，校验摘要后使用安装器内置运行时复验。提交构建与正式安装器下载复验是两次不同的运行，见 [GitHub Actions](https://github.com/Tianbuyu-wwx/harness-connector/actions/workflows/ci.yml)。

## 候选版实测

同一 Windows x64 环境、合成一万条历史、Qt 离屏渲染。预热一轮后测 30 次，按排序第 29 个耗时报告 p95，单位为毫秒。

| 候选版 | 同步刷新 | 刷新到绘制 | 进程内列表首屏 | 常用搜索 |
| --- | ---: | ---: | ---: | ---: |
| rc.1 | 15.56 | 24.12 | 44.27 | 34.44 |
| rc.2 | 14.52 | 23.03 | 39.89 | 34.13 |
| 验收上限 | 50 | 200 | 500 | 300 |

以上刷新时间从发起刷新计时，不含更新被轮询发现前的等待。前台通常每 1.1 秒轮询一次，最小化后每 3.5 秒一次。RC.2 的原生窗口一次冷启动约 1.26 秒，检测间隔 250 毫秒。不同设备的实测结果会变化。

断网容器用固定的本机镜像核对两个源文件。只改一个时测试未通过，联合修改通过。未审核、原件变化、审核后副本变化均阻止写回。故障注入模拟写完第一份文件后中断，恢复后能重新写回、撤回并逐字节复核。

## 结论边界

本机 OpenCode CLI 2.1.0 使用隔离配置执行工具发现。四端往返验证的是各入口对应的协议进程，未调用四家真实聊天模型。单端模板、手动转交和建议分配在 27 次确定性对照中得到相同结果。转交多出两个协议操作，无法从这些用例推断人类节省的时间或供应商费用。推荐保持可选。

未测真人首次使用成功率、真实付费请求、连续 24 小时稳定性和物理断电。安装包以独立核对 SHA-256 为主，未提供代码签名或后台自动安装。

## English

The two candidates were benchmarked on 10,000 synthetic records, with 30 measured iterations after warmup. Times exclude polling and cold startup. Protocol tests and native OpenCode discovery do not establish the behavior of a live paid chat. No human usability, 24-hour soak, billing, power-loss or code-signing claims are made.
