#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{8D6B4F3E-4A2B-4E91-9B7C-6E2D1A5F9C01}
AppName=TeleFlix
AppVersion={#AppVersion}
AppPublisher=TeleFlix
DefaultDirName={localappdata}\Programs\TeleFlix
DefaultGroupName=TeleFlix
PrivilegesRequired=lowest
AllowNoIcons=yes
OutputDir=..\dist
OutputBaseFilename=TeleFlix-Setup
SetupIconFile=teleflix.ico
UninstallDisplayIcon={app}\TeleFlix.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=force

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\TeleFlix\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\TeleFlix"; Filename: "{app}\TeleFlix.exe"
Name: "{group}\{cm:UninstallProgram,TeleFlix}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\TeleFlix"; Filename: "{app}\TeleFlix.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\TeleFlix.exe"; Description: "{cm:LaunchProgram,TeleFlix}"; Flags: nowait postinstall skipifsilent
