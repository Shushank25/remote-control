package com.example.remotecontrol

import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.TreeMap

// Little-endian helpers ------------------------------------------------------

fun putU16(b: ByteArray, off: Int, v: Int) {
    b[off] = (v and 0xFF).toByte()
    b[off + 1] = ((v ushr 8) and 0xFF).toByte()
}

fun putU32(b: ByteArray, off: Int, v: Int) {
    b[off] = (v and 0xFF).toByte()
    b[off + 1] = ((v ushr 8) and 0xFF).toByte()
    b[off + 2] = ((v ushr 16) and 0xFF).toByte()
    b[off + 3] = ((v ushr 24) and 0xFF).toByte()
}

fun putU64(b: ByteArray, off: Int, v: Long) {
    for (i in 0 until 8) b[off + i] = ((v ushr (8 * i)) and 0xFF).toByte()
}

fun u16(b: ByteArray, off: Int): Int =
    (b[off].toInt() and 0xFF) or ((b[off + 1].toInt() and 0xFF) shl 8)

fun u32(b: ByteArray, off: Int): Int =
    (b[off].toInt() and 0xFF) or
        ((b[off + 1].toInt() and 0xFF) shl 8) or
        ((b[off + 2].toInt() and 0xFF) shl 16) or
        ((b[off + 3].toInt() and 0xFF) shl 24)

fun u64(b: ByteArray, off: Int): Long {
    var v = 0L
    for (i in 0 until 8) v = v or ((b[off + i].toLong() and 0xFF) shl (8 * i))
    return v
}

fun hexToBytes(hex: String): ByteArray {
    val clean = hex.trim()
    require(clean.length % 2 == 0) { "hex string must have even length" }
    return ByteArray(clean.length / 2) { i ->
        clean.substring(2 * i, 2 * i + 2).toInt(16).toByte()
    }
}

// Protocol constants ---------------------------------------------------------

const val PROTO_VERSION = 1
const val HEADER_SIZE = 20
const val META_SIZE = 24
const val DEFAULT_MTU = 1200

const val DIR_C2H = 0
const val DIR_H2C = 1

const val T_VIDEO = 0x01
const val T_INPUT = 0x02
const val T_CURSOR = 0x03
const val T_INPUT_ACK = 0x04
const val T_HELLO = 0x10
const val T_HELLO_ACK = 0x11
const val T_KEYFRAME_REQ = 0x12
const val T_PING = 0x13
const val T_PONG = 0x14
const val T_STATS = 0x15
const val T_QUALITY = 0x16
const val T_HELLO_REJECT = 0x17
const val T_IDLE = 0x1B
const val T_PRIVATE = 0x1C
const val T_CLIPBOARD_SET = 0x1D
const val T_CLIPBOARD_GET = 0x1E
const val T_CLIPBOARD_DATA = 0x1F
const val T_WAKE = 0x20
const val T_WAKE_ACK = 0x21
const val T_ROTATE_CODE = 0x22
const val T_ROTATE_CODE_RESULT = 0x23
const val T_POWER = 0x26
const val T_POWER_RESULT = 0x27
const val T_MONITORS = 0x24
const val T_MONITORS_RESULT = 0x25

const val WAKE_NONCE_SIZE = 16
const val WAKE_STATE_RUNNING = 0
const val WAKE_STATE_STARTED = 1
const val WAKE_STATE_STARTING = 2

const val FRAME_FLAG_KEY = 0x01

/** T_IDLE payload: 1 when the phone has had no input for a while. Mirrors pack_idle. */
fun packIdle(idle: Boolean): ByteArray = byteArrayOf(if (idle) 1 else 0)

fun unpackIdle(payload: ByteArray): Boolean {
    if (payload.size != 1) throw ProtocolException("bad idle payload size")
    return payload[0].toInt() != 0
}

/** T_PRIVATE payload: 1 = private mode on, 0 = off. Mirrors pack_private. */
fun packPrivate(on: Boolean): ByteArray = byteArrayOf(if (on) 1 else 0)

fun unpackPrivate(payload: ByteArray): Boolean {
    if (payload.size != 1) throw ProtocolException("bad private payload size")
    return payload[0].toInt() != 0
}

// Clipboard text limit: 8192 UTF-8 bytes in one sealed datagram. Longer text
// is cut on a UTF-8 character boundary. Matches CLIPBOARD_MAX_BYTES in
// protocol.py.
const val CLIPBOARD_MAX_BYTES = 8192
const val CLIPBOARD_STATUS_OK = 0
const val CLIPBOARD_STATUS_ERROR = 1

