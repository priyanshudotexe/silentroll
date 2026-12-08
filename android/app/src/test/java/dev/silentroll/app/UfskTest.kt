package dev.silentroll.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.Random
import kotlin.math.PI
import kotlin.math.sin

class UfskTest {

    @Test
    fun crcCheckValue() {
        assertEquals(0xF4, Ufsk.crc8("123456789".toByteArray()))
    }

    @Test
    fun roundTripWithNoiseAndSpeech() {
        for (fs in intArrayOf(48000, 44100)) {
            val rnd = Random(1)
            val sig = Ufsk.encode(0xA1B2C3D4L, fs, amp = 0.05)
            val lead = (0.337 * fs).toInt()
            val x = FloatArray(lead + 2 * sig.size)
            sig.copyInto(x, lead)
            sig.copyInto(x, lead + sig.size)
            for (i in x.indices) {
                val t = i.toDouble() / fs
                x[i] += (rnd.nextGaussian() * 0.02 + 0.5 * sin(2 * PI * 440 * t) + 0.3 * sin(2 * PI * 3000 * t)).toFloat()
            }
            assertEquals(listOf(0xA1B2C3D4L, 0xA1B2C3D4L), Ufsk.decode(x, fs))
        }
    }

    @Test
    fun ignoresNoise() {
        val rnd = Random(2)
        val x = FloatArray(48000 * 2) { rnd.nextGaussian().toFloat() }
        assertTrue(Ufsk.decode(x, 48000).isEmpty())
    }

    /** Decodes audio produced by the *Python reference* encoder (tools/make_fixture.py). */
    @Test
    fun decodesPythonFixture() {
        val bytes = javaClass.getResourceAsStream("/ufsk_4ecd273f_44100.pcm")!!.readBytes()
        val buf = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN).asShortBuffer()
        val x = FloatArray(buf.remaining()) { buf.get(it) / 32768f }
        assertEquals(listOf(0x4ECD273FL), Ufsk.decode(x, 44100))
    }
}
