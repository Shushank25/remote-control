' Start the wake helper with no window, separate from the host process.
' The host launcher (scripts/start_host.cmd) calls this, so the helper keeps
' running when the host stops or crashes.
Option Explicit
Dim fso, sh, root, cmd
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
root = fso.GetParentFolderName(fso.GetParentFolderName(WScript.ScriptFullName))
cmd = root & "\scripts\start_helper.cmd"
sh.Run Chr(34) & cmd & Chr(34), 0, False