// Input event types and key codes (X11 keysyms) -- match inputs.py -----------
const val EV_MOUSE_MOVE = 1
const val EV_MOUSE_BUTTON = 2
const val EV_WHEEL = 3
const val EV_KEY = 4
const val EV_TEXT = 5
const val EV_CLOSE = 6

const val KEY_BACKSPACE = 0xFF08
const val KEY_TAB = 0xFF09
const val KEY_RETURN = 0xFF0D
const val KEY_ESCAPE = 0xFF1B
const val KEY_LEFT = 0xFF51
const val KEY_UP = 0xFF52
const val KEY_RIGHT = 0xFF53
const val KEY_DOWN = 0xFF54
const val KEY_F1 = 0xFFBE
const val KEY_F2 = 0xFFBF
const val KEY_F3 = 0xFFC0
const val KEY_F4 = 0xFFC1
const val KEY_F5 = 0xFFC2
const val KEY_F6 = 0xFFC3
const val KEY_F7 = 0xFFC4
const val KEY_F8 = 0xFFC5
const val KEY_F9 = 0xFFC6
const val KEY_F10 = 0xFFC7
const val KEY_F11 = 0xFFC8
const val KEY_F12 = 0xFFC9

const val MOD_SHIFT = 0x01
const val MOD_CTRL = 0x02
const val MOD_ALT = 0x04
const val MOD_SUPER = 0x08

const val MOUSE_LEFT = 1
const val MOUSE_MIDDLE = 2
const val MOUSE_RIGHT = 3

class ProtocolException(message: String) : Exception(message)

data class Packet(
    val type: Int,
    val flags: Int,
    val session: Int,
    val seq: Int,
    val frameId: Int,
    val fragIndex: Int,
    val fragCount: Int,
    val version: Int = PROTO_VERSION,
)

fun packHeader(p: Packet): ByteArray {
    val b = ByteArray(HEADER_SIZE)
    b[0] = p.version.toByte()
    b[1] = p.type.toByte()
    putU16(b, 2, p.flags)
    putU32(b, 4, p.session)
    putU32(b, 8, p.seq)
    putU32(b, 12, p.frameId)
    putU16(b, 16, p.fragIndex)
    putU16(b, 18, p.fragCount)
    return b
}

fun unpackHeader(data: ByteArray, offset: Int = 0): Packet {
    if (data.size - offset < HEADER_SIZE) throw ProtocolException("short header")
    val version = data[offset].toInt() and 0xFF
    if (version != PROTO_VERSION) throw ProtocolException("unsupported version $version")
    return Packet(
        type = data[offset + 1].toInt() and 0xFF,
        flags = u16(data, offset + 2),
        session = u32(data, offset + 4),
        seq = u32(data, offset + 8),
        frameId = u32(data, offset + 12),
        fragIndex = u16(data, offset + 16),
        fragCount = u16(data, offset + 18),
        version = version,
    )
}

class SecureChannel(
    masterKey: ByteArray,
    val session: Int,
    val direction: Int,
    replayProtect: Boolean = true,
) {
    private val cipher = SessionCipher(masterKey, session, direction, replayProtect)

    fun seal(
        type: Int,
        payload: ByteArray,
        frameId: Int = 0,
        fragIndex: Int = 0,
        fragCount: Int = 0,
        flags: Int = 0,
    ): ByteArray {
        val seq = cipher.nextSeq()
        val pkt = Packet(type, flags, session, seq, frameId, fragIndex, fragCount)
        val header = packHeader(pkt)
        return header + cipher.seal(header, payload, seq)
    }

    fun open(datagram: ByteArray, offset: Int, length: Int): Pair<Packet, ByteArray> {
        if (length < HEADER_SIZE + 16) throw ProtocolException("datagram too short")
        val header = datagram.copyOfRange(offset, offset + HEADER_SIZE)
        val pkt = unpackHeader(header)
        if (pkt.session != session) throw ProtocolException("wrong session")
        val body = datagram.copyOfRange(offset + HEADER_SIZE, offset + length)
        val plain = cipher.open(header, body, pkt.seq)
        return pkt to plain
    }
}

// Video frame reassembly -----------------------------------------------------

class CompletedFrame(
    val frameId: Int,
    val captureNs: Long,
    val encodeNs: Long,
    val width: Int,
    val height: Int,
    val keyframe: Boolean,
    val data: ByteArray,
)

