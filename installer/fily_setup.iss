; Inno Setup script for Fily Windows Installer (zero-admin per-user install)
; Download Inno Setup: https://jrsoftware.org/isdl.php
; Build first: py -3.13 build.py
; Then compile this script in Inno Setup to produce: dist_installer\Fily-Setup-1.0.0.exe

#define MyAppName "Fily"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "Fily"
#define MyAppExeName "Fily.exe"

[Setup]
AppId={{8E5F3D71-3F29-4A1E-9C4B-62F90A54D101}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist_installer
OutputBaseFilename=Fily-Setup-{#MyAppVersion}
SetupIconFile=..\assets\fily.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional icons:"; Flags: unchecked

[Files]
Source: "..\dist\Fily\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
; Register HKCU right-click context menu ("Open with Fily") immediately on install
Root: HKCU; Subkey: "Software\Classes\*\shell\Fily"; ValueType: string; ValueName: ""; ValueData: "Open with Fily"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\*\shell\Fily"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#MyAppExeName},0"
Root: HKCU; Subkey: "Software\Classes\*\shell\Fily\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent
