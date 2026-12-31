package com.example.remotecontrol

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import android.media.MediaCodec
import android.media.MediaCodecList
import android.media.MediaFormat
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.TimeUnit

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
 * No new library. Runs its own thread, never the receiver thread.
 */
class AudioPlayer(
    private val onError: (Int) -> Unit,
) {
    // About 0.5 s of audio. A slow link drops old frames, not new ones.
    private val queue = ArrayBlockingQueue<AudioFrame>(25)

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

    /** Queue one frame. Late frames are dropped using the PING clock offset. */
    fun enqueue(frame: AudioFrame, offsetNs: Long, nowNs: Long) {
        if (!running) return
        clockOffsetNs = offsetNs
        if (audioFrameLate(frame.hostNs, offsetNs, nowNs)) return
        if (!queue.offer(frame)) {
            queue.poll()
            queue.offer(frame)
        }
    }

    @Synchronized
    fun stop() {
        running = false
        thread?.interrupt()
        thread = null
        queue.clear()
    }

    private fun playLoop() {
        var codec: MediaCodec? = null
        var track: AudioTrack? = null
        try {
            val format = MediaFormat.createAudioFormat(
                MediaFormat.MIMETYPE_AUDIO_OPUS, AUDIO_SAMPLE_RATE, 2
            )
            val decoder = MediaCodec.createDecoderByType(MediaFormat.MIMETYPE_AUDIO_OPUS)
            codec = decoder
            decoder.configure(format, null, null, 0)
            decoder.start()
            val audioTrack = buildTrack()
            track = audioTrack
            audioTrack.play()
            val info = MediaCodec.BufferInfo()
            while (running) {
                val frame = try {
                    queue.poll(100, TimeUnit.MILLISECONDS)
                } catch (_: InterruptedException) {
                    break
                } ?: continue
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
        } catch (_: Exception) {
            if (running) onError(AUDIO_REASON_NO_CODEC)
        } finally {
            running = false
            queue.clear()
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
            if (out != null && info.size > 0) {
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
