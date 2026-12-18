#include "metadata.iss"
[Setup]
AppId=PiriViewCommunity
AppName=PiriView
AppVerName=PiriView
UninstallDisplayName=PiriView
AppVersion={#PVVersion}
AppPublisher=Reza Piri
AppMutex=Local\PiriViewCommunityDesktop
DefaultDirName={localappdata}\Programs\PiriView Community
DefaultGroupName=PiriView
DisableDirPage=no
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=.
OutputBaseFilename={#PVBase}
SetupIconFile=work\PiriView.ico
UninstallDisplayIcon={app}\PiriView.exe
LicenseFile=payload\LICENSE
InfoBeforeFile=payload\DISCLAIMER.md
Compression=lzma2
SolidCompression=yes
VersionInfoCompany=Reza Piri
VersionInfoVersion={#PVNumeric}
VersionInfoTextVersion={#PVVersion}
VersionInfoProductTextVersion={#PVVersion}
VersionInfoCopyright=Copyright © 2026 Reza Piri
WizardStyle=modern
[Messages]
SetupWindowTitle=%1 Setup
UninstallAppFullTitle=Uninstall %1
[Tasks]
Name: "desktop"; Description: "Create a desktop shortcut"; Flags: unchecked
[Files]
Source: "identity\community-inno.id"; DestDir: "{app}"; Flags: ignoreversion
Source: "payload\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Run]
Filename: "{app}\PiriView.exe"; Description: "Launch PiriView"; Flags: postinstall skipifsilent nowait unchecked
[Code]
procedure UpdateLinks(Action: String);
var
  ResultCode: Integer;
begin
  if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
      '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\Shortcuts.ps1') + '" -Action ' + Action,
      '', SW_HIDE, ewWaitUntilTerminated, ResultCode) or (ResultCode <> 0) then
    SuppressibleMsgBox('Could not update all PiriView shortcuts. Check for conflicts or Windows script restrictions.', mbError, MB_OK, IDOK);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    UpdateLinks('Install');
    if WizardIsTaskSelected('desktop') then UpdateLinks('Desktop');
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then UpdateLinks('Remove');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Target: String;
  Existing: String;
begin
  Result := '';
  Target := ExpandConstant('{app}');
  if Length(Target) > 80 then
    Result := 'Choose a shorter installation path (80 characters or fewer).'
  else if RegQueryStringValue(HKCU64, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\PiriViewCommunity_is1', 'InstallLocation', Existing)
    and (CompareText(RemoveBackslashUnlessRoot(Existing), Target) <> 0) then
    Result := 'Use the existing PiriView directory or uninstall it first.'
  else if DirExists(Target) and not FileExists(Target + '\community-inno.id') then
    Result := 'Choose a new folder. Do not mix installers or overwrite another installation.';
end;
