package com.example.remotecontrol

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** JVM tests for the audio playback helpers (#137). No Android framework. */
class AudioSyncTest {
    private fun opus(n: Int) = ByteArray(4) { n.toByte() }

    @Test
    fun clientCapsListAudioOnlyWhenSupported() {
        assertTrue(clientCapsFlags(true) and CAP_AUDIO != 0)
        assertTrue(clientCapsFlags(false) and CAP_AUDIO == 0)
        assertTrue(clientCapsFlags(false) and CAP_FEC != 0)
        assertTrue(clientCapsFlags(false) and CAP_CAPTURE_SIZE != 0)
        assertEquals(CLIENT_CAPS_FLAGS, clientCapsFlags(true))
    }

    @Test
    fun jitterBufferWaitsForPrefill() {
        val b = AudioJitterBuffer()
        assertTrue(b.add(1, 100, AUDIO_FLAG_STEREO, opus(1)))
        assertNull(b.popReady())
        b.add(2, 200, AUDIO_FLAG_STEREO, opus(2))
        assertNull(b.popReady())
        b.add(3, 300, AUDIO_FLAG_STEREO, opus(3))
        val f = b.popReady()
        assertNotNull(f)
        assertEquals(1, f!!.seq)
        assertEquals(2, b.size)
        assertEquals(0, b.dropped)
    }

    @Test
    fun jitterBufferDropsOldAndDuplicateSeq() {
        val b = AudioJitterBuffer()
        for (i in 1..5) assertTrue(b.add(i, i.toLong(), 0, opus(i)))
        assertFalse(b.add(5, 5, 0, opus(5)))
        assertFalse(b.add(4, 4, 0, opus(4)))
        assertEquals(2, b.dropped)
        assertEquals(5, b.size)
        b.clear()
        assertEquals(0, b.size)
    }

    @Test
    fun jitterBufferBoundedToMaxFrames() {
        val b = AudioJitterBuffer()
        for (i in 1..9) b.add(i, i.toLong(), 0, opus(i))
        assertEquals(AUDIO_MAX_BUFFER_FRAMES, b.size)
        assertEquals(4, b.dropped)
        assertEquals(5, b.popReady()!!.seq)
    }

    @Test
    fun clockMapMarksLateAudio() {
        val offset = 1_000_000_000L
        // host_ns maps to client_ns = host_ns - offset.
        assertEquals(10.0, audioAgeMs(offset + 50_000_000L, offset, 60_000_000L), 0.001)
        assertFalse(audioFrameLate(offset + 50_000_000L, offset, 140_000_000L))
        assertTrue(audioFrameLate(offset + 50_000_000L, offset, 151_000_000L))
        // No clock offset yet: the frame is not marked late.
        assertEquals(0.0, audioAgeMs(1, Long.MIN_VALUE, 1), 0.001)
        assertFalse(audioFrameLate(1, Long.MIN_VALUE, 1))
    }
}
