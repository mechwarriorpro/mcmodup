; Inno Setup 6 — compiled only after freezing the Windows x64 application.
#ifndef AppVersion
  #error AppVersion is required
#endif
#ifndef BundleDir
  #error BundleDir is required
#endif
#ifndef ReleaseDir
  #error ReleaseDir is required
#endif

[Setup]
AppId={{e75edbcf-59ac-413a-864f-3fda24ac442c}
AppName=MCModUp
AppVersion={#AppVersion}
AppPublisher=MCModUp
AppPublisherURL=https://github.com/mechwarriorpro/mcmodup
AppSupportURL=https://github.com/mechwarriorpro/mcmodup/issues
AppUpdatesURL=https://github.com/mechwarriorpro/mcmodup/releases
DefaultDirName={localappdata}\Programs\MCModUp
DefaultGroupName=MCModUp
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
UninstallDisplayIcon={app}\MCModUp-Desktop.exe
UninstallDisplayName=MCModUp
VersionInfoVersion={#AppVersion}
VersionInfoCompany=MCModUp
VersionInfoDescription=MCModUp Windows Installer
SetupIconFile=mcmodup.ico
OutputDir={#ReleaseDir}
OutputBaseFilename=MCModUp-{#AppVersion}-Windows-x64-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
RestartApplications=no

[Tasks]
Name: desktopicon; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "{#BundleDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\MCModUp"; Filename: "{app}\MCModUp-Desktop.exe"; WorkingDir: "{app}"
Name: "{group}\MCModUp Command Prompt"; Filename: "{cmd}"; Parameters: "/D /K mcmodup.exe --help"; WorkingDir: "{app}"; IconFilename: "{app}\mcmodup.exe"
Name: "{autodesktop}\MCModUp"; Filename: "{app}\MCModUp-Desktop.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\MCModUp-Desktop.exe"; Description: "Open MCModUp"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent
