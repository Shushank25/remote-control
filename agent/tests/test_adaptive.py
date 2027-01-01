"""Adaptive bitrate: step logic and a lossy-link integration check."""
from __future__ import annotations

import time

from remotecontrol.adaptive import QUALITY_STEPS, AdaptiveBitrate
from remotecontrol.client import PhoneClient

from .helpers import LossyProxy, make_host


def test_steps_match_quality_presets():
    assert QUALITY_STEPS == ((20, 1_500_000), (30, 2_500_000), (60, 8_000_000))


def test_high_loss_steps_down_one_step_and_respects_cooldown():
    ctrl = AdaptiveBitrate(start_step=2)
    assert ctrl.sample(0.0) is None
    # Window 1 (2 s): 20% loss -> one step down from High to Medium.
    assert ctrl.sample(2.0, 80, 20, 20.0) == (30, 2_500_000)
    # Still bad inside the 6 s cooldown -> no second change.
    assert ctrl.sample(4.0, 50, 50, 20.0) is None
    assert ctrl.sample(5.9, 50, 50, 20.0) is None
    # After the cooldown the next bad window steps down again, to Low.
    assert ctrl.sample(8.0, 50, 50, 20.0) == (20, 1_500_000)
    # At the lowest step it stays there.
    assert ctrl.sample(16.0, 50, 50, 20.0) is None
    assert ctrl.step == 0


def test_high_rtt_steps_down_without_loss():
    ctrl = AdaptiveBitrate(start_step=2)
    ctrl.sample(0.0)
    assert ctrl.sample(2.0, 120, 0, 250.0) == (30, 2_500_000)
    assert ctrl.step == 1


def test_good_link_steps_up_one_step_after_cooldown():
    ctrl = AdaptiveBitrate(start_step=0)
    ctrl.sample(0.0)
    assert ctrl.sample(2.0, 100, 0, 30.0) == (30, 2_500_000)
    # Cooldown blocks a quick second move.
    assert ctrl.sample(4.0, 100, 0, 30.0) is None
    assert ctrl.sample(8.0, 100, 0, 30.0) == (60, 8_000_000)
    # Already at the highest step: no change.
    assert ctrl.sample(16.0, 100, 0, 30.0) is None
    assert ctrl.step == 2


def test_average_link_holds_the_step():
    ctrl = AdaptiveBitrate(start_step=2)
    ctrl.sample(0.0)
    # 4% loss and 120 ms RTT: above the "good" line, below the "bad" line.
    assert ctrl.sample(2.0, 96, 4, 120.0) is None
    assert ctrl.sample(4.0, 96, 4, 120.0) is None
    assert ctrl.step == 2


def test_manual_step_sets_controller_step():
    ctrl = AdaptiveBitrate(start_step=2)
    ctrl.set_step(0)
    assert ctrl.step == 0 and ctrl.quality == (20, 1_500_000)
    ctrl.set_step(99)
    assert ctrl.step == 2


def test_lossy_link_adapts_down_and_tells_host():
    h = make_host(width=320, height=180, fps=60)
    h.start()
    # Every 2nd frame loses a fragment for the whole run: high loss, no recovery.
    proxy = LossyProxy(
        h.address, drop_fragment_index=0, drop_every_nth_frame=2
    ).start()
    # This test checks adaptive quality only, so turn video decode off.
    # The lossy proxy drops reference frames on purpose, and PyAV can crash
    # the whole process (access violation) when it decodes P-frames without
    # their reference frames. The decoder is covered in test_e2e.py.
    c = PhoneClient(
        "127.0.0.1",
        proxy.port,
        h.code,
        h.host_id.hex(),
        adaptive=True,
        decode=False,
    )
    try:
        assert c.connect(3.0)
        start = time.monotonic()
        while time.monotonic() - start < 4.5:
            c.poll(0.01)
        snap = h.stats_snapshot()
        assert c.adaptive is not None and c.adaptive.step < 2, snap
        assert snap["quality_fps"] <= 30, snap
        assert snap["target_bitrate"] <= 2_500_000, snap
    finally:
        c.close()
        proxy.stop()
        h.stop()
