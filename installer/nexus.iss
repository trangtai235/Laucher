#ifndef AppVersion
  #define AppVersion "0.1.1"
#endif

#define AppName "Nexus Game Launcher"
#define AppPublisher "trangtai235"
#define AppURL "https://github.com/trangtai235/Laucher"
#define AppExeName "NexusGameLauncher.exe"

[Setup]
AppId={{8D6F3D4B-4F33-4D4B-A1E7-5A74B7D92C10}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}/issues
AppUpdatesURL={#AppURL}/releases
DefaultDirName={localappdata}\Programs\Nexus Game Launcher
DefaultGroupName={#AppName}
AllowNoIcons=yes
PrivilegesRequired=lowest
OutputDir=..\dist\release
OutputBaseFilename=NexusGameLauncher-Setup-v{#AppVersion}
SetupIconFile=..\data\assets\app_icon.ico
UninstallDisplayIcon={app}\{#AppExeName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
RestartApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut (Tao loi tat Desktop)"; GroupDescription: "Shortcuts:"
Name: "startupicon"; Description: "Launch automatically with Windows (Khoi dong cung Windows)"; GroupDescription: "Startup:"; Flags: unchecked

[Files]
Source: "..\dist\NexusGameLauncher\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "NexusGameLauncher"; ValueData: """{app}\{#AppExeName}"" --minimized"; Flags: uninsdeletevalue; Tasks: startupicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent
