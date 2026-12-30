# Design: Windows service for the host: run at login and across UAC

Status: **design only, not implemented.** No code and no wire change yet.
This document comes from `docs/IDEAS.md` item B5 and issue #29. It is a design note only.
The host process and the wire protocol stay as they are until a later issue implements a
Windows service.

## Summary

Today the host runs as a normal-user process started from the Windows Startup folder. It works
in the user session only. If a user logs out or UAC prompts appear, the host stops running.
A Windows service or scheduled task would let the host start at login and keep running across
UAC prompts, so the phone can connect even before the user fully logs in.

## How the host runs today

- The host is a Python process (`python -m remotecontrol host`).
- A VBScript shortcut in the Windows Startup folder runs `wscript.exe scripts/host_hidden.vbs`
  at login, which starts the host.
- The wake helper (optional) also starts at login on UDP 47822.
- Both the host and helper run in the user's session only.
- UAC prompts elevate only the specific app that triggers them; a service running as
  `LocalSystem` could elevate more broadly, but that changes the security model.

## Service vs scheduled task

| Aspect                | Windows Service                          | Scheduled Task (at login)                     |
|-----------------------|------------------------------------------|-----------------------------------------------|
| **Starts at login**   | No (starts with system boot)             | Yes (can run at user logon)                   |
| **Runs across UAC**  | Yes, if configured with appropriate      | Yes, runs in the user's session                |
|                       | elevation                               |                                               |
| **Install complexity**| Requires `sc create` + config, admin     | Can use `schtasks` with `/RL LIMITED`,       |
|                       | privileges                               | less privileged                               |
| **Persistence**       | Survives reboots, always running         | Runs once at logon; if it stops, it won't     |
|                       |                                          | restart automatically                         |
| **Best for this use** | Keep host always running in background   | Start host at login, let user interact with    |

**Recommendation:** Use a scheduled task triggered at logon (not a full service), because:
- It avoids the complexity of installing/managing a Windows service.
- It can run in the user session and handle UAC within that session.
- The existing `scripts/setup_windows.ps1` already creates a Startup shortcut; a scheduled
  task can be added alongside it.
- `LocalSystem` service would require changing how capture/input works across sessions;
  running as the logged-in user avoids that.

## Session handling across UAC

- When UAC prompts appear, the host in the user session continues running.
- The phone can connect to the host as long as the host process is alive.
- If the host process is killed or the session ends (user logs out), the phone loses
  the connection.
- A logon-triggered scheduled task keeps the host alive for the duration of the user
  session, including when UAC prompts appear.

**Design note:** The host should check for an existing instance using the instance lock
(pattern already in `agent/remotecontrol/host.py`). If a host is already running, a new
logon attempt should not start a second one.

## Security considerations

- **Service account:** Running as the logged-in user (not `LocalSystem`) avoids needing
  elevated privileges for capture/input. The task runs with the user's token.
- **Elevation:** UAC prompts still appear as normal; the host does not auto-elevate.
  If the host needs elevation for certain features, that is a separate concern.
- **Instance lock:** Only one host per user should run. The existing lock file mechanism
  prevents duplicates.
- **Pairing key protection:** The pairing code in `%LOCALAPPDATA%\RemoteControl\pairing.json`
  must remain owner-only, as it is today.
- **Firewall:** The existing firewall rules in `scripts/setup_windows.ps1` (UDP 47800 host,
  UDP 47822 helper, limited to LocalSubnet + Tailscale ranges) remain valid.

## Design recommendation

1. **Add a scheduled task** triggered at user logon (not a full Windows service).
   - Use `schtasks /Create /TN "RemoteControl host" /TR "wscript.exe ..." /SC LOGON /RL HIGHEST`
   - This runs the host at login with the highest available token, enabling UAC handling.
2. **Update `scripts/setup_windows.ps1`** to optionally add the scheduled task (and remove
   the Startup shortcut if desired, or keep both).
3. **No wire protocol changes.** The host+phone protocol stays the same.
4. **Design doc only** for now; actual service/task installation is a later implementation
   issue.

## Out of scope

- Remote install or auto-update of the service/task.
- Non-Windows platforms.
- Running as `LocalSystem` service (would require session-wide capture/input changes).

## References

- `docs/IDEAS.md` item B5
- `scripts/setup_windows.ps1` — existing install steps
- `agent/remotecontrol/host.py` — instance lock pattern
- `AGENTS.md` — workspace rules
