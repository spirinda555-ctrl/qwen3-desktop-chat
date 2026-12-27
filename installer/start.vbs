Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
base = fso.GetParentFolderName(fso.GetParentFolderName(WScript.ScriptFullName))
sh.CurrentDirectory = base

ready = fso.FileExists(fso.BuildPath(base, "llama-bin\llama-server.exe")) And fso.FileExists(fso.BuildPath(base, ".venv\Scripts\pythonw.exe"))
If Not ready Then
  answer = MsgBox("Initial setup has not been completed." & vbCrLf & "Run setup now to download the AI engine and the default model?", vbYesNo + vbQuestion, "Qwen3 Desktop Chat")
  If answer = vbYes Then
    sh.Run "cmd.exe /c """ & fso.BuildPath(base, "setup.bat") & """", 1, False
  End If
  WScript.Quit
End If
sh.Run "wscript.exe """ & fso.BuildPath(base, "launch_qwen_app.vbs") & """", 0, False
