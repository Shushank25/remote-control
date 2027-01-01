package com.example.remotecontrol

/** One quality preset: fps and bitrate in bits per second. */
data class QualityStep(val fps: Int, val bitrateBps: Int)

/** The phone quality presets, low to high. Mirrors QUALITY_STEPS in adaptive.py. */
val QUALITY_STEPS = arrayOf(
    QualityStep(20, 1_500_000),
    QualityStep(30, 2_500_000),
    QualityStep(60, 8_000_000),
)

/**
 * Adaptive bitrate step logic: one step down when frame loss or ping RTT is
 * high, one step up when the link is good again, with a cooldown between
 * changes so the stream does not flip between steps.
 *
 * Pure Kotlin (no Android imports) so it can be unit tested on the JVM.
 * Mirrors AdaptiveBitrate in agent/remotecontrol/adaptive.py.
 */
class AdaptiveBitrate(
    startStep: Int = QUALITY_STEPS.lastIndex,
    private val windowNs: Long = 2_000_000_000L,
    private val cooldownNs: Long = 6_000_000_000L,
    private val downLoss: Double = 0.08,
    private val downRttMs: Double = 180.0,
    private val upLoss: Double = 0.01,
    private val upRttMs: Double = 80.0,
) {
    var step: Int = startStep.coerceIn(0, QUALITY_STEPS.lastIndex)
        private set

    val quality: QualityStep
        get() = QUALITY_STEPS[step]

    private var windowStarted = false
    private var windowStartNs = 0L
    private var lastChangeNs = 0L
    private var changed = false
    private var received = 0
    private var lost = 0
    private var rttMs = Double.NaN

    /**
     * Add measurements (frames received, frames lost, last ping RTT).
     * Returns the new quality when the step changed, else null.
     */
    @Synchronized
    fun sample(nowNs: Long, receivedFrames: Int, lostFrames: Int, pingMs: Double): QualityStep? {
        received += maxOf(0, receivedFrames)
        lost += maxOf(0, lostFrames)
        if (!pingMs.isNaN()) rttMs = pingMs
        if (!windowStarted) {
            windowStarted = true
            windowStartNs = nowNs
            return null
        }
        if (nowNs - windowStartNs < windowNs) return null
        val total = received + lost
        val loss = if (total > 0) lost.toDouble() / total else 0.0
        val rtt = rttMs
        windowStartNs = nowNs
        received = 0
        lost = 0
        rttMs = Double.NaN
        val bad = loss >= downLoss || (!rtt.isNaN() && rtt >= downRttMs)
        val good = loss <= upLoss && (rtt.isNaN() || rtt <= upRttMs)
        if (changed && nowNs - lastChangeNs < cooldownNs) return null
        val next = when {
            bad && step > 0 -> step - 1
            good && step < QUALITY_STEPS.lastIndex -> step + 1
            else -> return null
        }
        step = next
        lastChangeNs = nowNs
        changed = true
        return QUALITY_STEPS[step]
    }

    /** Jump to a step picked by the user; resets the cooldown and window. */
    @Synchronized
    fun setManual(stepIndex: Int, nowNs: Long) {
        step = stepIndex.coerceIn(0, QUALITY_STEPS.lastIndex)
        lastChangeNs = nowNs
        changed = true
        windowStartNs = nowNs
        windowStarted = true
        received = 0
        lost = 0
        rttMs = Double.NaN
    }
}
