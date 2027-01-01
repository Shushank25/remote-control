package com.example.remotecontrol

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** JVM tests for the clipboard retry timer and single retry (#127). */
class ClipboardRetryTest {
    @Test
    fun retryTimerIs300MsWhenPingIsUnknownOrLow() {
        assertEquals(300_000_000L, clipboardRetryNs(Double.NaN))
        assertEquals(300_000_000L, clipboardRetryNs(0.0))
        assertEquals(300_000_000L, clipboardRetryNs(12.0))
        assertEquals(300_000_000L, clipboardRetryNs(300.0))
    }

    @Test
    fun retryTimerFollowsTheMeasuredRttAbove300Ms() {
        // Mobile data: RTT 450 ms -> retry after 450 ms, not 300 ms.
        assertEquals(450_000_000L, clipboardRetryNs(450.0))
        assertEquals(1_000_000_000L, clipboardRetryNs(1000.0))
        assertTrue(clipboardRetryNs(400.0) > CLIPBOARD_RETRY_MIN_NS)
    }

    @Test
    fun clipboardRetryIsDueOnlyAfterTheDelay() {
        val payload = "phone text".toByteArray(Charsets.UTF_8)
        val retry = ClipboardRetry(payload, sentNs = 1_000_000_000L)
        assertFalse(retry.retryDue(1_299_999_999L, CLIPBOARD_RETRY_MIN_NS))
        assertTrue(retry.retryDue(1_300_000_000L, CLIPBOARD_RETRY_MIN_NS))
        assertEquals("phone text", String(retry.payload, Charsets.UTF_8))
    }
}
