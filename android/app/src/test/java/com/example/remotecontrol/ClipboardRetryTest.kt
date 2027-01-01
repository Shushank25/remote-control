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
    fun clipboardRetriesOnlyOnce() {
        val payload = "phone text".toByteArray(Charsets.UTF_8)
        val retry = ClipboardRetry(payload, firstSentNs = 1_000_000_000L)
        assertEquals(1, retry.attempts)
        assertFalse(retry.retryDue(1_299_999_999L, CLIPBOARD_RETRY_MIN_NS))
        assertTrue(retry.retryDue(1_300_000_000L, CLIPBOARD_RETRY_MIN_NS))

        retry.markRetry(1_300_000_000L)
        assertEquals(2, retry.attempts)
        assertEquals(1_300_000_000L, retry.lastSentNs)
        // After the one retry, no more sends even when the wait passes again.
        assertFalse(retry.retryDue(5_000_000_000L, CLIPBOARD_RETRY_MIN_NS))
        retry.markRetry(5_000_000_000L)
        assertEquals(2, retry.attempts)
        assertEquals(1_300_000_000L, retry.lastSentNs)
        assertEquals("phone text", String(retry.payload, Charsets.UTF_8))
    }
}
