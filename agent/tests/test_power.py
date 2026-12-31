"""Power actions from the phone (#50): lock, sign out, sleep and restart."""
from __future__ import annotations

import time

import pytest

from remotecontrol import power
from remotecontrol.client import PhoneClient
from remotecontrol.host import Host, HostConfig
from remotecontrol.protocol import (
    POWER_FAILED,
    POWER_LOCK,
    POWER_NOT_SUPPORTED,
    POWER_OK,
    POWER_RESTART,
    POWER_SIGNOUT,
    POWER_SLEEP,
    ProtocolError,
    pack_power,
    pack_power_result,
    unpack_power,
    unpack_power_result,
)


def test_power_payload_roundtrip():
    for action in (POWER_LOCK, POWER_SIGNOUT, POWER_SLEEP, POWER_RESTART):
        assert unpack_power(pack_power(action)) == action
        raw = pack_power_result(action, POWER_OK)
        assert unpack_power_result(raw) == (action, POWER_OK)
    with pytest.raises(ValueError):
        pack_power(9)
    with pytest.raises(ProtocolError):
        unpack_power(b"")
    with pytest.raises(ProtocolError):
        unpack_power(bytes([9]))
    with pytest.raises(ProtocolError):
        unpack_power_result(b"\x01")


def test_other_systems_report_not_supported(monkeypatch):
    monkeypatch.setattr(power.sys, "platform", "linux")
    assert power.run_power(POWER_LOCK) == POWER_NOT_SUPPORTED
    assert power.run_power(POWER_RESTART) == POWER_NOT_SUPPORTED
    assert power.run_power(99) == POWER_FAILED


def test_windows_action_failure_is_reported(monkeypatch):
    monkeypatch.setattr(power.sys, "platform", "win32")
    monkeypatch.setattr(power, "_windows_action", lambda action: False)
    assert power.run_power(POWER_SLEEP) == POWER_FAILED

    def boom(action):
        raise OSError("no")

    monkeypatch.setattr(power, "_windows_action", boom)
    assert power.run_power(POWER_LOCK) == POWER_FAILED


def test_phone_command_reaches_the_host(monkeypatch):
    ran = []
    monkeypatch.setattr(
        "remotecontrol.host.run_power",
        lambda action: ran.append(action) or POWER_OK,
    )
    h = Host(HostConfig(
        port=0, capture="synthetic", injector="recording", verbose=False,
        lan_beacon=False,
    ))
    try:
        h.start()
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex(), decode=False)
        assert c.connect(3.0)
        c.send_power(POWER_LOCK)
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and not c.power_results:
            c.poll(0.05)
        assert c.power_results == [(POWER_LOCK, POWER_OK)]
        assert ran == [POWER_LOCK]
        c.close()
    finally:
        h.stop()


def test_lock_on_disconnect_locks_laptop(monkeypatch):
    ran = []
    monkeypatch.setattr(
        "remotecontrol.host.run_power", lambda action: ran.append(action) or POWER_OK
    )
    h = Host(HostConfig(
        port=0, capture="synthetic", injector="recording", verbose=False,
        lan_beacon=False, lock_on_disconnect=True,
    ))
    try:
        h.start()
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex(), decode=False)
        assert c.connect(3.0)
        c.close()
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and not ran:
            time.sleep(0.05)
        assert ran == [POWER_LOCK]
    finally:
        h.stop()


def test_host_reports_failure_status(monkeypatch):
    monkeypatch.setattr(
        "remotecontrol.host.run_power", lambda action: POWER_NOT_SUPPORTED
    )
    h = Host(HostConfig(
        port=0, capture="synthetic", injector="recording", verbose=False,
        lan_beacon=False,
    ))
    try:
        h.start()
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex(), decode=False)
        assert c.connect(3.0)
        c.send_power(POWER_RESTART)
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and not c.power_results:
            c.poll(0.05)
        assert c.power_results == [(POWER_RESTART, POWER_NOT_SUPPORTED)]
        c.close()
    finally:
        h.stop()