private class PendingFrame(
    val fragCount: Int,
    val captureNs: Long,
    val encodeNs: Long,
    val width: Int,
    val height: Int,
    val keyframe: Boolean,
) {
    val chunks = HashMap<Int, ByteArray>()
}

/** Mirrors protocol.py FrameReassembler: drops old and incomplete frames. */
class FrameReassembler(private val maxPending: Int = 32) {
    private val frames = TreeMap<Int, PendingFrame>()
    private var latestDone = -1

    fun add(pkt: Packet, payload: ByteArray): CompletedFrame? {
        if (pkt.type != T_VIDEO) return null
        if (payload.size < META_SIZE) throw ProtocolException("short video payload")
        if (pkt.fragCount == 0 || pkt.fragIndex >= pkt.fragCount) {
            throw ProtocolException("bad fragment index")
        }
        if (pkt.frameId <= latestDone) return null

        val pending = frames[pkt.frameId] ?: run {
            if (frames.size >= maxPending) frames.remove(frames.firstKey())
            PendingFrame(
                fragCount = pkt.fragCount,
                captureNs = u64(payload, 0),
                encodeNs = u64(payload, 8),
                width = u16(payload, 16),
                height = u16(payload, 18),
                keyframe = (payload[20].toInt() and FRAME_FLAG_KEY) != 0,
            ).also { frames[pkt.frameId] = it }
        }
        if (pending.fragCount != pkt.fragCount) throw ProtocolException("fragment count mismatch")

        pending.chunks[pkt.fragIndex] = payload.copyOfRange(META_SIZE, payload.size)
        if (pending.chunks.size < pending.fragCount) return null

        val out = ByteArray(0)
        val builder = java.io.ByteArrayOutputStream()
        for (i in 0 until pending.fragCount) {
            val c = pending.chunks[i] ?: return null
            builder.write(c)
        }
        frames.remove(pkt.frameId)
        while (frames.isNotEmpty() && frames.firstKey() < pkt.frameId) frames.remove(frames.firstKey())
        latestDone = pkt.frameId
        return CompletedFrame(
            frameId = pkt.frameId,
            captureNs = pending.captureNs,
            encodeNs = pending.encodeNs,
            width = pending.width,
            height = pending.height,
            keyframe = pending.keyframe,
            data = builder.toByteArray(),
        )
    }
}

// Input encoding -------------------------------------------------------------

// Layout matches inputs.py: <u32 seq><u8 type><body>. Header is 5 bytes.
private const val INPUT_HEADER = 5

fun encodeInputMouseMove(seq: Int, x: Int, y: Int): ByteArray {
    val b = ByteArray(INPUT_HEADER + 4)
    putU32(b, 0, seq)
    b[4] = EV_MOUSE_MOVE.toByte()
    putU16(b, 5, x)
    putU16(b, 7, y)
    return b
}

fun encodeInputMouseButton(seq: Int, button: Int, pressed: Boolean, x: Int, y: Int): ByteArray {
    val b = ByteArray(INPUT_HEADER + 6)
    putU32(b, 0, seq)
    b[4] = EV_MOUSE_BUTTON.toByte()
    b[5] = button.toByte()
    b[6] = (if (pressed) 1 else 0).toByte()
    putU16(b, 7, x)
    putU16(b, 9, y)
    return b
}

fun encodeInputWheel(seq: Int, dx: Int, dy: Int): ByteArray {
    val b = ByteArray(INPUT_HEADER + 4)
    putU32(b, 0, seq)
    b[4] = EV_WHEEL.toByte()
    putU16(b, 5, dx and 0xFFFF)
    putU16(b, 7, dy and 0xFFFF)
    return b
}

fun encodeInputKey(seq: Int, keysym: Int, pressed: Boolean, modifiers: Int = 0): ByteArray {
    val b = ByteArray(INPUT_HEADER + 4)
    putU32(b, 0, seq)
    b[4] = EV_KEY.toByte()
    putU16(b, 5, keysym)
    b[7] = (if (pressed) 1 else 0).toByte()
    b[8] = modifiers.toByte()
    return b
}

fun encodeInputText(seq: Int, text: String): ByteArray {
    val raw = text.toByteArray(Charsets.UTF_8).let { if (it.size > 64) it.copyOf(64) else it }
    val b = ByteArray(INPUT_HEADER + 1 + raw.size)
    putU32(b, 0, seq)
    b[4] = EV_TEXT.toByte()
    b[5] = raw.size.toByte()
    System.arraycopy(raw, 0, b, 6, raw.size)
    return b
}

