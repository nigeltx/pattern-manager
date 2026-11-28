; Inno Setup script. Installs for the current user only, so no admin prompt.
; Built by GitHub Actions:  iscc /DMyAppVersion=0.1.0 packaging\installer.iss
#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif

[Setup]
AppId={{4473D2B0-D7EC-4401-8C58-D5005A6F3366}
AppName=Pattern Manager
AppVersion={#MyAppVersion}
AppPublisher=Nigel's studio
DefaultDirName={localappdata}\Programs\Pattern Manager
DefaultGroupName=Pattern Manager
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist-installer
OutputBaseFilename=PatternManager-Setup-{#MyAppVersion}
SetupIconFile=..\pm\icon.ico
UninstallDisplayIcon={app}\PatternManager.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\PatternManager\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Pattern Manager"; Filename: "{app}\PatternManager.exe"
Name: "{userdesktop}\Pattern Manager"; Filename: "{app}\PatternManager.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\PatternManager.exe"; Description: "Start Pattern Manager"; Flags: nowait postinstall skipifsilent
; a silent install is an update from inside the app (pm/updater.py): start the new version again
Filename: "{app}\PatternManager.exe"; Flags: nowait; Check: WizardSilent
