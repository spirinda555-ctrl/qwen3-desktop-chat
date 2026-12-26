Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

' Папка, в которой лежит этот скрипт
base = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = base

' Порядок поиска Python: QWEN_PYTHON, .venv, venv, pythonw.exe из PATH
py = ""
envPy = sh.ExpandEnvironmentStrings("%QWEN_PYTHON%")
If envPy <> "%QWEN_PYTHON%" And envPy <> "" Then
  If fso.FileExists(envPy) Then py = envPy
End If
If py = "" Then
  c1 = fso.BuildPath(base, ".venv\Scripts\pythonw.exe")
  c2 = fso.BuildPath(base, "venv\Scripts\pythonw.exe")
  If fso.FileExists(c1) Then
    py = c1
  ElseIf fso.FileExists(c2) Then
    py = c2
  Else
    py = "pythonw.exe"
  End If
End If

sh.Run """" & py & """ """ & fso.BuildPath(base, "qwen_app.py") & """", 0, False