fun encodeInputClose(seq: Int): ByteArray {
    val b = ByteArray(INPUT_HEADER)
    putU32(b, 0, seq)
    b[4] = EV_CLOSE.toByte()
    return b
}

/**
 * Convert a host clock stamp (monotonic ns) into the client clock.
 * clockOffset = host clock minus client clock, so host time = client time + offset.
 */
fun hostNsToClientNs(hostNs: Long, clockOffsetNs: Long): Long = hostNs - clockOffsetNs

// Unused import guard: keep ByteBuffer/Order referenced for future expansions.
@Suppress("unused")
private fun leBuffer(size: Int): ByteBuffer = ByteBuffer.allocate(size).order(ByteOrder.LITTLE_ENDIAN)

// Clipboard packets ----------------------------------------------------------

/** Cut text to maxBytes of UTF-8 without splitting a character. */
fun truncateUtf8(text: String, maxBytes: Int = CLIPBOARD_MAX_BYTES): String {
    if (maxBytes <= 0) return ""
    val raw = text.toByteArray(Charsets.UTF_8)
    if (raw.size <= maxBytes) return text
    var end = maxBytes
    while (end > 0 && (raw[end].toInt() and 0xC0) == 0x80) end--
    return String(raw, 0, end, Charsets.UTF_8)
}

/** T_CLIPBOARD_SET payload: UTF-8 text, truncated to the limit. */
fun encodeClipboardText(text: String): ByteArray = truncateUtf8(text).toByteArray(Charsets.UTF_8)

/** T_CLIPBOARD_DATA payload: <u8 status> + UTF-8 text. Mirrors pack_clipboard_data. */
fun packClipboardData(status: Int, text: String): ByteArray {
    require(status == CLIPBOARD_STATUS_OK || status == CLIPBOARD_STATUS_ERROR) {
        "unknown clipboard status"
    }
    val body = encodeClipboardText(text)
    val b = ByteArray(1 + body.size)
    b[0] = status.toByte()
    System.arraycopy(body, 0, b, 1, body.size)
    return b
}

/** Return (status, text) from a T_CLIPBOARD_DATA payload. Mirrors unpack_clipboard_data. */
fun unpackClipboardData(payload: ByteArray): Pair<Int, String> {
    if (payload.isEmpty()) throw ProtocolException("short clipboard payload")
    val status = payload[0].toInt() and 0xFF
    if (status != CLIPBOARD_STATUS_OK && status != CLIPBOARD_STATUS_ERROR) {
        throw ProtocolException("unknown clipboard status $status")
    }
    return status to String(payload, 1, payload.size - 1, Charsets.UTF_8)
}

// Power actions (#50) --------------------------------------------------------

const val POWER_LOCK = 1
const val POWER_SIGNOUT = 2
const val POWER_SLEEP = 3
const val POWER_RESTART = 4
const val POWER_OK = 0
const val POWER_NOT_SUPPORTED = 1
const val POWER_FAILED = 2

/** T_POWER payload: one action byte. Mirrors pack_power. */
fun packPower(action: Int): ByteArray {
    require(action in POWER_LOCK..POWER_RESTART) { "unknown power action" }
    return byteArrayOf(action.toByte())
}

/** T_POWER_RESULT payload: <u8 action, u8 status>. Mirrors pack_power_result. */
fun packPowerResult(action: Int, status: Int): ByteArray {
    require(action in POWER_LOCK..POWER_RESTART) { "unknown power action" }
    require(status in POWER_OK..POWER_FAILED) { "unknown power status" }
    return byteArrayOf(action.toByte(), status.toByte())
}

/** Return (action, status) from a T_POWER_RESULT payload. Mirrors unpack_power_result. */
fun unpackPowerResult(payload: ByteArray): Pair<Int, Int> {
    if (payload.size != 2) throw ProtocolException("bad power result payload size")
    return (payload[0].toInt() and 0xFF) to (payload[1].toInt() and 0xFF)
}

// Monitors (#64) -------------------------------------------------------------

const val MONITOR_FLAG_PRIMARY = 0x01

/** One monitor from T_MONITORS_RESULT. */
data class MonitorInfo(
    val index: Int,
    val width: Int,
    val height: Int,
    val primary: Boolean,
)

/** T_MONITORS payload to pick a monitor. Empty payload asks for the list. */
fun packMonitorSelect(index: Int): ByteArray {
    require(index in 0..255) { "monitor index out of range" }
    return byteArrayOf(index.toByte())
}

