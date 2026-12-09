; Install to D:\FingerBrowser by default when the machine has a D: drive, so the
; app does not land on the system drive. The user can still pick any folder on
; the directory page. An existing install keeps its own location.
!macro preInit
  ReadRegStr $0 HKCU "${INSTALL_REGISTRY_KEY}" InstallLocation
  StrCmp $0 "" 0 fb_keep
  IfFileExists "D:\*.*" 0 fb_keep
    WriteRegExpandStr HKCU "${INSTALL_REGISTRY_KEY}" InstallLocation "D:\FingerBrowser"
  fb_keep:
!macroend
