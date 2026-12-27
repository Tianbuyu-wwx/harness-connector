# 使用与运维

**v0.8.0**　先阅读[项目接续、验收和升级步骤](continuity.md)。下文的 finish 表示本轮已返回，默认需要另行审核。

## 三端工作台

使用 [Windows 安装包](windows.md) 时，识别到的客户端会自动注册。源码用户可以用 [README 步骤](../README.md#接入客户端) 给每个客户端单独注册同名 stdio 服务 harness_workbench。确认每端启动参数中的 --client 与该端相符。默认状态目录为 %LOCALAPPDATA%\HarnessConnector，也可在所有客户端和桌面启动前设置相同的 HC_HOME 绝对路径。工作台数据库位于其中的 workbench/center.sqlite3。只使用本地磁盘，避免放在云同步目录。

| 目的 | MCP 调用 | 注意事项 |
| --- | --- | --- |
| 定位上下文 | `project_list` / `project_get` | 新用户已有 `inbox`。`project_save` 新建传 rev=0，更新先读最新 rev。项目说明无法授予文件权限。 |
| 派单 | `task_create` | 必填 project、rev、to、title、goal、criteria。用唯一 request_id 防重复。文字默认 manual，工程 job 需自动模式。 |
| 接单和转交 | `task_list` 传 owner=me，`task_get` 传 id，然后 `task_update` | 用最新 id、version、rev、note 和 action。负责端先 accept。progress、block 和 transfer 需 next_step，转交还需 to。接收端再次 accept。 |
| 收结果 | `task_update` 传 action=finish、note 和 evidence | 发送端通过 `task_get` 查看。自动单用 `task_wait` 等待，pending 时沿用相同编号。状态不明时先核对，避免重复调用。 |
| 权限和测试 | `project_access` / `worker_status` | 前者返回当前端授权清单或指定片段。后者返回队列和本地调用计数，不能代替供应商额度检查。 |

## 应用图标

Windows 桌面版会查找当前用户的 Codex 应用包、常用安装目录、应用注册项和同名快捷方式。只读取本地应用资源，不执行快捷方式或启动客户端。Hermes 优先读取安装目录中的图标，DSH 读取程序图标，Codex 可读取应用包中的品牌图标。检测结果仅在当前进程内缓存，不下载或导出图标文件。

在“我的电脑 → 三端与运行”查看各端的“应用图标”行。桌面程序、命令行入口、运行中的进程和授权状态分别检测。仅安装 CLI、非标准安装未被发现、资源不可读时会显示通用图标。安装、升级或移动应用后，请重新打开工作台。图标状态不影响派单，也不会授予工程权限。

## 其他 MCP 客户端

先运行一次离线示例建立状态目录。在其中的 `workbench/peers.txt` 每行写一个额外名称，例如 `editor`。UTF-8，多个身份分别占一行，首字符为小写英文字母，后续可用小写字母、数字、下划线和短横线，共 1 至 14 字符。内置名称及 user、me、all 为保留字。重启所有客户端和工作台，用 `tools/install.py --client editor` 生成配置。外部端可人工交接和接入已授权的本地检查。移除前请先转出未完成任务。不要把完整配置或路径贴到公开 issue。

## 工程功能

1. 选择“项目权限 → 添加项目”。核对目录、各端权限和可用文件。各端默认关闭，新增文件默认只读。按需将文件设为可改副本。单文件最多 256 KiB，单项目总计不超过 4 MiB，限受支持的 UTF-8 文本。
2. 要测试时，在运行设置里批准固定的 Python 入口，例如 `-m unittest discover`。使用已缓存的可信 Linux 镜像，需包含 `/usr/bin/timeout` 和 `/usr/local/bin/python`。可检测镜像，或填完整 sha256 ID。勾选按需启动才允许启动 Docker Desktop。已有实例保持运行，工作进程仅尝试关闭由自己启动且仍空闲的实例。
3. 从新建任务选择审阅、修改副本、运行检查或修改并检查。MCP 对应 job 为 read、edit、run、edit_run。执行端和发起端均须有对应授权。选择 run 只执行本地命令。精确替换指定 file、sha256、before 和 after，可跳过模型。模型改代码只发送所选片段和必要任务材料。
4. 移动项目后核对建议的新位置。存在多个副本时先查看差异，合并独立更改，手动选择冲突版本。路径和窗口活动是线索，需确认。Python 静态检查与失败定位仅覆盖部分调用和常见错误。
5. 先在“待验收”确认所有相关修改和复验轮次，再在“项目概览 → 工程 → 联合验收”检查当前文件、命令、用例数和变更。需匹配当前版本的完整 unittest 或 pytest 通过记录，出现跳过、截断或版本变化时先复验。确认整组写回会备份并逐项核对原件。原件有新改动时停止覆盖。可在该页撤回最近一组。

## 可选的 Codex 个人队列

以下配置对应原有 HC- 个人配方队列。在三端工作台中点“设置 → 打开 Codex 个人队列”。使用安装器自动注册过 Codex 时不必重复添加。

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

EXE 用户请看 [Windows 安装、备份和卸载](windows.md)。下文适用于独立源码包。

先运行 `.\Setup.ps1 -CheckOnly`，需要桌面组件时加 `-Desktop` 检查依赖清单。此步只检查解释器和安装文件，不创建环境、快捷方式或 Codex 配置。只在信任当前 PATH 和本机安装目录时使用自动查找。

- 未指定解释器时，安装器先用 `py.exe` 依次检查 3.12、3.11。启动器找不到对应版本时，会继续检查 PATH 中的 Python 和用户、系统的常见安装目录，跳过 WindowsApps 的商店占位程序。
- 看到 `No installed Python found` 的旧版用户可下载 0.4.2 或更新版。已有项目环境时，可使用 `.\Setup.ps1 -Python ".\.venv\Scripts\python.exe" -Endpoint dsh` 安装核心。明确给出的解释器不能使用时会在注册前停止。
- 维护者应使用独立的 CODEX_HOME 与 HC_HOME 验收。Windows 的发行包检查会实际执行 PowerShell 安装和重装，并从独立目录启动注册的 MCP 命令，核对入口文件身份、版本和接单设置。路径写法不同但指向同一文件时允许通过，同名副本会被拒绝。

核心包和可选界面包在同一目录解压。使用 -Standalone 跳过 Codex 配置。常规安装更新 Codex 的具名配置段、路由技能和可选 Windows 快捷方式。备份在 Codex 主目录的 backups 子目录。升级请先结束在途任务，解压新版本到独立目录，重新执行安装器并重新连接。回退时对上一版本执行相同安装命令。请保留当前数据备份，不要向旧程序提供它不支持的数据库版本。

卸载时先关闭界面与任务进程。在 Codex 配置中仅移除 managed harness_connector 的 BEGIN 至 END 块，同时移除名为 codex-harness-routing 的技能和创建的快捷方式，最后移走本版本程序目录。不要覆盖之后新增的其他配置。用户状态目录保留，按个人需要单独处理。

仓库维护者运行 `python tools/bundle.py` 从暂存区生成两个独立源码包和摘要清单。工作台依赖同目录的 MIT 核心，共用本机任务库。旧的个人面板以 CLI JSON 调用核心，支持 `HC_ENTRY`、`HC_PYTHON` 选择已安装的另一个核心路径和解释器。CI 只缓存 pip 安装依赖，按系统、解释器和依赖清单区分。绝不缓存用户目录、运行工件或数据库。

## 资料处理与离线核查

Hermes 安装可能在启动阶段替换 Python 进程。适配器等待初始化结束后再读取任务内容。未分离的工具请求或内部内容被阻断。仅有普通文本时标记缺少独立证据，等待主会话核对。任务标题应尽量短，材料只放需要检查的内容。桌面收到下载回执后可以打开用户本机的下载目录。

发布前执行 `python -B tools/audit.py --release`、`python -B tools/bundle.py`、`python -B tools/check_bundle.py`。维护环境额外需要 PyYAML。安装用户无需安装这个检查依赖。

## 执行端选择和长时间监测

首次安装默认 auto。安装时指定 `python tools/install.py --endpoint dsh` 或 `.\Setup.ps1 -Endpoint hermes -Desktop`。以后不带该参数重装会保留上次的选择。设置存在当前状态库，桌面与 MCP 需要使用同一个状态目录。选择只影响今后的模型派单，已批准的本地任务不会因此取消。旧于 0.4.0 的程序不识别该选择，请在切换后重新连接仍在使用旧版的会话。

- auto 只检测安装入口。hermes 和 dsh 只检测指定端。local 停止自动外派，不查询任何用量。禁用不会卸载软件，也不会影响用户自己的网关。
- 从桌面“接单与额度”修改，或用本机命令 `python hc.py endpoint auto`。有模型任务在途时先完成或取消它。无法通过 MCP 修改执行端设置。`connector_status` 的 endpoint 表示当前设置，installed 只包含已启用端的探测结果，routes 指明可用任务类型。入口存在并不保证订阅有效。
- 运行脚本、下载、模型任务仍然串行。同一工作进程内最多同时监测四个已在运行的外部进程。等待使用系统句柄，每个作业只占一个等待单元。超出数量的任务排队，原进程可能在接续前退出。失去原进程身份时不给出虚假的成功回执。
