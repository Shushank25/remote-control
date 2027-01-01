package com.example.remotecontrol

import org.junit.Assert.assertEquals
import org.junit.Test

/** JVM tests for the decoder tuning helpers (operating rate and priority). */
class DecoderTuningTest {
    @Test
    fun operatingRateFollowsStreamFpsWithinBounds() {
        assertEquals(30, decoderOperatingRate(30))
        assertEquals(60, decoderOperatingRate(60))
        assertEquals(120, decoderOperatingRate(240))
        assertEquals(15, decoderOperatingRate(5))
    }

    @Test
    fun operatingRateUsesSixtyWhenFpsIsUnset() {
        assertEquals(60, decoderOperatingRate(0))
        assertEquals(60, decoderOperatingRate(-1))
    }

    @Test
    fun priorityIsRealtime() {
        assertEquals(0, DECODER_PRIORITY_REALTIME)
    }
}
