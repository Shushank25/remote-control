"""Remote power actions from the phone (#50): lock, sign out, sleep, restart.

Windows first. Other systems answer POWER_NOT_SUPPORTED.
"""
from __future__ import annotations

import sys

# Actions (T_POWER payload byte).
POWER_LOCK = 1
POWER_SIGNOUT = 2
POWER_SLEEP = 3
POWER_RESTART = 4
POWER_ACTIONS = (POWER_LOCK, POWER_SIGNOUT, POWER_SLEEP, POWER_RESTART)

# Status (T_POWER_RESULT second byte).
POWER_OK = 0
POWER_NOT_SUPPORTED = 1
POWER_FAILED = 2


def _windows_action(action: int) -> bool:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    # BOOL LockWorkStation();
    user32.LockWorkStation.argtypes = []
    user32.LockWorkStation.restype = wintypes.BOOL
    # BOOL ExitWindowsEx(UINT uFlags, DWORD dwReason);
    user32.ExitWindowsEx.argtypes = [wintypes.UINT, wintypes.DWORD]
    user32.ExitWindowsEx.restype = wintypes.BOOL

    if action == POWER_LOCK:
        return bool(user32.LockWorkStation())
    if action == POWER_SIGNOUT:
        # EWX_LOGOFF = 0
        return bool(user32.ExitWindowsEx(0, 0))
    if action == POWER_SLEEP:
        # BOOLEAN SetSuspendState(BOOLEAN, BOOLEAN, BOOLEAN);
        # SetSuspendState(Hibernate=0, ForceCritical=1, DisableWakeEvent=0)
        powrprof = ctypes.WinDLL("powrprof", use_last_error=True)
        powrprof.SetSuspendState.argtypes = [wintypes.BOOLEAN, wintypes.BOOLEAN, wintypes.BOOLEAN]
        powrprof.SetSuspendState.restype = wintypes.BOOLEAN
        return bool(powrprof.SetSuspendState(0, 1, 0))
    if action == POWER_RESTART:
        # EWX_REBOOT | EWX_FORCEIFHUNG; needs SeShutdownPrivilege.
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        TOKEN_ADJUST_PRIVILEGES = 0x0020
        TOKEN_QUERY = 0x0008
        SE_PRIVILEGE_ENABLED = 0x00000002

        class LUID(ctypes.Structure):
            _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]

        class LUID_AND_ATTRIBUTES(ctypes.Structure):
            _fields_ = [("Luid", LUID), ("Attributes", wintypes.DWORD)]

        class TOKEN_PRIVILEGES(ctypes.Structure):
            _fields_ = [("PrivilegeCount", wintypes.DWORD), ("Privileges", LUID_AND_ATTRIBUTES * 1)]

        # HANDLE GetCurrentProcess();
        kernel32.GetCurrentProcess.argtypes = []
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        # BOOL CloseHandle(HANDLE hObject);
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        # BOOL OpenProcessToken(HANDLE, DWORD, PHANDLE);
        advapi32.OpenProcessToken.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE),
        ]
        advapi32.OpenProcessToken.restype = wintypes.BOOL
        # BOOL LookupPrivilegeValueW(LPCWSTR, LPCWSTR, PLUID);
        advapi32.LookupPrivilegeValueW.argtypes = [
            wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.POINTER(LUID),
        ]
        advapi32.LookupPrivilegeValueW.restype = wintypes.BOOL
        # BOOL AdjustTokenPrivileges(HANDLE, BOOL, PTOKEN_PRIVILEGES, DWORD,
        #                            PTOKEN_PRIVILEGES, PDWORD);
        advapi32.AdjustTokenPrivileges.argtypes = [
            wintypes.HANDLE, wintypes.BOOL, ctypes.POINTER(TOKEN_PRIVILEGES),
            wintypes.DWORD, ctypes.POINTER(TOKEN_PRIVILEGES), ctypes.POINTER(wintypes.DWORD),
        ]
        advapi32.AdjustTokenPrivileges.restype = wintypes.BOOL

        token = wintypes.HANDLE()
        if advapi32.OpenProcessToken(
            kernel32.GetCurrentProcess(), TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY,
            ctypes.byref(token),
        ):
            luid = LUID()
            if advapi32.LookupPrivilegeValueW(None, "SeShutdownPrivilege", ctypes.byref(luid)):
                tp = TOKEN_PRIVILEGES()
                tp.PrivilegeCount = 1
                tp.Privileges[0].Luid = luid
                tp.Privileges[0].Attributes = SE_PRIVILEGE_ENABLED
                advapi32.AdjustTokenPrivileges(token, False, ctypes.byref(tp), 0, None, None)
            kernel32.CloseHandle(token)
        return bool(user32.ExitWindowsEx(0x00000002 | 0x00000200, 0))
    return False


def run_power(action: int) -> int:
    """Run one power action. Returns a POWER_* status byte."""
    if action not in POWER_ACTIONS:
        return POWER_FAILED
    if sys.platform != "win32":
        return POWER_NOT_SUPPORTED
    try:
        ok = _windows_action(action)
    except Exception:
        return POWER_FAILED
    return POWER_OK if ok else POWER_FAILED