/** Return (current, monitors) from a T_MONITORS_RESULT payload. Mirrors unpack_monitors_result. */
fun unpackMonitorsResult(payload: ByteArray): Pair<Int, List<MonitorInfo>> {
    if (payload.size < 2) throw ProtocolException("short monitors payload")
    val current = payload[0].toInt() and 0xFF
    val count = payload[1].toInt() and 0xFF
    if (payload.size != 2 + count * 5) throw ProtocolException("bad monitors payload size")
    val list = ArrayList<MonitorInfo>(count)
    for (i in 0 until count) {
        val off = 2 + i * 5
        list.add(
            MonitorInfo(
                i,
                u16(payload, off),
                u16(payload, off + 2),
                (payload[off + 4].toInt() and MONITOR_FLAG_PRIMARY) != 0,
            )
        )
    }
    return current to list
}

// Wake packets ---------------------------------------------------------------

/** T_WAKE payload: <u64 unix_time_ns><16-byte nonce>. Mirrors pack_wake. */
fun packWake(unixTimeNs: Long, nonce: ByteArray): ByteArray {
    require(nonce.size == WAKE_NONCE_SIZE) { "wake nonce must be 16 bytes" }
    require(unixTimeNs >= 0) { "wake time out of range" }
    val b = ByteArray(8 + WAKE_NONCE_SIZE)
    putU64(b, 0, unixTimeNs)
    System.arraycopy(nonce, 0, b, 8, WAKE_NONCE_SIZE)
    return b
}

fun unpackWake(payload: ByteArray): Pair<Long, ByteArray> {
    if (payload.size != 8 + WAKE_NONCE_SIZE) throw ProtocolException("bad wake payload size")
    return u64(payload, 0) to payload.copyOfRange(8, 8 + WAKE_NONCE_SIZE)
}

/** T_WAKE_ACK payload: <16-byte nonce><u8 state><u8 reserved>. Mirrors pack_wake_ack. */
fun packWakeAck(nonce: ByteArray, state: Int): ByteArray {
    require(nonce.size == WAKE_NONCE_SIZE) { "wake nonce must be 16 bytes" }
    require(state in WAKE_STATE_RUNNING..WAKE_STATE_STARTING) { "unknown wake state" }
    val b = ByteArray(WAKE_NONCE_SIZE + 2)
    System.arraycopy(nonce, 0, b, 0, WAKE_NONCE_SIZE)
    b[WAKE_NONCE_SIZE] = state.toByte()
    return b
}

fun unpackWakeAck(payload: ByteArray): Pair<ByteArray, Int> {
    if (payload.size != WAKE_NONCE_SIZE + 2) throw ProtocolException("bad wake ack payload size")
    val state = payload[WAKE_NONCE_SIZE].toInt() and 0xFF
    if (state !in WAKE_STATE_RUNNING..WAKE_STATE_STARTING) {
        throw ProtocolException("unknown wake state $state")
    }
    return payload.copyOfRange(0, WAKE_NONCE_SIZE) to state
}

/**
 * Seals and opens T_WAKE / T_WAKE_ACK with the wake keys. Mirrors WakeChannel
 * in protocol.py: wake keys, no replay window (the helper dedupes by nonce).
 */
class WakeChannel(masterKey: ByteArray, val session: Int, val direction: Int) {
    private val cipher = SessionCipher(masterKey, session, direction, replayProtect = false, wake = true)

    fun seal(type: Int, payload: ByteArray): ByteArray {
        if (type != T_WAKE && type != T_WAKE_ACK) {
            throw ProtocolException("not a wake packet type: $type")
        }
        val seq = cipher.nextSeq()
        val header = packHeader(Packet(type, 0, session, seq, 0, 0, 0))
        return header + cipher.seal(header, payload, seq)
    }

    fun open(datagram: ByteArray, offset: Int = 0, length: Int = datagram.size - offset): Pair<Packet, ByteArray> {
        if (length < HEADER_SIZE + 16) throw ProtocolException("datagram too short")
        val header = datagram.copyOfRange(offset, offset + HEADER_SIZE)
        val pkt = unpackHeader(header)
        if (pkt.session != session) throw ProtocolException("wrong session")
        if (pkt.type != T_WAKE && pkt.type != T_WAKE_ACK) {
            throw ProtocolException("not a wake packet type: ${pkt.type}")
        }
        val body = datagram.copyOfRange(offset + HEADER_SIZE, offset + length)
        val plain = cipher.open(header, body, pkt.seq)
        return pkt to plain
    }
}
