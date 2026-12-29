"""Smoke test: start the host command line and stream frames over loopback."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from remotecontrol.client import PhoneClient


@pytest.mark.real_kdf
def test_host_cli_streams_frames_to_loopback_client():
    # The host runs in a child process with the real PBKDF2 rounds. Keep the
    # real rounds here too, so both sides derive the same key.
    agent_dir = Path(__file__).resolve().parents[1]
    proc = subprocess.Popen(
        [
            sys.executable, "-u", "-m", "remotecontrol", "host",
            "--bind", "127.0.0.1", "--port", "0",
            "--width", "320", "--height", "180", "--fps", "15",
            "--capture", "synthetic", "--injector", "recording",
            "--encoder", "libx264", "--code", "smoketest",
            "--no-keep-awake", "--no-tray", "--no-lan-beacon",
            "--no-helper", "--no-update-check", "--duration", "20",
        ],
        cwd=str(agent_dir),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    client = None
    try:
        pairing = None
        lines = []
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            line = proc.stdout.readline()
            if not line:
                break
            lines.append(line)
            if "PAIRING " in line:
                pairing = json.loads(line.split("PAIRING ", 1)[1])
                break
        assert pairing is not None, "host did not print pairing info:\n" + "".join(lines)

        _, _, port = pairing["address"].rpartition(":")
        client = PhoneClient(
            "127.0.0.1", int(port), pairing["code"], pairing["host_id"], decode=False
        )
        assert client.connect(3.0) is True
        stats = client.run(duration_s=3.0, send_inputs=False)
        assert stats.keyframes_received >= 1
        assert stats.frames_received >= 20, (
            f"only {stats.frames_received} frames arrived in 3 s"
        )
    finally:
        if client is not None:
            client.close()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
