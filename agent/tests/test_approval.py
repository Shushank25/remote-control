"""Pairing approval (#58): a new phone waits for a yes on the laptop."""
from __future__ import annotations

import json
import os
import queue
import socket as _socket
import subprocess
import sys
import threading
import time

import pytest

from remotecontrol.client import PhoneClient
from remotecontrol.crypto import DIR_C2H, DIR_H2C
from remotecontrol.host import Host, HostConfig
from remotecontrol.pairing import (
    add_known_phone,
    read_pairing,
    rotate_code,
    save_pairing,
    set_helper_port,
)
from remotecontrol.protocol import (
    CAP_APPROVAL,
    CAP_FEEDBACK,
    CODEC_H264,
    HEADER_SIZE,
    PHONE_ID_SIZE,
    REJECT_APPROVAL_DENIED,
    T_HELLO,
    T_HELLO_ACK,
    SecureChannel,
    hello_ack_phone_id,
    hello_phone_id,
    pack_hello,
    pack_hello_ack,
    pack_reject_reason,
    parse_reject_reason,
    unpack_hello_ack,
)

from .helpers import wait_until


def test_phone_id_in_hello_and_hello_ack():
    pid = bytes(range(PHONE_ID_SIZE))
    flags = CAP_FEEDBACK | CAP_APPROVAL
    hello = pack_hello(flags, (CODEC_H264,), phone_id=pid)
    assert hello_phone_id(hello) == pid
    assert hello_phone_id(pack_hello(flags, (CODEC_H264,))) is None
    assert hello_phone_id(b"\x01") is None  # old phone
    ack = pack_hello_ack(640, 360, 30, (flags, (CODEC_H264,)), phone_id=pid)
    assert hello_ack_phone_id(ack) == pid
    assert unpack_hello_ack(ack)[:3] == (640, 360, 30)
    old_ack = pack_hello_ack(640, 360, 30)
    assert hello_ack_phone_id(old_ack) is None
    # A phone without CAP_APPROVAL gets no id bytes.
    assert hello_ack_phone_id(
        pack_hello_ack(640, 360, 30, (CAP_FEEDBACK, (CODEC_H264,)), phone_id=pid)
    ) is None
    try:
        pack_hello(flags, (CODEC_H264,), phone_id=b"short")
        raise AssertionError("bad phone id length must fail")
    except ValueError:
        pass


def test_approval_denied_reason_byte():
    header = bytes(HEADER_SIZE)
    raw = header + pack_reject_reason(REJECT_APPROVAL_DENIED)
    assert parse_reject_reason(raw) == REJECT_APPROVAL_DENIED


def test_known_phones_saved_and_kept(tmp_path):
    p = tmp_path / "pairing.json"
    info = save_pairing("0011223344556677", "a" * 26, p)
    assert info["phones"] == []
    pid = "aabbccddeeff0011"
    add_known_phone(pid, p)
    assert read_pairing(p)["phones"] == [pid]
    add_known_phone(pid, p)  # no duplicate
    assert read_pairing(p)["phones"] == [pid]
    # Code rotation and helper port changes keep the approved phones.
    assert rotate_code(p)["phones"] == [pid]
    assert set_helper_port(47900, p)["phones"] == [pid]
    assert read_pairing(p)["phones"] == [pid]
    # Bad entries are dropped.
    saved = save_pairing(
        "0011223344556677", "a" * 26, p, phones=["zz", pid, pid.upper()]
    )
    assert saved["phones"] == [pid]
    try:
        add_known_phone("nope", p)
        raise AssertionError("bad phone id must fail")
    except ValueError:
        pass


def _host(path, prompt, timeout=2.0):
    return Host(HostConfig(
        port=0, width=640, height=360, fps=30, bitrate=1_000_000,
        capture="synthetic", injector="recording", verbose=False,
        encoder="libx264", pairing_path=str(path), stop_on_close=False,
        approval_prompt=prompt, approval_timeout=timeout,
    ))


def test_new_phone_approved_then_known_without_prompt(tmp_path):
    p = tmp_path / "pairing.json"
    save_pairing("0011223344556677", "a" * 26, p)
    calls = []

    def prompt(text):
        calls.append(text)
        return True

    h = _host(p, prompt)
    try:
        h.start()
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex())
        try:
            assert c.connect(3.0)
            assert c.connected and c.phone_id is not None
            assert len(c.phone_id) == PHONE_ID_SIZE
            assert len(calls) == 1
            assert "New phone wants to connect" in calls[0]
            assert "Approve? [y/N]" in calls[0]
            assert read_pairing(p)["phones"] == [c.phone_id.hex()]
            c.close()
            assert wait_until(lambda: h.client_addr is None, 2.0)

            # The same phone id connects again with no prompt.
            c2 = PhoneClient(
                "127.0.0.1", h.address[1], h.code, h.host_id.hex(),
                phone_id_hex=c.phone_id.hex(),
            )
            try:
                assert c2.connect(3.0)
                assert c2.phone_id == c.phone_id
                assert len(calls) == 1
            finally:
                c2.close()
        finally:
            c.close()
    finally:
        h.stop()

    # A restarted host reads the known phone id from the file.
    h2 = _host(p, prompt)
    try:
        assert c.phone_id.hex() in h2.known_phones
        h2.start()
        c3 = PhoneClient(
            "127.0.0.1", h2.address[1], h2.code, h2.host_id.hex(),
            phone_id_hex=c.phone_id.hex(),
        )
        try:
            assert c3.connect(3.0)
            assert len(calls) == 1
        finally:
            c3.close()
    finally:
        h2.stop()


