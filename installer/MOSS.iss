; MOSS Windows 安装脚本 (Inno Setup 6)
#define MyAppName "MOSS"
#ifndef MyAppVersion
#define MyAppVersion "2.6.0"
#endif
#define MyAppPublisher "MOSS AI Studio"
#define MyAppExeName "MOSS.exe"

[Setup]
AppId={{8C9E5D2B-4A1E-4D6A-9C35-3A2C4B5A1001}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist
OutputBaseFilename=MOSS-Setup-{#MyAppVersion}
SetupIconFile=..\skins\moss_ai\icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes

[Languages]
#ifdef HasChinese
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
#else
Name: "english"; MessagesFile: "compiler:Default.isl"
#endif

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式 (&D)"; GroupDescription: "附加选项:"
Name: "autostart"; Description: "开机自动启动（静默驻留桌面）"; GroupDescription: "附加选项:"; Flags: unchecked

[Files]
Source: "..\dist\MOSS\*"; DestDir: "{app}"; Excludes: "data\*,themes\*,config.yaml"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\dist\MOSS\config.yaml"; DestDir: "{app}"; Flags: onlyifdoesntexist

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "MOSSDesktopPet"; ValueData: """{app}\{#MyAppExeName}"" --minimized"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "立即启动 {#MyAppName}"; Flags: nowait postinstall skipifsilent
