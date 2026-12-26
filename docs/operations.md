# 使用与运维

## 接入 Codex

在用户配置中添加独立服务，替换下例占位符。保持已有配置不变。首启自动建库。调用 `connector_status` 查看本页任务与安装探测，`meter` 可选 hermes 或 dsh。安装状态只代表入口存在。

```toml
[mcp_servers.harness_connector]
command = "<absolute-python>"
args = ["-I", "-B", "-X", "utf8", "<absolute-hc.py>", "serve"]
```

Hermes 使用默认本机安装的 venv 和受限 AIAgent，关闭工具与记忆。DSH 通过 CLI 的 ACP 配置启动独立会话。默认使用各端本地已配置的 OpenCode Go 凭据。服务端没有提供确切的模型或用量回报时保持未知。具体订阅窗口及可能的超额行为参考 [Go 文档](https://opencode.ai/docs/console/go/)。

## 配方

在终端登记，有效期为秒。名称使用小写英文开头的标识符。现有名字不会覆盖，变更前先撤销。每次登记前核对范围。登记后打开桌面的“新任务”选择配方，或让 Codex 从 connector_status 返回的 actions 中选择。只展示名称、类型和到期时间。执行时再次核对批准内容及入口摘要，同一配方还在队列中或运行中时会阻止重复提交。

```powershell
python hc.py allow mytest run 3600 ./trusted_test.py
python hc.py allow monitor watch 7200 12345
python hc.py allow readings download 3600 ./approved.json
python hc.py revoke mytest
```

运行配方绑定登记时的解释器、脚本和参数，工作目录为脚本目录。监测登记绑定 PID 与创建时间。示例 PID 要替换为已核对的作业。有效期限制启动和运行等待时间。撤销阻止新任务，已经开始的作业须单独取消。下载清单为下列格式，支持 pdf、json 和带表头的 UTF-8 csv，可选 sha256。每批最多 30 个，每项 32 MiB，拒绝跳转。示例使用保留域名，实际使用替换为审核过的公开来源。

```json
[{"type":"pdf","url":"https://example.org/paper.pdf"}]
```

调用 `dispatch` 时传 `kind`、`title` 和唯一 `request_id`。本地任务指定 `recipe`，模型任务只给 `material`。同一个请求复用原号。`task_wait` 最多等待 55 秒，断线后按编号使用 `task_get`。`review` 接受 approve 或 return 以及审查意见 note。取消通过 `cancel`。用 CLI 时可以用 stdin 输入 JSON，再运行 `python hc.py dispatch -`。

Windows 默认数据目录为 `%USERPROFILE%/AppData/Local/HarnessConnector`，`HC_HOME` 可以指定独立状态根目录。下载在 artifacts 目录。备份前停止作业、关闭服务，再复制完整状态目录。中断后重新连接，超过租约且无可确认结果的任务留待核查。缓存通过重新计算摘要验证，移除缓存前确认没有运行中下载。

CI 使用全新环境和合成数据。核心没有需要缓存的第三方包。每次发布前核对实际暂存区、版本、README、变更说明与测试。

## 安装、更新和移除

核心包和可选界面包在同一目录解压。安装器只写入 Codex 的具名配置段、路由技能和可选 Windows 快捷方式。备份在 Codex 主目录的 backups 子目录。升级请先结束在途任务，解压新版本到独立目录，重新执行安装器并重新连接。回退时对上一版本执行相同安装命令。请保留当前数据备份，不要向旧程序提供它不支持的数据库版本。

卸载时先关闭界面与任务进程。在 Codex 配置中仅移除 managed harness_connector 的 BEGIN 至 END 块，同时移除名为 codex-harness-routing 的技能和创建的快捷方式，最后移走本版本程序目录。不要覆盖之后新增的其他配置。用户状态目录保留，按个人需要单独处理。

仓库维护者运行 `python tools/bundle.py` 从暂存区生成两个独立源码包和摘要清单。桌面以 CLI JSON 调用核心，支持 `HC_ENTRY`、`HC_PYTHON` 选择已安装的另一个核心路径和解释器。CI 只缓存 PyQt 安装依赖，按系统、解释器和依赖清单区分。绝不缓存用户目录、运行工件或数据库。

## 资料处理与离线核查

Hermes 安装可能在启动阶段替换 Python 进程。适配器等待初始化结束后再读取任务内容。未分离的工具请求或内部内容被阻断。仅有普通文本时标记缺少独立证据，等待主会话核对。任务标题应尽量短，材料只放需要检查的内容。桌面收到下载回执后可以打开用户本机的下载目录。

发布前执行 `python -B tools/audit.py --release`、`python -B tools/bundle.py`、`python -B tools/check_bundle.py`。维护环境额外需要 PyYAML。安装用户无需安装这个检查依赖。
