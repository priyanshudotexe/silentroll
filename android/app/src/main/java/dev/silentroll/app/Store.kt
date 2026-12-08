package dev.silentroll.app

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject

/** Small persistent state: registration, and BLE observations waiting to be uploaded. */
class Store(context: Context) {
    private val prefs = context.applicationContext.getSharedPreferences("silentroll", Context.MODE_PRIVATE)

    var serverUrl: String
        get() = prefs.getString("server_url", BuildConfig.DEFAULT_SERVER_URL)!!
        set(v) = prefs.edit().putString("server_url", v.trimEnd('/')).apply()

    var deviceId: String?
        get() = prefs.getString("device_id", null)
        set(v) = prefs.edit().putString("device_id", v).apply()

    var studentName: String?
        get() = prefs.getString("student_name", null)
        set(v) = prefs.edit().putString("student_name", v).apply()

    var lastBeaconAt: Long
        get() = prefs.getLong("last_beacon_at", 0)
        set(v) = prefs.edit().putLong("last_beacon_at", v).apply()

    var lastUploadAt: Long
        get() = prefs.getLong("last_upload_at", 0)
        set(v) = prefs.edit().putLong("last_upload_at", v).apply()

    val registered get() = deviceId != null

    // ---- observations: one entry per distinct beacon token, accumulating RSSI samples
    data class Observation(val major: Int, val minor: Int, val seenAt: Long, val rssi: List<Int>)

    @Synchronized
    fun addSample(major: Int, minor: Int, rssi: Int, nowSec: Long) {
        val all = loadObservations().toMutableList()
        val i = all.indexOfFirst { it.major == major && it.minor == minor }
        if (i >= 0) {
            val o = all[i]
            if (o.rssi.size < MAX_SAMPLES) all[i] = o.copy(rssi = o.rssi + rssi)
        } else {
            all += Observation(major, minor, nowSec, listOf(rssi))
        }
        saveObservations(all.filter { nowSec - it.seenAt < KEEP_SECONDS })
        lastBeaconAt = nowSec
    }

    @Synchronized
    fun loadObservations(): List<Observation> {
        val arr = JSONArray(prefs.getString("observations", "[]"))
        return (0 until arr.length()).map { i ->
            val o = arr.getJSONObject(i)
            val r = o.getJSONArray("rssi")
            Observation(o.getInt("major"), o.getInt("minor"), o.getLong("seen_at"),
                (0 until r.length()).map { r.getInt(it) })
        }
    }

    /** After a successful upload, drop entries whose slot is surely over; keep fresh ones growing. */
    @Synchronized
    fun pruneUploaded(nowSec: Long) {
        saveObservations(loadObservations().filter { nowSec - it.seenAt < SLOT_DONE_SECONDS })
    }

    private fun saveObservations(list: List<Observation>) {
        val arr = JSONArray()
        list.forEach {
            arr.put(JSONObject().put("major", it.major).put("minor", it.minor)
                .put("seen_at", it.seenAt).put("rssi", JSONArray(it.rssi)))
        }
        prefs.edit().putString("observations", arr.toString()).apply()
    }

    // ---- Tier 2 requests we already showed a notification for
    fun markNotified(sessionId: Int) =
        prefs.edit().putStringSet("notified", notified() + sessionId.toString()).apply()

    fun wasNotified(sessionId: Int) = sessionId.toString() in notified()
    private fun notified(): Set<String> = prefs.getStringSet("notified", emptySet())!!

    companion object {
        const val MAX_SAMPLES = 20
        const val KEEP_SECONDS = 3 * 3600L
        const val SLOT_DONE_SECONDS = 120L
    }
}
