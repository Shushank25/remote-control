' Run the watchdog script with no visible window.
' The scheduled task "RemoteControl watchdog" calls this file every 5 minutes.
' wscript.exe is a window program, so no console window is created.
Option Explicit
Dim fso, sh, root, cmd
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
root = fso.GetParentFolderName(fso.GetParentFolderName(WScript.ScriptFullName))
cmd = "powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File " & Chr(34) & root & "\scripts\watchdog.ps1" & Chr(34)
sh.Run cmd, 0, True
