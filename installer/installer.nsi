Unicode true
!include "MUI2.nsh"

!ifndef STAGEDIR
  !define STAGEDIR "..\installer\staging"
!endif
!ifndef OUTFILE
  !define OUTFILE "..\installer\qwen3-desktop-chat-setup-v1.4.0.exe"
!endif

!define APPNAME "Qwen3 Desktop Chat"
!define VERSION "1.4.0"
!define UNINSTKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\Qwen3-Desktop-Chat"

Name "${APPNAME} ${VERSION}"
OutFile "${OUTFILE}"
InstallDir "$LOCALAPPDATA\Qwen3-Desktop-Chat"
InstallDirRegKey HKCU "${UNINSTKEY}" "InstallLocation"
RequestExecutionLevel user
SetCompressor /SOLID lzma

VIProductVersion "1.4.0.0"
VIAddVersionKey "ProductName" "${APPNAME}"
VIAddVersionKey "FileDescription" "${APPNAME} Setup"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "MIT License"

!define MUI_ICON "..\qwen_app.ico"
!define MUI_UNICON "..\qwen_app.ico"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\setup.bat"
!define MUI_FINISHPAGE_RUN_TEXT "Run initial setup now (downloads the AI engine and default model)"
!define MUI_FINISHPAGE_RUN_FUNCTION RunSetup

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "..\LICENSE"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Function .onInit
  SetShellVarContext current
  SetRegView 64
FunctionEnd

Function un.onInit
  SetShellVarContext current
  SetRegView 64
FunctionEnd

Function RunSetup
  SetOutPath "$INSTDIR"
  ExecShell "open" "$INSTDIR\setup.bat"
FunctionEnd

Section "Install"
  SetOutPath "$INSTDIR"
  File /r "${STAGEDIR}\*.*"

  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateDirectory "$SMPROGRAMS\${APPNAME}"
  CreateShortcut "$DESKTOP\Qwen3-4B Chat.lnk" "$WINDIR\System32\wscript.exe" '"$INSTDIR\installer\start.vbs"' "$INSTDIR\qwen_app.ico" 0
  CreateShortcut "$SMPROGRAMS\${APPNAME}\${APPNAME}.lnk" "$WINDIR\System32\wscript.exe" '"$INSTDIR\installer\start.vbs"' "$INSTDIR\qwen_app.ico" 0
  CreateShortcut "$SMPROGRAMS\${APPNAME}\Run initial setup.lnk" "$INSTDIR\setup.bat" "" "$INSTDIR\qwen_app.ico" 0
  CreateShortcut "$SMPROGRAMS\${APPNAME}\Uninstall.lnk" "$INSTDIR\Uninstall.exe"

  WriteRegStr HKCU "${UNINSTKEY}" "DisplayName" "${APPNAME}"
  WriteRegStr HKCU "${UNINSTKEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINSTKEY}" "DisplayIcon" "$INSTDIR\qwen_app.ico"
  WriteRegStr HKCU "${UNINSTKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTKEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${UNINSTKEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegStr HKCU "${UNINSTKEY}" "URLInfoAbout" "https://github.com/spirinda555-ctrl/qwen3-desktop-chat"
  WriteRegDWORD HKCU "${UNINSTKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTKEY}" "NoRepair" 1
SectionEnd

Section "Uninstall"
  Delete "$DESKTOP\Qwen3-4B Chat.lnk"
  RMDir /r "$SMPROGRAMS\${APPNAME}"

  Delete "$INSTDIR\qwen_app.py"
  Delete "$INSTDIR\qwen_ui.html"
  Delete "$INSTDIR\setup.bat"
  Delete "$INSTDIR\setup.sh"
  Delete "$INSTDIR\run.sh"
  Delete "$INSTDIR\run-chat-app.bat"
  Delete "$INSTDIR\launch_qwen_app.vbs"
  Delete "$INSTDIR\requirements.txt"
  Delete "$INSTDIR\README.md"
  Delete "$INSTDIR\README.ru.md"
  Delete "$INSTDIR\LICENSE"
  Delete "$INSTDIR\qwen_app.ico"
  Delete "$INSTDIR\.gitignore"
  RMDir /r "$INSTDIR\docs"
  RMDir /r "$INSTDIR\installer"
  RMDir /r "$INSTDIR\__pycache__"

  ; Preserve user data unless the user explicitly chooses to delete it.
  IfSilent keep_data
  MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "Also delete your chats, projects, uploaded files, skills, downloaded models and runtime files?$\r$\n$\r$\nChoose No to keep your data for a future reinstall." IDNO keep_data
    Delete "$INSTDIR\chats.json"
    Delete "$INSTDIR\projects.json"
    Delete "$INSTDIR\qwen_app.log"
    RMDir /r "$INSTDIR\models"
    RMDir /r "$INSTDIR\uploads"
    RMDir /r "$INSTDIR\llama-bin"
    RMDir /r "$INSTDIR\.venv"
    RMDir /r "$INSTDIR\skills"
    RMDir /r "$INSTDIR\_dl_tmp"
  keep_data:

  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${UNINSTKEY}"
SectionEnd
