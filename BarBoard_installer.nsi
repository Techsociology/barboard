; BarBoard_installer.nsi — NSIS installer script
; Requires NSIS 3.x and the built dist\BarBoard.exe

!define APP_NAME      "BarBoard"
; VERSION is passed in by the CI workflow via /DVERSION=x.y.z
; When compiling locally without /DVERSION, fall back to "0.0.0"
!ifndef VERSION
  !define VERSION "0.0.0"
!endif
!define APP_PUBLISHER "Techsociology(Aran)"
!define APP_EXE       "BarBoard.exe"
!define INSTALL_DIR   "$PROGRAMFILES\BarBoard"
!define DATA_DIR      "$APPDATA\BarBoard"
!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\BarBoard"

Name            "${APP_NAME} ${VERSION}"
OutFile         "BarBoard_Setup_${VERSION}.exe"
InstallDir      "${INSTALL_DIR}"
InstallDirRegKey HKLM "${UNINSTALL_KEY}" "InstallLocation"
RequestExecutionLevel admin
SetCompressor   lzma

;--------------------------------
; Pages
;--------------------------------
!include "MUI2.nsh"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "English"

;--------------------------------
; Installer section
;--------------------------------
Section "Install"
    ; Install exe to Program Files (read-only is fine here)
    SetOutPath "$INSTDIR"
    File "dist\${APP_EXE}"

    ; Create data directory in %APPDATA% — writable without admin rights
    ; DB and .secret_key are stored here
    CreateDirectory "${DATA_DIR}"

    ; Write uninstaller
    WriteUninstaller "$INSTDIR\Uninstall.exe"

    ; Registry entries for Add/Remove Programs
    WriteRegStr HKLM "${UNINSTALL_KEY}" "DisplayName"      "${APP_NAME}"
    WriteRegStr HKLM "${UNINSTALL_KEY}" "DisplayVersion"   "${VERSION}"
    WriteRegStr HKLM "${UNINSTALL_KEY}" "Publisher"        "${APP_PUBLISHER}"
    WriteRegStr HKLM "${UNINSTALL_KEY}" "InstallLocation"  "$INSTDIR"
    WriteRegStr HKLM "${UNINSTALL_KEY}" "UninstallString"  "$INSTDIR\Uninstall.exe"
    WriteRegDWORD HKLM "${UNINSTALL_KEY}" "NoModify"       1
    WriteRegDWORD HKLM "${UNINSTALL_KEY}" "NoRepair"       1

    ; Shortcuts — pass BARBOARD_DATA so DB and secret key go to %APPDATA%\BarBoard
    ; Start Menu
    CreateDirectory "$SMPROGRAMS\${APP_NAME}"
    CreateShortCut "$SMPROGRAMS\${APP_NAME}\${APP_NAME}.lnk" \
        "$INSTDIR\${APP_EXE}" "" "$INSTDIR\${APP_EXE}" 0 SW_SHOWNORMAL \
        "" "BarBoard Staff Manager"
    SetShellVarContext current
    ; Write env var into shortcut via registry so the process inherits it
    WriteRegStr HKCU "Environment" "BARBOARD_DATA" "${DATA_DIR}"
    CreateShortCut "$SMPROGRAMS\${APP_NAME}\Uninstall.lnk" "$INSTDIR\Uninstall.exe"

    ; Desktop shortcut
    CreateShortCut "$DESKTOP\${APP_NAME}.lnk" \
        "$INSTDIR\${APP_EXE}" "" "$INSTDIR\${APP_EXE}" 0 SW_SHOWNORMAL \
        "" "BarBoard Staff Manager"

    ; Notify Windows of the env var change
    SendMessage ${HWND_BROADCAST} ${WM_WININICHANGE} 0 "STR:Environment" /TIMEOUT=5000
SectionEnd

;--------------------------------
; Uninstaller section
;--------------------------------
Section "Uninstall"
    Delete "$INSTDIR\${APP_EXE}"
    Delete "$INSTDIR\Uninstall.exe"
    RMDir  "$INSTDIR"

    Delete "$SMPROGRAMS\${APP_NAME}\${APP_NAME}.lnk"
    Delete "$SMPROGRAMS\${APP_NAME}\Uninstall.lnk"
    RMDir  "$SMPROGRAMS\${APP_NAME}"
    Delete "$DESKTOP\${APP_NAME}.lnk"

    ; Remove the env var
    DeleteRegValue HKCU "Environment" "BARBOARD_DATA"
    SendMessage ${HWND_BROADCAST} ${WM_WININICHANGE} 0 "STR:Environment" /TIMEOUT=5000

    DeleteRegKey HKLM "${UNINSTALL_KEY}"

    ; NOTE: ${DATA_DIR} ($APPDATA\BarBoard) is intentionally NOT deleted
    ; It contains barboard.db — the user's data
    ; They can delete it manually if they want a full wipe
SectionEnd
