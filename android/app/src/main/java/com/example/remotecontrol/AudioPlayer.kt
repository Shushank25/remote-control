package com.example.remotecontrol

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import android.media.MediaCodec
import android.media.MediaCodecList
import android.media.MediaFormat
import android.util.Log
import java.nio.ByteBuffer

/** True when this phone has a platform Opus decoder (MediaCodec "audio/opus"). */
fun opusDecoderAvailable(): Boolean {
    return try {
        val list = MediaCodecList(MediaCodecList.REGULAR_CODECS)
        list.codecInfos.any { info ->
            !info.isEncoder && info.supportedTypes.any {
                it.equals(MediaFormat.MIMETYPE_AUDIO_OPUS, ignoreCase = true)
            }
        }
    } catch (_: Exception) {
        false
    }
}

/**
 * Decode Opus packets with the platform MediaCodec "audio/opus" decoder and
 * play them with AudioTrack in streaming, low-latency mode (#137).
 * Uses [AudioJitterBuffer]: waits for 3 frames before play, keeps at most 5
 * frames and drops old or duplicate sequence numbers.
 * No new library. Runs its own thread, never the receiver thread.
 */
class AudioPlayer(
    private val onError: (Int) -> Unit,
) {
    private val lock = Object()
    private val buffer = AudioJitterBuffer()

    @Volatile
    private var running = false

    @Volatile
    private var clockOffsetNs = Long.MIN_VALUE

    private var thread: Thread? = null

    @Synchronized
    fun start() {
        if (running) return
        running = true
        thread = Thread({ playLoop() }, "rc-audio").also { it.start() }
    }

    /** Add one frame to the jitter buffer. Late, old and duplicate frames are dropped. */
    fun enqueue(frame: AudioFrame, offsetNs: Long, nowNs: Long) {
        if (!running) return
        clockOffsetNs = offsetNs
        if (audioFrameLate(frame.hostNs, offsetNs, nowNs)) return
        synchronized(lock) {
            if (buffer.add(frame.seq, frame.hostNs, frame.flags, frame.opus)) {
                lock.notifyAll()
            }
        }
    }

    @Synchronized
    fun stop() {
        running = false
        synchronized(lock) {
            buffer.clear()
            lock.notifyAll()
        }
        thread?.interrupt()
        thread = null
    }

    /** Next frame to play. Waits while the buffer has fewer than 3 frames. */
    private fun nextFrame(): AudioFrame? {
        synchronized(lock) {
            while (running) {
                val frame = buffer.popReady()
                if (frame != null) return frame
                try {
                    lock.wait(100)
                } catch (_: InterruptedException) {
                    return null
                }
            }
        }
        return null
    }

    private fun playLoop() {
        var codec: MediaCodec? = null
        var track: AudioTrack? = null
        try {
            val format = MediaFormat.createAudioFormat(
                MediaFormat.MIMETYPE_AUDIO_OPUS, AUDIO_SAMPLE_RATE, 2
            )
            // Some platform Opus decoders (OMX.google.opus.decoder) need the
            // OpusHead identification header in csd-0, plus csd-1 codec delay
            // (pre-skip) and csd-2 seek pre-roll in nanoseconds.
            format.setByteBuffer("csd-0", ByteBuffer.wrap(opusHead()))
            format.setByteBuffer("csd-1", ByteBuffer.wrap(longLe(AUDIO_PRE_SKIP_NS)))
            format.setByteBuffer("csd-2", ByteBuffer.wrap(longLe(AUDIO_SEEK_PRE_ROLL_NS)))
            val decoder = MediaCodec.createDecoderByType(MediaFormat.MIMETYPE_AUDIO_OPUS)
            codec = decoder
            decoder.configure(format, null, null, 0)
            decoder.start()
            val audioTrack = buildTrack()
            track = audioTrack
            audioTrack.play()
            Log.i("AudioPlayer", "audio player started")
            val info = MediaCodec.BufferInfo()
            while (running) {
                val frame = nextFrame() ?: continue
                val offset = clockOffsetNs
                if (offset != Long.MIN_VALUE &&
                    audioFrameLate(frame.hostNs, offset, System.nanoTime())
                ) {
                    continue
                }
                val inIndex = decoder.dequeueInputBuffer(10_000)
                if (inIndex >= 0) {
                    val input = decoder.getInputBuffer(inIndex)
                    if (input != null) {
                        input.clear()
                        input.put(frame.opus)
                        decoder.queueInputBuffer(
                            inIndex, 0, frame.opus.size, frame.hostNs / 1000, 0
                        )
                    }
                }
                drain(decoder, audioTrack, info)
            }
        } catch (e: Exception) {
            Log.e("AudioPlayer", "audio player failed: ${e.javaClass.simpleName}: ${e.message}")
            if (running) onError(AUDIO_REASON_NO_CODEC)
        } finally {
            running = false
            synchronized(lock) {
                buffer.clear()
            }
            try {
                track?.stop()
            } catch (_: Exception) {
            }
            try {
                track?.release()
            } catch (_: Exception) {
            }
            try {
                codec?.stop()
            } catch (_: Exception) {
            }
            try {
                codec?.release()
            } catch (_: Exception) {
            }
        }
    }

    private fun drain(codec: MediaCodec, track: AudioTrack, info: MediaCodec.BufferInfo) {
        while (running) {
            val outIndex = codec.dequeueOutputBuffer(info, 0)
            if (outIndex == MediaCodec.INFO_TRY_AGAIN_LATER) return
            if (outIndex == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) continue
            if (outIndex < 0) continue
            val out = codec.getOutputBuffer(outIndex)
            val isConfig = info.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG != 0
            if (out != null && info.size > 0 && !isConfig) {
                out.position(info.offset)
                out.limit(info.offset + info.size)
                val pcm = ByteArray(info.size)
                out.get(pcm)
                if (track.playState == AudioTrack.PLAYSTATE_PLAYING) {
                    track.write(pcm, 0, pcm.size, AudioTrack.WRITE_BLOCKING)
                }
            }
            codec.releaseOutputBuffer(outIndex, false)
            if (info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM != 0) return
        }
    }

    /** 64-bit little-endian value for csd-1 and csd-2. */
    private fun longLe(value: Long): ByteArray {
        val b = ByteArray(8)
        for (i in 0 until 8) b[i] = ((value ushr (8 * i)) and 0xFF).toByte()
        return b
    }

    /** OpusHead for 48 kHz stereo (RFC 7845), 19 bytes, mapping family 0. */
    private fun opusHead(): ByteArray {
        val head = ByteArray(19)
        "OpusHead".toByteArray(Charsets.US_ASCII).copyInto(head, 0)
        head[8] = 1 // version
        head[9] = 2 // channel count
        head[10] = 0x38.toByte() // pre-skip 312 samples (little-endian)
        head[11] = 0x01
        head[12] = 0x80.toByte() // input sample rate 48000 (little-endian)
        head[13] = 0xBB.toByte()
        head[18] = 0 // channel mapping family
        return head
    }

    private fun buildTrack(): AudioTrack {
        val minBuf = AudioTrack.getMinBufferSize(
            AUDIO_SAMPLE_RATE,
            AudioFormat.CHANNEL_OUT_STEREO,
            AudioFormat.ENCODING_PCM_16BIT,
        )
        val bufBytes = maxOf(minBuf, AUDIO_FRAME_BYTES * AUDIO_MAX_BUFFER_FRAMES)
        return AudioTrack.Builder()
            .setAudioAttributes(
                AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_MEDIA)
                    .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC)
                    .build()
            )
            .setAudioFormat(
                AudioFormat.Builder()
                    .setSampleRate(AUDIO_SAMPLE_RATE)
                    .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                    .setChannelMask(AudioFormat.CHANNEL_OUT_STEREO)
                    .build()
            )
            .setBufferSizeInBytes(bufBytes)
            .setTransferMode(AudioTrack.MODE_STREAM)
            .setPerformanceMode(AudioTrack.PERFORMANCE_MODE_LOW_LATENCY)
            .build()
    }
}
