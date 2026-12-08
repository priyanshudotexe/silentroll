package dev.silentroll.app

import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.roundToInt
import kotlin.math.sin

/**
 * UFSK near-ultrasonic modem. Same spec as server/silentroll/ufsk.py:
 * 16 tones 18.0–19.5 kHz (100 Hz apart), 50 ms symbols, preamble [15,0,15,0],
 * then 4 payload bytes + CRC-8 as 10 nibbles, high nibble first.
 * Pure Kotlin (no Android APIs) so it runs in JVM unit tests.
 */
object Ufsk {
    const val BASE_HZ = 18000.0
    const val STEP_HZ = 100.0
    const val N_TONES = 16
    const val SYMBOL_S = 0.050
    const val RAMP_S = 0.004
    const val GAP_S = 0.100
    const val HOPS_PER_SYMBOL = 5
    const val MIN_DOMINANCE = 0.4
    val PREAMBLE = intArrayOf(15, 0, 15, 0)
    private const val N_SYMBOLS = 14

    fun crc8(data: ByteArray, len: Int = data.size): Int {
        var crc = 0
        for (i in 0 until len) {
            crc = crc xor (data[i].toInt() and 0xFF)
            repeat(8) { crc = if (crc and 0x80 != 0) ((crc shl 1) xor 0x07) and 0xFF else (crc shl 1) and 0xFF }
        }
        return crc
    }

    fun symbols(code: Long): IntArray {
        val d = ByteArray(5)
        for (i in 0 until 4) d[i] = (code shr (24 - 8 * i)).toByte()
        d[4] = crc8(d, 4).toByte()
        val out = IntArray(N_SYMBOLS)
        PREAMBLE.copyInto(out)
        for (i in 0 until 5) {
            out[4 + 2 * i] = (d[i].toInt() shr 4) and 0xF
            out[5 + 2 * i] = d[i].toInt() and 0xF
        }
        return out
    }

    /** Encoder, used by tests and handy for a phone-as-room-unit demo. */
    fun encode(code: Long, fs: Int, amp: Double = 0.5): FloatArray {
        val n = (SYMBOL_S * fs).roundToInt()
        val r = (RAMP_S * fs).roundToInt()
        val gap = (GAP_S * fs).roundToInt()
        val out = FloatArray(N_SYMBOLS * n + gap)
        symbols(code).forEachIndexed { k, s ->
            val f = BASE_HZ + STEP_HZ * s
            for (i in 0 until n) {
                val env = when {
                    i < r -> 0.5 - 0.5 * cos(PI * i / r)
                    i >= n - r -> 0.5 - 0.5 * cos(PI * (n - 1 - i) / r)
                    else -> 1.0
                }
                out[k * n + i] = (amp * env * sin(2 * PI * f * i / fs)).toFloat()
            }
        }
        return out
    }

    /** Normalised Goertzel power of each tone, per hop. rows = hops, cols = 16. */
    fun tonePowers(x: FloatArray, fs: Int, from: Int = 0, to: Int = x.size): Array<DoubleArray> {
        val n = (SYMBOL_S * fs).roundToInt()
        val hop = n / HOPS_PER_SYMBOL
        val len = to - from
        if (len < n) return emptyArray()
        val frames = (len - n) / hop + 1
        val coeff = DoubleArray(N_TONES) { 2 * cos(2 * PI * (BASE_HZ + STEP_HZ * it) / fs) }
        return Array(frames) { fIdx ->
            val start = from + fIdx * hop
            val p = DoubleArray(N_TONES)
            var sum = 0.0
            for (t in 0 until N_TONES) {
                var s1 = 0.0
                var s2 = 0.0
                val c = coeff[t]
                for (i in start until start + n) {
                    val s = x[i] + c * s1 - s2
                    s2 = s1
                    s1 = s
                }
                p[t] = s1 * s1 + s2 * s2 - c * s1 * s2
                sum += p[t]
            }
            for (t in 0 until N_TONES) p[t] /= (sum + 1e-12)
            p
        }
    }

    /** Every valid 32-bit code in the buffer (as unsigned values in a Long), in order. */
    fun decode(x: FloatArray, fs: Int, from: Int = 0, to: Int = x.size): List<Long> {
        val p = tonePowers(x, fs, from, to)
        val best = IntArray(p.size) { h -> p[h].indices.maxByOrNull { p[h][it] }!! }
        val span = HOPS_PER_SYMBOL * (N_SYMBOLS - 1)
        val found = mutableListOf<Long>()
        var t0 = 0
        outer@ while (t0 + span < p.size) {
            var ok = true
            for (j in PREAMBLE.indices) {
                val h = t0 + HOPS_PER_SYMBOL * j
                if (best[h] != PREAMBLE[j] || p[h][PREAMBLE[j]] < MIN_DOMINANCE) { ok = false; break }
            }
            if (ok) {
                val data = ByteArray(5)
                for (b in 0 until 5) {
                    val hi = best[t0 + HOPS_PER_SYMBOL * (4 + 2 * b)]
                    val lo = best[t0 + HOPS_PER_SYMBOL * (5 + 2 * b)]
                    data[b] = ((hi shl 4) or lo).toByte()
                }
                if (crc8(data, 4) == (data[4].toInt() and 0xFF)) {
                    var code = 0L
                    for (b in 0 until 4) code = (code shl 8) or (data[b].toLong() and 0xFF)
                    found += code
                    t0 += span
                    continue@outer
                }
            }
            t0++
        }
        return found
    }
}
