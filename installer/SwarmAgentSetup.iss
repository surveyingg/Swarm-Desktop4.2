; Swarm AI Agent Windows Standalone Installer (Inno Setup 6)
; Bundles Python 3.11 runtime + all libraries + GUI + Full Windows Access Tools (Zero prerequisites!)
; © 2026 Mostafa Abbasi | +989125123036 | surveyigngg@gmail.com

#define MyAppName "Swarm AI Agent"
#define MyAppVersion "4.2.0"
#define MyAppPublisher "Mostafa Abbasi"
#define MyAppURL "https://aia.zpir.ir"
#define MyAppExeName "SwarmAIAgent.exe"

[Setup]
AppId={{8D4F6A2E-7C51-4F3D-9B2A-1F7E9C4A5040}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} v{#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppSupportPhone=+989125123036
AppCopyright=© 2026 Mostafa Abbasi (surveyigngg@gmail.com)
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
OutputDir=..\dist_installer
OutputBaseFilename=SwarmAgent_Setup_v4.2
SetupIconFile=..\assets\app_icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a Desktop shortcut (Swarm AI Agent)"; GroupDescription: "Additional tasks:"
Name: "autostart"; Description: "Start Swarm AI Agent automatically with Windows (System Tray)"; GroupDescription: "Additional tasks:"; Flags: unchecked

[Files]
Source: "..\dist\SwarmAIAgent\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\_internal\assets\app_icon.ico"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\_internal\assets\app_icon.ico"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "SwarmAIAgent"; ValueData: """{app}\{#MyAppExeName}"" --minimized"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName} now"; Flags: nowait postinstall skipifsilent
