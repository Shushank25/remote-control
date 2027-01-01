"""Small video pacer: spread one frame's datagrams over a short window.

A frame can be many UDP datagrams sent in one loop. On a slow Wi-Fi link that
burst fills the router queue and adds delay to every fragment. The pacer waits
a little between datagrams of one frame, so the frame goes out over at most
PACE_BUDGET of one frame period.

OS timer steps are coarse (about 1 ms), so when the gap between datagrams is
below PACE_MIN_S the pacer sends small batches and waits once per batch.
"""
from __future__ import annotations

import time
from typing import Callable, Sequence, Tuple

# Share of one frame period used to spread a frame's datagrams. Kept small
# so the last fragment is not late.
PACE_BUDGET = 0.25
# No wait below this: OS timer steps make shorter waits useless.
PACE_MIN_S = 0.001


def pace_plan(
    count: int,
    fps: int,
    budget: float = PACE_BUDGET,
    min_wait: float = PACE_MIN_S,
) -> Tuple[int, float]:
    """(datagrams per batch, seconds to wait between batches).

    (count, 0.0) means send the whole frame at once: one datagram, bad fps,
    or the gap is already large enough for one datagram per wait.
    """
    if count <= 1 or fps <= 0 or fps > 240:
        return (max(1, count), 0.0)
    gap = budget / (fps * (count - 1))
    if gap <= 0.0:
        return (count, 0.0)
    if gap >= min_wait:
        return (1, gap)
    batch = int(min_wait / gap + 0.999)
    return (min(count, max(1, batch)), min_wait)


def send_paced(
    send: Callable[[bytes], None],
    datagrams: Sequence[bytes],
    batch: int,
    wait_s: float,
    wait: Callable[[float], object] = time.sleep,
) -> None:
    """Send datagrams in order; wait(wait_s) between batches when paced."""
    if wait_s <= 0.0 or batch <= 1 and wait_s <= 0.0:
        for d in datagrams:
            send(d)
        return
    n = len(datagrams)
    for i, d in enumerate(datagrams):
        send(d)
        if wait_s > 0.0 and (i + 1) % batch == 0 and i + 1 < n:
            wait(wait_s)
