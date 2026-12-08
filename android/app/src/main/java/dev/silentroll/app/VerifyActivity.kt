package dev.silentroll.app

import android.Manifest
import android.annotation.SuppressLint
import android.content.pm.PackageManager
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.MediaRecorder
import android.os.Bundle
import android.widget.Button
import android.widget.ProgressBar
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

/**
 * Tier 2: opened from the "Confirm attendance" notification. Asks the server to make the
 * room unit play the ultrasonic code, listens for ~15 s, decodes on the phone and sends
 * only the 32-bit code. No audio ever leaves the phone.
 */
class VerifyActivity : AppCompatActivity() {
    private lateinit var title: TextView
    private lateinit var detail: TextView
    private lateinit var progress: ProgressBar
    private lateinit var button: Button
    private var sessionId = -1
    private var job: Job? = null

    private val askMic = registerForActivityResult(ActivityResultContracts.RequestPermission()) { ok ->
        if (ok) start() else show(getString(R.string.mic_needed), getString(R.string.mic_needed_detail), done = true)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_verify)
        title = findViewById(R.id.verifyTitle)
        detail = findViewById(R.id.verifyDetail)
        progress = findViewById(R.id.verifyProgress)
        button = findViewById(R.id.verifyButton)
        button.setOnClickListener { if (job?.isActive == true) job?.cancel(); finish() }
        sessionId = intent.getIntExtra(EXTRA_SESSION, -1)
        if (sessionId < 0) { finish(); return }
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) start()
        else askMic.launch(Manifest.permission.RECORD_AUDIO)
    }

    private fun show(t: String, d: String, done: Boolean = false, pct: Int? = null) {
        title.text = t
        detail.text = d
        progress.isIndeterminate = pct == null && !done
        if (pct != null) progress.progress = pct
        progress.alpha = if (done) 0f else 1f
        button.setText(if (done) R.string.close else R.string.cancel)
    }

    private fun start() {
        val api = Api(Store(this))
        job = lifecycleScope.launch {
            show(getString(R.string.verifying), getString(R.string.verifying_detail))
            try {
                val listen = withContext(Dispatchers.IO) {
                    api.signed("/api/tier2/start", JSONObject().put("session_id", sessionId)).getInt("listen_seconds")
                }
                val ok = withContext(Dispatchers.IO) { listenAndSubmit(api, listen) }
                if (ok) show(getString(R.string.verified), getString(R.string.verified_detail), done = true)
                else show(getString(R.string.not_heard), getString(R.string.not_heard_detail), done = true)
            } catch (e: ApiException) {
                show(getString(R.string.failed), e.message ?: "", done = true)
            } catch (e: java.io.IOException) {
                show(getString(R.string.failed), getString(R.string.no_network), done = true)
            }
        }
    }

    @SuppressLint("MissingPermission")
    private suspend fun listenAndSubmit(api: Api, seconds: Int): Boolean {
        val fs = intArrayOf(48000, 44100).first {
            AudioRecord.getMinBufferSize(it, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT) > 0
        }
        val am = getSystemService(AudioManager::class.java)
        // UNPROCESSED skips noise suppression / low-pass filters that can eat 18–20 kHz.
        val source = if (am.getProperty(AudioManager.PROPERTY_SUPPORT_AUDIO_SOURCE_UNPROCESSED) == "true")
            MediaRecorder.AudioSource.UNPROCESSED else MediaRecorder.AudioSource.VOICE_RECOGNITION
        val minBuf = AudioRecord.getMinBufferSize(fs, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val rec = AudioRecord(source, fs, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, maxOf(minBuf, fs))
        val total = fs * seconds
        val audio = FloatArray(total)
        val chunk = ShortArray(fs / 10)
        val tried = mutableSetOf<Long>()
        var n = 0
        var lastDecode = 0
        rec.startRecording()
        try {
            while (n < total && kotlin.coroutines.coroutineContext.isActive) {
                val got = rec.read(chunk, 0, minOf(chunk.size, total - n))
                if (got <= 0) break
                for (i in 0 until got) audio[n + i] = chunk[i] / 32768f
                n += got
                withContext(Dispatchers.Main) {
                    show(getString(R.string.listening), getString(R.string.listening_detail), pct = 100 * n / total)
                }
                if (n - lastDecode >= fs / 2) {     // decode the last 2 s every 0.5 s
                    lastDecode = n
                    for (code in Ufsk.decode(audio, fs, maxOf(0, n - 2 * fs), n)) {
                        if (!tried.add(code)) continue
                        val r = api.signed("/api/tier2/submit", JSONObject()
                            .put("session_id", sessionId).put("code", code)
                            .put("heard_at", System.currentTimeMillis() / 1000))
                        if (r.optBoolean("ok")) return true
                    }
                }
            }
        } finally {
            rec.stop()
            rec.release()
        }
        return false
    }

    companion object {
        const val EXTRA_SESSION = "session_id"
    }
}
