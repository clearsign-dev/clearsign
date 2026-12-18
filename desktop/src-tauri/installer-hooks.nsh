; Tauri CLI 2.12.0 includes this file before its pages, sections and mode
; variables. The reinstall page can remove an MSI before PREINSTALL runs.
; Abort skips this UI-less page on success. Silent setup skips all pages,
; so also check in the first hidden section, before WebView2 and SetOutPath.
!define TALDOKO_MSI_FAMILY "{39307E5E-AECF-5A06-8E57-7C43A8C69BE7}"

Page custom TaldokoMsiPage
Function TaldokoMsiPage
  Call TaldokoRequireNoMsi
  Abort
FunctionEnd

Section "-Taldoko MSI check"
  Call TaldokoRequireNoMsi
SectionEnd

Function TaldokoRequireNoMsi
  Push $0
  Push $1
  ; One related product is enough. Only ERROR_NO_MORE_ITEMS permits setup.
  StrCpy $0 "error"
  ClearErrors
  System::Call 'msi::MsiEnumRelatedProductsW(w "${TALDOKO_MSI_FAMILY}", i 0, i 0, w .r1) i.r0'
  IfErrors taldoko_msi_error
  StrCmp $0 259 taldoko_msi_clear
  StrCmp $0 0 taldoko_msi_found

  taldoko_msi_error:
    SetErrorLevel 1603
    StrCpy $1 "Setup could not check Windows Installer for an existing copy. Close setup and check Installed apps before retrying."
    Goto taldoko_msi_explain
  taldoko_msi_found:
    SetErrorLevel 1638
    StrCpy $1 "Check Installed apps. If Windows Installer manages ClearSign, uninstall it first and keep app data. Use the Taldoko MSI."
  taldoko_msi_explain:
    IfSilent taldoko_msi_stop
    ClearErrors
    ${GetOptions} $CMDLINE "/P" $0
    IfErrors 0 taldoko_msi_stop
    ClearErrors
    ${GetOptions} $CMDLINE "/UPDATE" $0
    IfErrors 0 taldoko_msi_stop
    MessageBox MB_OK|MB_ICONSTOP "$1" /SD IDOK
  taldoko_msi_stop:
    Quit

  taldoko_msi_clear:
    Pop $1
    Pop $0
    ClearErrors
FunctionEnd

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
