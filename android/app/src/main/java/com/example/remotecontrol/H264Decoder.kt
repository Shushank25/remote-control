package com.example.remotecontrol

import android.media.MediaCodec
import android.media.MediaCodecList
import android.media.MediaFormat
import android.os.Build
import android.os.Bundle
import android.view.Surface

/** MediaCodec MIME types for the two video codecs (plain strings: JVM tests can read them). */
const val MIME_VIDEO_H264 = "video/avc"
const val MIME_VIDEO_HEVC = "video/hevc"

fun videoMime(codec: Int): String =
    if (codec == CODEC_HEVC) MIME_VIDEO_HEVC else MIME_VIDEO_H264

/** Operating rate for MediaFormat.KEY_OPERATING_RATE: stream fps, 15..120 (60 when unset). */
fun decoderOperatingRate(fps: Int): Int =
    if (fps <= 0) 60 else fps.coerceIn(15, 120)

/** MediaCodec priority for a live stream: 0 = realtime. */
const val DECODER_PRIORITY_REALTIME = 0

/** True when this phone has an HEVC decoder. Never throws. */
fun decoderSupportsHevc(): Boolean = try {
    val list = MediaCodecList(MediaCodecList.REGULAR_CODECS)
    list.codecInfos.any { info ->
        !info.isEncoder && info.supportedTypes.any {
            it.equals(MediaFormat.MIMETYPE_VIDEO_HEVC, ignoreCase = true)
        }
    }
} catch (_: Throwable) {
    false
}

/**
 * Hardware H.264 or HEVC decoder that renders straight into a Surface.
 *
 * Low-latency choices:
 *  - KEY_LOW_LATENCY before configure() on API 30+, plus the runtime
 *    parameter key after start (best effort, ignored if unsupported).
 *  - releaseOutputBuffer(index, true): render at once, never hold a frame.
 *  - no app-side frame queue: one access unit in, outputs drained at once.
 *  - SurfaceView (not TextureView) so the frame is not copied by the view.
 */
class H264Decoder(
    private val surface: Surface,
    width: Int,
    height: Int,
    val videoCodec: Int = CODEC_H264,
    private val fps: Int = 0,
) {
    val mime: String = videoMime(videoCodec)
    var codec: MediaCodec = createCodec(width, height)
        private set
    private val info = MediaCodec.BufferInfo()

    private fun createCodec(width: Int, height: Int): MediaCodec {
        val c = MediaCodec.createDecoderByType(mime)
        val fmt = MediaFormat.createVideoFormat(mime, width, height)
        fmt.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, 2 * 1024 * 1024)
        // Realtime priority and the stream frame rate as the operating rate:
        // the decoder then keeps its buffers small and does not buffer ahead.
        fmt.setInteger(MediaFormat.KEY_PRIORITY, DECODER_PRIORITY_REALTIME)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            fmt.setInteger(MediaFormat.KEY_LOW_LATENCY, 1)
            fmt.setInteger(MediaFormat.KEY_OPERATING_RATE, decoderOperatingRate(fps))
        }
        try {
            c.configure(fmt, surface, null, 0)
        } catch (e: Exception) {
            // Some decoders reject KEY_LOW_LATENCY; retry with a plain format.
            try {
                c.reset()
            } catch (_: Exception) {
            }
            val plain = MediaFormat.createVideoFormat(mime, width, height)
            plain.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, 2 * 1024 * 1024)
            plain.setInteger(MediaFormat.KEY_PRIORITY, DECODER_PRIORITY_REALTIME)
            c.configure(plain, surface, null, 0)
        }
        c.start()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            try {
                c.setParameters(Bundle().apply {
                    putInt(MediaCodec.PARAMETER_KEY_LOW_LATENCY, 1)
                })
            } catch (_: Exception) {
                // Optional tune; ignore when the decoder does not support it.
            }
        }
        return c
    }

    /**
     * Feed one complete Annex-B access unit and drain all ready output.
     * Returns true when at least one frame was rendered, false when the frame
     * was queued but not ready. Throws on codec errors (caller recreates).
     */
    @Synchronized
    fun submit(data: ByteArray, ptsUs: Long): Boolean {
        val inIdx = codec.dequeueInputBuffer(20_000)
        if (inIdx < 0) return false
        val ib = codec.getInputBuffer(inIdx) ?: return false
        ib.clear()
        if (ib.capacity() < data.size) return false
        ib.put(data)
        codec.queueInputBuffer(inIdx, 0, data.size, ptsUs, 0)

        var rendered = false
        while (true) {
            val outIdx = codec.dequeueOutputBuffer(info, 0)
            if (outIdx >= 0) {
                // Render immediately; no presentation-time waiting.
                codec.releaseOutputBuffer(outIdx, true)
                rendered = true
            } else if (outIdx == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                continue
            } else {
                break
            }
        }
        return rendered
    }

    @Synchronized
    fun release() {
        try {
            codec.stop()
        } catch (_: Exception) {
        }
        try {
            codec.release()
        } catch (_: Exception) {
        }
    }
}
