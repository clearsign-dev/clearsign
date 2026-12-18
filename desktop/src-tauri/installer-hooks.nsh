; Tauri's current-user uninstall key uses the product name.
!define TALDOKO_LEGACY_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\ClearSign"

!macro NSIS_HOOK_PREINSTALL
  Push $0
  ReadRegStr $0 HKCU "${TALDOKO_LEGACY_KEY}" "MainBinaryName"
  StrCmp $0 "clearsign-desktop.exe" taldoko_legacy_found
  StrCmp $0 "" 0 taldoko_legacy_done

  ; A partial registration may have only the uninstall command. Never execute it.
  ReadRegStr $0 HKCU "${TALDOKO_LEGACY_KEY}" "UninstallString"
  StrCmp $0 "" taldoko_legacy_done

  taldoko_legacy_found:
    IfSilent taldoko_legacy_stop
    StrCmp $PassiveMode 1 taldoko_legacy_stop
    StrCmp $UpdateMode 1 taldoko_legacy_stop
    MessageBox MB_OK|MB_ICONSTOP "Check ClearSign in Windows Installed apps. If it is the previous reviewer, close it and uninstall it, keeping app data. Then run Taldoko setup again." /SD IDOK
  taldoko_legacy_stop:
    SetErrorLevel 1638
    Quit

  taldoko_legacy_done:
    Pop $0
    ClearErrors
!macroend
