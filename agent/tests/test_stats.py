"""Per-stage percentile stats and the jank cause label (item 2)."""
from collections import deque

from remotecontrol.host import _jank_cause, _stage_summary
from remotecontrol.stats import SampleSet, percentile


def test_summary_has_p50_p90_p99():
    s = SampleSet(list(range(1, 101))).summary()
    assert s["n"] == 100
    assert 49.0 <= s["p50"] <= 51.0
    assert 89.0 <= s["p90"] <= 91.0
    assert 98.0 <= s["p99"] <= 100.0
    assert percentile([1.0, 2.0, 3.0], 0.90) == 2.8


def test_stage_summary_empty_and_values():
    assert _stage_summary(deque()) == {"n": 0}
    values = deque([1.0] * 95 + [40.0] * 5, maxlen=300)
    out = _stage_summary(values)
    assert out["n"] == 100
    assert out["p50"] == 1.0
    assert out["p90"] == 1.0
    assert out["p99"] == 40.0


def test_jank_cause_names_the_slow_stage():
    ok = {"n": 10, "p50": 2.0, "p90": 3.0, "p99": 5.0}
    slow_capture = {"n": 10, "p50": 5.0, "p90": 20.0, "p99": 45.0}
    slow_encode = {"n": 10, "p50": 8.0, "p90": 20.0, "p99": 50.0}
    assert _jank_cause(ok, ok, 60) == "none"
    assert _jank_cause(slow_capture, ok, 60) == "capture"
    assert _jank_cause(ok, slow_encode, 60) == "encode"
    # The worse of the two stages wins.
    assert _jank_cause(slow_capture, slow_encode, 60) == "encode"
    assert _jank_cause({"n": 0}, {"n": 0}, 60) == "none"


def test_stats_snapshot_has_stage_percentiles():
    from remotecontrol.host import Host, HostConfig

    h = Host(HostConfig(port=0, width=64, height=48, fps=30))
    snap = h.stats_snapshot()
    assert snap["capture_stats"] == {"n": 0}
    assert snap["encode_stats"] == {"n": 0}
    assert snap["jank_cause"] == "none"
    with h.stats_lock:
        h.capture_samples.extend([1.0, 2.0, 50.0])
        h.encode_samples.extend([3.0, 4.0, 5.0])
    snap = h.stats_snapshot()
    assert snap["capture_stats"]["n"] == 3
    assert snap["capture_stats"]["p99"] > 40.0
    assert snap["encode_stats"]["n"] == 3
    assert snap["jank_cause"] == "capture"
