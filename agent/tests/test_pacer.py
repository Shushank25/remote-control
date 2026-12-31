"""Item 10: video pacer spreads one frame's datagrams over a short window."""
from __future__ import annotations

from remotecontrol.pacer import PACE_BUDGET, PACE_MIN_S, pace_plan, send_paced


def test_pace_plan_bad_inputs_send_at_once():
    assert pace_plan(1, 60) == (1, 0.0)
    assert pace_plan(0, 60) == (1, 0.0)
    assert pace_plan(20, 0) == (20, 0.0)
    assert pace_plan(20, -5) == (20, 0.0)
    assert pace_plan(20, 1000) == (20, 0.0)


def test_pace_plan_spreads_a_frame_within_budget():
    # 4 datagrams at 30 fps: gap = PACE_BUDGET / (30 * 3) = 2.78 ms.
    batch, wait_s = pace_plan(4, 30)
    assert batch == 1
    assert abs(wait_s - PACE_BUDGET / (30 * 3)) < 1e-9
    # 14 datagrams at 60 fps: gap is below the timer step, so small batches
    # wait PACE_MIN_S each.
    batch, wait_s = pace_plan(14, 60)
    assert batch > 1
    assert wait_s == PACE_MIN_S
    assert PACE_BUDGET / (60 * 13) < PACE_MIN_S


def test_send_paced_waits_between_batches_only():
    sent = []
    waits = []
    send_paced(sent.append, [b"a", b"b", b"c", b"d"], 2, 0.001, waits.append)
    assert sent == [b"a", b"b", b"c", b"d"]
    assert waits == [0.001]  # after the 2nd datagram, not after the last
    sent.clear()
    waits.clear()
    send_paced(sent.append, [b"a", b"b", b"c"], 1, 0.0, waits.append)
    assert sent == [b"a", b"b", b"c"]
    assert waits == []