def test_new_phone_rejected_gets_reject_and_no_id(tmp_path):
    p = tmp_path / "pairing.json"
    save_pairing("0011223344556677", "a" * 26, p)
    calls = []

    def prompt(text):
        calls.append(text)
        return False

    h = _host(p, prompt)
    try:
        h.start()
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex())
        try:
            assert c.connect(3.0) is False
            assert c.rejected and not c.connected
            assert c.reject_reason == REJECT_APPROVAL_DENIED
            assert c.phone_id is None
            assert len(calls) == 1
            assert read_pairing(p)["phones"] == []
        finally:
            c.close()
    finally:
        h.stop()


def test_new_phone_timeout_is_rejected(tmp_path):
    p = tmp_path / "pairing.json"
    save_pairing("0011223344556677", "a" * 26, p)
    release = threading.Event()

    def prompt(text):
        release.wait(2.0)
        return True

    h = _host(p, prompt, timeout=0.3)
    try:
        h.start()
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex())
        try:
            started = time.monotonic()
            assert c.connect(3.0) is False
            assert time.monotonic() - started < 2.0, "timeout answer came too late"
            assert c.rejected and not c.connected
            assert c.reject_reason == REJECT_APPROVAL_DENIED
            assert c.phone_id is None
            assert read_pairing(p)["phones"] == []
        finally:
            c.close()
    finally:
        release.set()
        h.stop()


@pytest.mark.real_kdf
def test_host_cli_console_prompt_approves_new_phone(tmp_path):
    p = tmp_path / "pairing.json"
    save_pairing("0011223344556677", "a" * 26, p)
    agent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ, RC_PAIRING_FILE=str(p))
    proc = subprocess.Popen(
        [
            sys.executable, "-m", "remotecontrol", "host",
            "--bind", "127.0.0.1", "--port", "0",
            "--width", "160", "--height", "120", "--fps", "10",
            "--capture", "synthetic", "--injector", "recording",
            "--encoder", "libx264", "--no-keep-awake", "--no-tray",
            "--no-lan-beacon", "--no-helper", "--no-update-check",
            "--duration", "20",
        ],
        cwd=agent_dir,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    lines: queue.Queue = queue.Queue()

    def _read() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            lines.put(line)

    threading.Thread(target=_read, daemon=True).start()
    seen = []

    def _wait_for(needle, timeout=15.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                line = lines.get(timeout=0.2)
            except queue.Empty:
                continue
            seen.append(line)
            if needle in line:
                return line
        raise AssertionError(f"missing host output {needle!r}:\n" + "".join(seen))

    c = None
    try:
        pairing_line = _wait_for("PAIRING ")
        info = json.loads(pairing_line.split("PAIRING ", 1)[1])
        host_ip, _, port_text = info["address"].rpartition(":")
        c = PhoneClient(
            host_ip.strip("[]"), int(port_text), info["code"], info["host_id"],
            decode=False,
        )
        result = []

        def _connect() -> None:
            try:
                result.append(c.connect(6.0))
            except Exception as exc:
                result.append(exc)

        t = threading.Thread(target=_connect, daemon=True)
        t.start()
        prompt = _wait_for("Approve? [y/N]")
        assert "New phone wants to connect" in prompt
        assert "127.0.0.1" in prompt
        assert proc.stdin is not None
        proc.stdin.write("y\n")
        proc.stdin.flush()
        t.join(10.0)
        assert result == [True], result
        assert c.connected and c.phone_id is not None
        assert read_pairing(p)["phones"] == [c.phone_id.hex()]
    finally:
        if c is not None:
            c.close()
        try:
            if proc.stdin is not None:
                proc.stdin.close()
        except OSError:
            pass
        proc.terminate()
        try:
            proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5.0)


def test_old_phone_without_approval_cap_can_still_connect(tmp_path):
    p = tmp_path / "pairing.json"
    save_pairing("0011223344556677", "a" * 26, p)
    calls = []
    h = _host(p, lambda text: calls.append(text) or True)
    s = _socket.socket(_socket.AF_INET, _socket.SOCK_DGRAM)
    s.settimeout(2.0)
    try:
        h.start()
        sess = 0x0BADF00D
        c2h = SecureChannel(h.master, sess, DIR_C2H)
        h2c = SecureChannel(h.master, sess, DIR_H2C)
        # Old phone: one-byte HELLO, no capability block, no phone id.
        s.sendto(c2h.seal(T_HELLO, b"\x01"), ("127.0.0.1", h.address[1]))
        data, _ = s.recvfrom(65535)
        pkt, payload = h2c.open(data)
        assert pkt.type == T_HELLO_ACK
        assert len(payload) == 7  # old short ack, no phone id
        assert len(calls) == 1
        assert h.client_addr is not None
    finally:
        s.close()
        h.stop()
