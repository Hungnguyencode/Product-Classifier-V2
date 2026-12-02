Unicode True
!include "MUI2.nsh"
!include "x64.nsh"

Name "Product Classifier V2 ${VERSION}"
OutFile "${SETUP}"
InstallDir "$LOCALAPPDATA\Programs\ProductClassifierV2"
InstallDirRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ProductClassifierV2" "InstallLocation"
RequestExecutionLevel user
SetCompressor /SOLID lzma
VIProductVersion "${WINDOWS_VERSION}"
VIAddVersionKey /LANG=1033 "ProductName" "Product Classifier V2"
VIAddVersionKey /LANG=1033 "FileDescription" "Product Classifier V2 Windows Setup"
VIAddVersionKey /LANG=1033 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1033 "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=1033 "LegalCopyright" "Product Classifier V2 contributors"
!define MUI_ICON "${APP_ICON}"
!define MUI_UNICON "${APP_ICON}"
!define MUI_ABORTWARNING
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

!define ENTRY "Software\Microsoft\Windows\CurrentVersion\Uninstall\ProductClassifierV2"

!macro CheckAppStopped
    System::Call 'kernel32::CreateMutexW(p 0, i 0, w "Local\ProductClassifierV2-Desktop-cfa521") p .r0 ?e'
    Pop $1
    ${If} $0 == 0
    ${OrIf} $1 == 183
        MessageBox MB_OK|MB_ICONEXCLAMATION "Close Product Classifier V2 before continuing." /SD IDOK
        SetErrorLevel 2
        Abort
    ${EndIf}
!macroend

Function .onInit
    ${IfNot} ${RunningX64}
        MessageBox MB_OK|MB_ICONSTOP "Windows x64 is required." /SD IDOK
        SetErrorLevel 1
        Abort
    ${EndIf}
    !insertmacro CheckAppStopped
FunctionEnd

Function un.onInit
    !insertmacro CheckAppStopped
FunctionEnd

Section "Install" SEC_APP
    SetShellVarContext current
    IfFileExists "$INSTDIR\.pcv2-install" owned_install
    IfFileExists "$INSTDIR\*" install_refused
    SetOutPath "$INSTDIR"
    ClearErrors
    FileOpen $3 "$INSTDIR\.pcv2-install" w
    IfErrors install_refused
    FileWrite $3 "ProductClassifierV2"
    FileClose $3
    owned_install:
    SetOutPath "$INSTDIR"
    IfFileExists "$INSTDIR\app\ProductClassifierV2.exe" install_ready
    IfFileExists "$INSTDIR\app-backup\ProductClassifierV2.exe" 0 install_ready
        ClearErrors
        Rename "$INSTDIR\app-backup" "$INSTDIR\app"
        IfErrors install_failed
    install_ready:
    RMDir /r "$INSTDIR\app-next"
    SetOutPath "$INSTDIR\app-next"
    ClearErrors
    File /r "${PAYLOAD}\*"
    IfErrors install_failed
    SetOutPath "$INSTDIR"
    RMDir /r "$INSTDIR\app-backup"
    IfFileExists "$INSTDIR\app\ProductClassifierV2.exe" 0 promote_new
        ClearErrors
        Rename "$INSTDIR\app" "$INSTDIR\app-backup"
        IfErrors install_failed
    promote_new:
    ClearErrors
    Rename "$INSTDIR\app-next" "$INSTDIR\app"
    IfErrors restore_prior
    WriteUninstaller "$INSTDIR\Uninstall.exe"
    SetOutPath "$INSTDIR\app"
    CreateShortcut "$DESKTOP\Product Classifier V2.lnk" "$INSTDIR\app\ProductClassifierV2.exe"
    CreateShortcut "$SMPROGRAMS\Product Classifier V2.lnk" "$INSTDIR\app\ProductClassifierV2.exe"
    SetOutPath "$INSTDIR"
    WriteRegStr HKCU "${ENTRY}" "DisplayName" "Product Classifier V2"
    WriteRegStr HKCU "${ENTRY}" "Publisher" "Product Classifier V2 contributors"
    WriteRegStr HKCU "${ENTRY}" "DisplayVersion" "${VERSION}"
    WriteRegStr HKCU "${ENTRY}" "InstallLocation" "$INSTDIR"
    WriteRegStr HKCU "${ENTRY}" "DisplayIcon" "$INSTDIR\app\ProductClassifierV2.exe"
    WriteRegStr HKCU "${ENTRY}" "UninstallString" '$\"$INSTDIR\Uninstall.exe$\"'
    WriteRegStr HKCU "${ENTRY}" "QuietUninstallString" '$\"$INSTDIR\Uninstall.exe$\" /S'
    WriteRegDWORD HKCU "${ENTRY}" "NoModify" 1
    WriteRegDWORD HKCU "${ENTRY}" "NoRepair" 1
    RMDir /r "$INSTDIR\app-backup"
    Goto install_done
    restore_prior:
    Rename "$INSTDIR\app-backup" "$INSTDIR\app"
    install_failed:
    RMDir /r "$INSTDIR\app-next"
    MessageBox MB_OK|MB_ICONSTOP "Installation failed. Close the application and check disk space and permissions." /SD IDOK
    SetErrorLevel 1
    Abort
    install_refused:
    MessageBox MB_OK|MB_ICONSTOP "Installation refused: target folder is not empty and does not belong to Product Classifier V2." /SD IDOK
    SetErrorLevel 1
    Abort
    install_done:
SectionEnd

Section "Uninstall"
    SetShellVarContext current
    SetOutPath "$LOCALAPPDATA"
    IfFileExists "$INSTDIR\.pcv2-install" owned_uninstall
        MessageBox MB_OK|MB_ICONSTOP "Uninstall refused: target directory is not a Product Classifier V2 installation." /SD IDOK
        SetErrorLevel 1
        Abort
    owned_uninstall:
    Delete "$DESKTOP\Product Classifier V2.lnk"
    Delete "$SMPROGRAMS\Product Classifier V2.lnk"
    RMDir /r "$INSTDIR\app"
    RMDir /r "$INSTDIR\app-next"
    RMDir /r "$INSTDIR\app-backup"
    DeleteRegKey HKCU "${ENTRY}"
    ; Retry Uninstall.exe deletion briefly for normal GUI/AV unlock; NEVER use /REBOOTOK
    ; (path-based PendingFileRenameOperations could delete a newly reinstalled binary on reboot).
    StrCpy $0 0
    retry_del_uninst:
    Delete "$INSTDIR\Uninstall.exe"
    IfFileExists "$INSTDIR\Uninstall.exe" 0 uninst_deleted
    IntOp $0 $0 + 1
    IntCmp $0 6 keep_marker_for_reinstall
    Sleep 250
    Goto retry_del_uninst
    uninst_deleted:
    Delete "$INSTDIR\.pcv2-install"
    RMDir "$INSTDIR"
    keep_marker_for_reinstall:
SectionEnd
