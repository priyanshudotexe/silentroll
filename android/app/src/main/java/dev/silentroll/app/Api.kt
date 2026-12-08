package dev.silentroll.app

import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

class ApiException(val code: Int, message: String) : IOException(message)

/** Blocking HTTP client. Call it from a worker or a coroutine on Dispatchers.IO. */
class Api(private val store: Store) {

    fun register(studentId: String, enrollCode: String): JSONObject {
        val body = JSONObject()
            .put("student_id", studentId.trim())
            .put("enroll_code", enrollCode.trim().uppercase())
            .put("public_key_der_b64", DeviceIdentity.publicKeyDerB64())
            // TODO(production): attach a Play Integrity token here.
            .put("integrity_token", JSONObject.NULL)
        return post("/api/devices/register", body.toString().toByteArray(), emptyMap())
    }

    /** POST a JSON body signed with the device key. */
    fun signed(path: String, fields: JSONObject): JSONObject {
        val deviceId = store.deviceId ?: throw ApiException(401, "not registered")
        fields.put("device_id", deviceId).put("sent_at", System.currentTimeMillis() / 1000)
        val raw = fields.toString().toByteArray()
        return post(path, raw, mapOf("X-Device-Id" to deviceId, "X-Signature" to DeviceIdentity.sign(raw)))
    }

    private fun post(path: String, raw: ByteArray, headers: Map<String, String>): JSONObject {
        val conn = URL(store.serverUrl + path).openConnection() as HttpURLConnection
        try {
            conn.requestMethod = "POST"
            conn.connectTimeout = 8000
            conn.readTimeout = 8000
            conn.doOutput = true
            conn.setRequestProperty("Content-Type", "application/json")
            headers.forEach { (k, v) -> conn.setRequestProperty(k, v) }
            conn.outputStream.use { it.write(raw) }
            val code = conn.responseCode
            val text = (if (code in 200..299) conn.inputStream else conn.errorStream)
                ?.bufferedReader()?.use { it.readText() } ?: ""
            if (code !in 200..299) {
                val detail = runCatching { JSONObject(text).optString("detail") }.getOrNull()
                throw ApiException(code, detail?.ifBlank { null } ?: "HTTP $code")
            }
            return JSONObject(text)
        } finally {
            conn.disconnect()
        }
    }
}
