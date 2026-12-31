"""Client-side adaptive bitrate.

The phone watches video frame loss and ping RTT. When the link is bad it
asks the host for one quality step lower; when the link is good again it
asks for one step higher. There is a cool-down between changes so the
stream does not flip between steps.

The steps are the same as the phone quality presets:
    Low    (20 fps, 1.5 Mbps)
    Medium (30 fps, 2.5 Mbps)
    High   (60 fps, 8.0 Mbps)

The request goes to the host as T_QUALITY (see docs/PROTOCOL.md).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

# (fps, bitrate bits/s): low, medium, high.
QUALITY_STEPS: Tuple[Tuple[int, int], ...] = (
    (20, 1_500_000),
    (30, 2_500_000),
    (60, 8_000_000),
)


@dataclass
class AdaptiveConfig:
    """Thresholds for one step up or down. Times are in seconds."""

    window_s: float = 2.0
    cooldown_s: float = 6.0
    down_loss: float = 0.08
    down_rtt_ms: float = 180.0
    up_loss: float = 0.01
    up_rtt_ms: float = 80.0
    min_step: int = 0
    max_step: int = len(QUALITY_STEPS) - 1


class AdaptiveBitrate:
    """Step controller. Add measurements; it returns a new quality on a change."""

    def __init__(self, start_step: int = len(QUALITY_STEPS) - 1,
                 cfg: Optional[AdaptiveConfig] = None):
        self.cfg = cfg or AdaptiveConfig()
        self.step = max(self.cfg.min_step, min(start_step, self.cfg.max_step))
        self._window_start_s: Optional[float] = None
        self._last_change_s: Optional[float] = None
        self._received = 0
        self._lost = 0
        self._rtt_ms: Optional[float] = None

    @property
    def quality(self) -> Tuple[int, int]:
        return QUALITY_STEPS[self.step]

    def sample(
        self,
        now_s: float,
        received: int = 0,
        lost: int = 0,
        rtt_ms: Optional[float] = None,
    ) -> Optional[Tuple[int, int]]:
        """Add measurements. Return the new (fps, bitrate) if the step changed.

        One call per poll is fine: the controller sums the counts until the
        window (2 s) is over, then makes at most one step change.
        """
        self._received += max(0, int(received))
        self._lost += max(0, int(lost))
        if rtt_ms is not None:
            self._rtt_ms = float(rtt_ms)
        if self._window_start_s is None:
            self._window_start_s = now_s
            return None
        if now_s - self._window_start_s < self.cfg.window_s:
            return None
        total = self._received + self._lost
        loss = (self._lost / total) if total > 0 else 0.0
        rtt = self._rtt_ms
        self._window_start_s = now_s
        self._received = 0
        self._lost = 0
        self._rtt_ms = None

        bad = loss >= self.cfg.down_loss or (
            rtt is not None and rtt >= self.cfg.down_rtt_ms
        )
        good = loss <= self.cfg.up_loss and (
            rtt is None or rtt <= self.cfg.up_rtt_ms
        )
        if (
            self._last_change_s is not None
            and now_s - self._last_change_s < self.cfg.cooldown_s
        ):
            return None
        if bad and self.step > self.cfg.min_step:
            self.step -= 1
        elif good and self.step < self.cfg.max_step:
            self.step += 1
        else:
            return None
        self._last_change_s = now_s
        return self.quality

    def set_step(self, step: int) -> None:
        """Jump to a step chosen by the user (manual quality preset)."""
        self.step = max(self.cfg.min_step, min(step, self.cfg.max_step))
