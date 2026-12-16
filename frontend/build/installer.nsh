; Soony NSIS custom upgrade & process cleanup hooks
; Auto-discovered by electron-builder from frontend/build/installer.nsh
; Preserves %LOCALAPPDATA%\Soony\data (soony.db activation & lock state) across upgrades/uninstalls.

!macro _SoonyStopRunningProcesses
  nsExec::Exec '"$SYSDIR\taskkill.exe" /F /IM Soony.exe /IM soony-backend.exe /T'
  Pop $0
  Sleep 400
!macroend

!macro _SoonyCleanStaleInstDir
  ${If} $INSTDIR != ""
  ${AndIf} ${FileExists} "$INSTDIR\Soony.exe"
    ; Remove stale previous-version application binaries while leaving %LOCALAPPDATA%\Soony\data intact
    ; Keep Uninstall Soony.exe intact here so electron-builder's uninstallOldVersion can run if present
    Delete "$INSTDIR\Soony.exe"
    Delete "$INSTDIR\*.dll"
    Delete "$INSTDIR\*.pak"
    Delete "$INSTDIR\*.bin"
    Delete "$INSTDIR\*.dat"
    Delete "$INSTDIR\chrome_*.pak"
    Delete "$INSTDIR\LICENSE*"
    Delete "$INSTDIR\LICENSES.chromium.html"
    Delete "$INSTDIR\resources\app.asar"
    RMDir /r "$INSTDIR\resources\app.asar.unpacked"
    RMDir /r "$INSTDIR\resources\backend"
    RMDir /r "$INSTDIR\locales"
    RMDir /r "$INSTDIR\swiftshader"
  ${EndIf}
!macroend

!macro customInit
  !insertmacro _SoonyStopRunningProcesses
  !insertmacro _SoonyCleanStaleInstDir
!macroend

!macro customCheckAppRunning
  !insertmacro _SoonyStopRunningProcesses
  !ifndef BUILD_UNINSTALLER
    !insertmacro _SoonyCleanStaleInstDir
  !endif
!macroend

!macro customInstall
  ; Ensure user data directory exists without touching existing soony.db (activation & lock state persist)
  SetShellVarContext current
  CreateDirectory "$LOCALAPPDATA\Soony"
  CreateDirectory "$LOCALAPPDATA\Soony\data"
  Delete "$INSTDIR\*.old"
  Delete "$INSTDIR\*.tmp"
!macroend

!macro customUnInit
  !insertmacro _SoonyStopRunningProcesses
!macroend
