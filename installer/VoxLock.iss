; Inno Setup script for VoxLock.
;
; Build the PyInstaller folder first:
;   python -m PyInstaller --noconfirm --clean voxlock.spec
;
; Then compile this script with Inno Setup 6:
;   iscc installer\VoxLock.iss
;
; The installer is per-user (no administrator rights), installs under
; %LOCALAPPDATA%\Programs, and never deletes enrolled profiles on uninstall.

#define AppName "VoxLock"
#define AppVersion "1.0.0"
#define AppPublisher "VoxLock Labs"
#define AppExeName "VoxLock.exe"
#define AppId "{{6D2F3C2A-9A47-4E2B-8B0B-7C5B0F5A9D11}"
#define RepoURL "https://github.com/kranthikiran885366/windows-voice-passphrase-biometric-lock"

[Setup]
AppId={#AppId}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#RepoURL}
AppSupportURL={#RepoURL}/issues
AppUpdatesURL={#RepoURL}/releases
AppCopyright=Copyright (c) 2026 VoxLock Labs. All rights reserved.
VersionInfoCompany={#AppPublisher}
VersionInfoDescription={#AppName} Setup
VersionInfoProductName={#AppName}
VersionInfoProductVersion={#AppVersion}
VersionInfoVersion=1.0.0.0
VersionInfoCopyright=Copyright (c) 2026 VoxLock Labs. All rights reserved.
DefaultDirName={localappdata}\Programs\VoxLock
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
MinVersion=10.0
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupLogging=yes
OutputDir=..\dist\installer
OutputBaseFilename=VoxLock-{#AppVersion}-setup
SetupIconFile=..\windows\app_icon.ico
UninstallDisplayIcon={app}\{#AppExeName}
UninstallDisplayName={#AppName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
LicenseFile=..\LICENSE
; Signed builds should also set SignTool and SignedUninstaller in a private
; override file. See docs/RELEASING.md.

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"; Flags: unchecked

[Files]
Source: "..\dist\VoxLock\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Parameters: "launch"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Parameters: "launch"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Parameters: "launch"; Description: "Open {#AppName} setup"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Remove only generated caches, never user profiles or keys.
Type: filesandordirs; Name: "{app}\__pycache__"

[Code]
function InitializeSetup(): Boolean;
begin
  Result := True;
end;
