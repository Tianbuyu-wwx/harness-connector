# Windows 一键安装

升级旧安装前请先[备份和核对任务状态](continuity.md)。关闭正在使用旧版的工作台、工作进程和客户端再安装。

从[正式发行页](https://github.com/Tianbuyu-wwx/harness-connector/releases/latest)下载文件名以 `windows-x64.exe` 结尾的安装器。适用 Windows 10 和 11 x64。程序未使用代码签名，下载后可用 `Get-FileHash` 与同一版本的 `SHA256SUMS` 对照。遵循本机安全策略。

**安装和使用**

1. 打开安装包，点 **安装并打开**。无需管理员权限，无需下载 Python、Qt 或 pip。客户端和模型账户由用户自行安装或登录。工作台本身可以单独使用。
2. 首次启动可预览实际检测到的配置位置，勾选后一次确认。**已配置**表示本地连接参数已写入。重开已运行的客户端，让它加载新设置。如客户端要求确认信任本地 MCP 服务，请审阅后决定。在原聊天调用 `connection_status` 检查当前会话的身份与版本。工作台复测仅验证本机服务。
3. 从首页点「连接」可再次检测，选择一个端即可单独处理。适用于后来才安装的端，以及首次配置时文件被占用的端。没有常驻检测进程。

| 检测对象 | 配置范围 |
| --- | --- |
| Codex | `CODEX_HOME` 或用户目录的 `.codex/config.toml`。注册 `harness_workbench` 和个人队列 `harness_connector`，不改模型或路由技能。 |
| Hermes | `HERMES_HOME` 或 `%LOCALAPPDATA%\hermes` 的 `config.yaml`。保留已有 `mcp_servers` 项。 |
| DeepSeek Harness | `DSH_HOME` 或用户目录的 `.dsh`。为 `profiles\desktop`、`profiles\acp` 下的 `cordis.patch.yml` 分别添加本地 stdio 插件。 |
| OpenCode | 检测命令行入口和 JSON / JSONC 配置，支持 `OPENCODE_CONFIG`。项目覆盖与自定义路径请核对高级设置。 |

检测依据包括桌面程序、命令行入口和已有配置文件。残留配置也可能触发识别。只处理当前账户和检测到的默认或环境变量指定的配置目录。MCP 连接和自动执行是两项设置，安装程序不会调用模型、授予项目权限、启动 Docker 或重启客户端。仅安装 CLI 的用户仍可能看到通用图标。

**备份、升级和移除**

- 程序安装在 `%LOCALAPPDATA%\Programs\Harness Connector`。数据默认保存在 `%LOCALAPPDATA%\HarnessConnector`，可通过 `HC_HOME` 指定。备份在数据目录的 `registration\backups` 下，可能包含其他服务的密钥。仅本人留存，勿公开或上传。`registration\status.json` 只记录配置状态。
- 自定义同名服务、配置格式异常、YAML 引用、符号链接、硬链接或无法写入的配置会被跳过。每份配置单独处理。变更采用临时文件替换。检查原设置后可重新连接。旧版受管块仅在结构符合预期时迁移。未知或被人工修改的块应先备份再核对。
- 升级先结束任务并关闭工作台和使用该 MCP 的客户端，再运行新安装包。保留相同的用户目录和环境变量。卸载时使用 Windows 的 **设置 → 应用 → 已安装的应用**。只撤回仍匹配安装记录的片段，保留其他服务、任务记录、权限记录和备份。若安装后手改过片段、换过配置目录或客户端重排了整个文件，请检查是否留有指向已卸载版本的条目。
- 若系统策略限制 EXE，可以使用[独立源码安装](../README.md#开始)。仅使用 MIT 核心时无需安装桌面组件。

## English

Download the [Windows x64 installer](https://github.com/Tianbuyu-wwx/harness-connector/releases/latest) and compare its SHA-256 with the release checksums. It is unsigned. Click **Install**, preview and confirm the selected clients and reopen the clients. The installer runs offline under the current account. No system Python, pip, PATH edit, model request or project grant is required.

Discovery uses app registrations, CLI entry points and existing profiles. Codex uses `CODEX_HOME` or `.codex/config.toml`. Hermes uses `HERMES_HOME` or `%LOCALAPPDATA%\hermes\config.yaml`. DSH uses `DSH_HOME` or `.dsh` with the desktop and ACP patches. A stale profile can count as a detected client. Run `project_list` in each client to confirm identity. Use 连接 to detect new clients, including OpenCode. Call `connection_status` to confirm a chat session. Silent deployments retain built-in registration unless /KEEPCLIENTS=1 is used. Client trust prompts and provider sign-in remain under your control.

Close the workbench and connected clients before upgrading or removing. Use Windows Installed Apps to uninstall. Keep profile locations and `HC_HOME` unchanged. Uninstall removes matching managed entries only. Tasks and private backups under `registration\backups` remain in the data directory. Backups may contain credentials. Review any conflicting, manually edited or reformatted entries separately.

## Building and verifying

On a Windows x64 build host with Python 3.12, pip and PyYAML, use the tracked source tree. The build downloads hash-pinned inputs, compiles with a temporary portable Inno Setup and writes the two source archives, desktop EXE and SHA-256 list to `dist`.

```powershell
python -B tools/audit.py --release
python -B tools/bundle.py
python -B tools/check_bundle.py
python -B tools/windows_build.py
pwsh -NoProfile -File installer/verify.ps1 -Installer (Get-Item dist/*-windows-x64.exe).FullName -Native
```

The verifier uses a disposable profile, a non-ASCII install path, a system-only PATH, local fixture settings and the installed Python. Hosted CI also checks the no-client case and Windows shortcuts. The release workflow takes a digest on a version tag and tests the downloaded installer on a fresh runner.

## Source and licenses

The installer contains the [MIT core](../LICENSE), [GPLv3 desktop](../desktop/LICENSE), Python source for the application, build scripts and dependency notices. The matching source archives are on the same release. The Python runtime includes its license. Upstream sources for the pinned runtime and desktop libraries are available here.

- [CPython 3.13.17](https://www.python.org/ftp/python/3.13.17/Python-3.13.17.tar.xz) · [Qt 5.15.2](https://download.qt.io/archive/qt/5.15/5.15.2/single/) · [PyQt5 5.15.11](https://pypi.org/project/PyQt5/5.15.11/#files) · [PyQt5-sip 12.17.0](https://pypi.org/project/PyQt5-sip/12.17.0/#files)
- [PyQt-Fluent-Widgets 1.11.3](https://pypi.org/project/PyQt-Fluent-Widgets/1.11.3/#files) · [PyQt5-Frameless-Window 0.8.2](https://pypi.org/project/PyQt5-Frameless-Window/0.8.2/#files) · [darkdetect 0.8.0](https://pypi.org/project/darkdetect/0.8.0/#files)
- [psutil 7.2.2](https://pypi.org/project/psutil/7.2.2/#files) · [pywin32 312](https://github.com/mhammond/pywin32/tree/b312) · [PyYAML 6.0.3](https://pypi.org/project/PyYAML/6.0.3/#files) · [Inno Setup 6.7.4](https://github.com/jrsoftware/issrc/tree/is-6_7_4)
