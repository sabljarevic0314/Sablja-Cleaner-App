; Inno Setup script for Sablja Cleaner. Build with build.ps1, which passes the version and the built folder.
#ifndef AppName
  #define AppName "Sablja Cleaner"
#endif
#ifndef AppGuid
  #define AppGuid "6D0C2B57-41E8-4F0B-8C1D-93A5E7F2B846"
#endif
#ifndef AppVersion
  #define AppVersion "1.1.0"
#endif
#ifndef AppDir
  #define AppDir "..\dist\SabljaCleaner"
#endif
#define AppExe "SabljaCleaner.exe"

[Setup]
AppId={{{#AppGuid}}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Sablja
DefaultDirName={autopf}\{#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=SabljaCleaner-Setup
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; libraries of an older version
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\client"

[Files]
Source: "{#AppDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
; after an update the app starts itself again (see cleaner\updater.py)
Filename: "{app}\{#AppExe}"; Flags: nowait runasoriginaluser; Check: Relaunch

; Settings and history live in %LOCALAPPDATA%\Sablja Cleaner and are kept on uninstall.

[Code]
function Relaunch: Boolean;
begin
  Result := ExpandConstant('{param:relaunch|0}') = '1';
end;
