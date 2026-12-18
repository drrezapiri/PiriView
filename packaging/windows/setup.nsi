Target amd64-unicode
!include "metadata.nsh"
!include "MUI2.nsh"
!include "LogicLib.nsh"
!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\PiriViewCommunity_is1"
!define TITLE "PiriView"
Name "${TITLE}"
Caption "PiriView Setup"
UninstallCaption "Uninstall PiriView"
OutFile "${FILENAME}"
InstallDir "$LOCALAPPDATA\Programs\PiriView Community"
RequestExecutionLevel user
ManifestDPIAware true
SetCompressor /SOLID zlib
SetDatablockOptimize on
CRCCheck force
ShowInstDetails show
ShowUninstDetails show
VIProductVersion "${NUMERIC}"
VIAddVersionKey /LANG=1033 "ProductName" "PiriView"
VIAddVersionKey /LANG=1033 "CompanyName" "Reza Piri"
VIAddVersionKey /LANG=1033 "FileDescription" "PiriView Windows x64"
VIAddVersionKey /LANG=1033 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1033 "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=1033 "LegalCopyright" "Copyright © 2026 Reza Piri"
!define MUI_ICON "work\PiriView.ico"
!define MUI_UNICON "work\PiriView.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TEXT "Install PiriView for your Windows account. No system Python is required. Close any running PiriView sessions.$\r$\n$\r$\nPiriView is developed for medical imaging research and educational purposes. It has not been validated for clinical diagnostic use. Users are responsible for independently verifying results and determining suitability for their intended application."
!insertmacro MUI_PAGE_WELCOME
!define MUI_LICENSEPAGE_BUTTON "Next >"
!define MUI_LICENSEPAGE_TEXT_BOTTOM "The GPL and separate third-party notices will be installed with PiriView."
!insertmacro MUI_PAGE_LICENSE "payload\LICENSE"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\PiriView.exe"
!define MUI_FINISHPAGE_RUN_NOTCHECKED
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

!macro CheckRunning
    System::Call 'kernel32::OpenMutexW(i 0x100000, i 0, w "Local\PiriViewCommunityDesktop") p.r0'
    ${If} $0 != 0
        System::Call 'kernel32::CloseHandle(p r0)'
        MessageBox MB_ICONSTOP|MB_OK "Close PiriView and retry." /SD IDOK
        Abort
    ${EndIf}
!macroend

!macro Links action
    ClearErrors
    ExecWait '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "$INSTDIR\Shortcuts.ps1" -Action ${action}' $1
    ${If} ${Errors}
    ${OrIf} $1 != 0
        MessageBox MB_OK|MB_ICONEXCLAMATION "Could not update all PiriView shortcuts. Check for shortcut conflicts or Windows script restrictions." /SD IDOK
    ${EndIf}
!macroend

Function .onInit
    SetRegView 64
    SetShellVarContext current
    !insertmacro CheckRunning
    ReadRegStr $0 HKCU "${KEY}" "InstallLocation"
    ${If} $0 != ""
        StrCpy $INSTDIR "$0"
    ${EndIf}
FunctionEnd

Section "PiriView desktop and 3D" core
    SectionIn RO
    !insertmacro CheckRunning
    ReadRegStr $0 HKCU "${KEY}" "InstallLocation"
    StrLen $1 $INSTDIR
    ${If} $1 > 80
        MessageBox MB_OK|MB_ICONSTOP "Choose a shorter location (80 characters or fewer) for the nested runtime files." /SD IDOK
        Abort
    ${EndIf}
    ${If} $0 != ""
    ${AndIf} $0 != $INSTDIR
        MessageBox MB_OK|MB_ICONSTOP "Upgrade in the existing PiriView location or uninstall that edition first." /SD IDOK
        Abort
    ${EndIf}
    ${If} ${FileExists} "$INSTDIR\*.*"
    ${AndIfNot} ${FileExists} "$INSTDIR\community-nsis.id"
        MessageBox MB_OK|MB_ICONSTOP "Select an empty folder. Other installations and existing data will not be overwritten." /SD IDOK
        Abort
    ${EndIf}
    ${If} ${FileExists} "$INSTDIR\community-inno.id"
        MessageBox MB_OK|MB_ICONSTOP "Different installation family. Check this installation before upgrading." /SD IDOK
        Abort
    ${EndIf}
    ${If} ${FileExists} "$INSTDIR\community-nsis.id"
        InitPluginsDir
        SetOutPath "$PLUGINSDIR"
        File "RetireFiles.ps1"
        ClearErrors
        ExecWait '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$PLUGINSDIR\RetireFiles.ps1" -InstallRoot "$INSTDIR"' $1
        ${If} ${Errors}
        ${OrIf} $1 != 0
            MessageBox MB_OK|MB_ICONSTOP "Cannot safely retire older application files. Close PiriView and check for modified, linked or locked program files and PowerShell restrictions. Preserve your profile and projects." /SD IDOK
            Abort
        ${EndIf}
    ${EndIf}
    SetOutPath "$INSTDIR"
    File "identity\community-nsis.id"
    File /r "payload\*"
    WriteUninstaller "$INSTDIR\Uninstall.exe"
    !insertmacro Links Install
    WriteRegStr HKCU "${KEY}" "DisplayName" "${TITLE}"
    WriteRegStr HKCU "${KEY}" "Publisher" "Reza Piri"
    WriteRegStr HKCU "${KEY}" "DisplayVersion" "${VERSION}"
    WriteRegStr HKCU "${KEY}" "InstallLocation" "$INSTDIR"
    WriteRegStr HKCU "${KEY}" "DisplayIcon" "$INSTDIR\PiriView.exe"
    WriteRegStr HKCU "${KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
    WriteRegDWORD HKCU "${KEY}" "NoModify" 1
    WriteRegDWORD HKCU "${KEY}" "NoRepair" 1
    WriteRegDWORD HKCU "${KEY}" "EstimatedSize" ${SIZEKB}
SectionEnd

Section /o "Desktop shortcut"
    !insertmacro Links Desktop
SectionEnd

Section "Uninstall"
    SetRegView 64
    SetShellVarContext current
    !insertmacro CheckRunning
    ReadRegStr $0 HKCU "${KEY}" "InstallLocation"
    ${If} $0 != $INSTDIR
    ${OrIfNot} ${FileExists} "$INSTDIR\community-nsis.id"
        Abort
    ${EndIf}
    !insertmacro Links Remove
    !include "remove-owned.nsh"
    Delete "$INSTDIR\community-nsis.id"
    Delete "$INSTDIR\Uninstall.exe"
    RMDir "$INSTDIR"
    DeleteRegKey HKCU "${KEY}"
SectionEnd
