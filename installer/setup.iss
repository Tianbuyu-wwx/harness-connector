; SPDX-License-Identifier: MIT
[Setup]
AppId=HarnessConnector.Windows
AppName=Harness Connector
AppVersion={#Version}
AppVerName=Harness Connector {#Version}
AppPublisher=Harness Connector
AppPublisherURL=https://github.com/Tianbuyu-wwx/harness-connector
DefaultDirName={localappdata}\Programs\Harness Connector
UsePreviousAppDir=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
WizardStyle=modern
ShowLanguageDialog=no
DisableWelcomePage=yes
DisableStartupPrompt=yes
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=no
DisableFinishedPage=yes
CloseApplications=no
RestartApplications=no
AllowCancelDuringInstall=no
Compression=lzma2/normal
SolidCompression=yes
OutputDir={#Dest}
OutputBaseFilename=Harness-Connector-{#Version}-windows-x64
UninstallDisplayName=Harness Connector
CreateUninstallRegKey=not Isolated
ChangesEnvironment=no
SetupLogging=no

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "zh"; MessagesFile: "compiler:Default.isl"

[LangOptions]
zh.LanguageID=$0804
zh.LanguageName=简体中文

[Messages]
zh.SetupWindowTitle=安装 %1
zh.ButtonInstall=安装并打开(&I)
zh.ButtonCancel=取消
zh.ButtonBack=返回(&B)
zh.ButtonNext=下一步(&N)
zh.ButtonFinish=完成(&F)
zh.WizardReady=安装三端工作台
zh.ReadyLabel1=仅为当前用户安装 Harness Connector，内置 Python 和桌面运行库。
zh.ReadyLabel2a=安装后自动打开工作台。已打开的客户端需重新连接。
zh.ReadyLabel2b=安装后自动打开工作台。已打开的客户端需重新连接。
zh.WizardInstalling=正在安装
zh.InstallingLabel=正在准备工作台和客户端连接，请稍候。
zh.StatusExtractFiles=正在解压离线运行库…
zh.StatusCreateDirs=正在创建安装目录…
zh.StatusCreateRegistryEntries=正在注册当前用户的应用…
zh.StatusSavingUninstall=正在保存卸载信息…
zh.StatusCreateIcons=正在创建快捷方式…
zh.StatusRunProgram=正在检测并配置客户端…
zh.ConfirmUninstall=要移除 %1 和本程序写入的连接吗？任务记录和项目文件会保留。
zh.UninstallStatusLabel=正在移除 %1…
zh.UninstalledAll=%1 已卸载。

[CustomMessages]
en.Summary=Install for this Windows user only. Python and the desktop libraries are included.%n%nPreview detected Codex, Hermes, DeepSeek Harness and OpenCode connections in the app. Confirm to back up and connect selected clients.%n%nNo account sign-in, model calls or project permissions. Reopen connected clients after setup.
zh.Summary=安装后预览 Codex、Hermes、DSH 和 OpenCode 连接，确认后先备份再接入所选端。遇到冲突保留原配置。%n%n无需联网，不会登录账号、调用模型或授予项目权限。
en.Repair=Reconnect clients
zh.Repair=重新连接
en.Failed=Setup could not configure clients. Use Reconnect clients from the Start menu.
zh.Failed=客户端配置未完成。请从开始菜单打开「重新连接」。

[Files]
Source: "{#Payload}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userdesktop}\Harness Connector"; Filename: "{app}\python\pythonw.exe"; Parameters: "-I -B -X utf8 ""{app}\desktop\workbench.py"""; WorkingDir: "{app}"; Check: not Isolated
Name: "{userprograms}\Harness Connector\Harness Connector"; Filename: "{app}\python\pythonw.exe"; Parameters: "-I -B -X utf8 ""{app}\desktop\workbench.py"""; WorkingDir: "{app}"; Check: not Isolated
Name: "{userprograms}\Harness Connector\{cm:Repair}"; Filename: "{app}\python\pythonw.exe"; Parameters: "-I -B -X utf8 ""{app}\desktop\workbench.py"" --connect"; WorkingDir: "{app}"; Check: not Isolated
Name: "{app}\Harness Connector"; Filename: "{app}\python\pythonw.exe"; Parameters: "-I -B -X utf8 ""{app}\desktop\workbench.py"""; WorkingDir: "{app}"

[Code]
function Isolated: Boolean;
begin
  Result := ExpandConstant('{param:ISOLATED|0}') = '1';
end;

function UpdateReadyMemo(Space, NewLine, UserInfo, DirInfo, TypeInfo, ComponentsInfo,
  GroupInfo, TasksInfo: String): String;
begin
  Result := CustomMessage('Summary') + NewLine + NewLine + ExpandConstant('{app}');
end;

function Configure(const Mode: String): Boolean;
var
  Code: Integer;
begin
  Result := Exec(ExpandConstant('{app}\python\python.exe'),
    '-I -B -X utf8 "' + ExpandConstant('{app}\tools\windows_clients.py') + '" ' + Mode,
    ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0);
end;

var
  RegistrationFailed: Boolean;

procedure CurStepChanged(Step: TSetupStep);
var
  ExitStatus: Integer;
begin
  if (Step = ssDone) and (ExpandConstant('{param:HCVERIFY|0}') = '1') and not Isolated then
    Exec(ExpandConstant('{app}\python\pythonw.exe'),
      '-I -B -X utf8 "' + ExpandConstant('{app}\desktop\workbench.py') + '" --updated',
      ExpandConstant('{app}'), SW_SHOWNORMAL, ewNoWait, ExitStatus);
  if (Step = ssDone) and not WizardSilent then
    Exec(ExpandConstant('{app}\python\pythonw.exe'),
      '-I -B -X utf8 "' + ExpandConstant('{app}\desktop\workbench.py') + '" --setup',
      ExpandConstant('{app}'), SW_SHOWNORMAL, ewNoWait, ExitStatus);
  if (Step = ssPostInstall) and WizardSilent and (ExpandConstant('{param:KEEPCLIENTS|0}') <> '1') then
  begin
    RegistrationFailed := not Configure('install');
    if RegistrationFailed then
      SuppressibleMsgBox(CustomMessage('Failed'), mbError, MB_OK, IDOK);
  end;
end;

function GetCustomSetupExitCode: Integer;
begin
  if RegistrationFailed then Result := 20 else Result := 0;
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if (Step = usUninstall) and (ExpandConstant('{param:KEEPCLIENTS|0}') <> '1') then
    if not Configure('remove') then
      Log('Automatic connection cleanup was incomplete.');
end;
