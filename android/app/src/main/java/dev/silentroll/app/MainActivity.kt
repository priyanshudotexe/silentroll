package dev.silentroll.app

import android.Manifest
import android.bluetooth.BluetoothManager
import android.content.Intent
import android.content.pm.PackageManager
import android.location.LocationManager
import androidx.core.location.LocationManagerCompat
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.text.format.DateUtils
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

/**
 * The only screen a student normally sees, once: sign up, grant permissions, done.
 * After that the app works in the background; reopening it just shows status.
 */
class MainActivity : AppCompatActivity() {
    private lateinit var store: Store
    private lateinit var status: TextView
    private lateinit var statusDetail: TextView
    private lateinit var signup: View
    private lateinit var permsButton: Button
    private lateinit var verifyButton: Button
    private var pendingSession = -1

    private val foregroundPerms = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        if (Build.VERSION.SDK_INT >= 29 && !granted(Manifest.permission.ACCESS_BACKGROUND_LOCATION)) askBackground()
        refresh()
    }
    private val backgroundPerm = registerForActivityResult(ActivityResultContracts.RequestPermission()) { refresh() }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        store = Store(this)
        status = findViewById(R.id.status)
        statusDetail = findViewById(R.id.statusDetail)
        signup = findViewById(R.id.signup)
        permsButton = findViewById(R.id.permsButton)
        verifyButton = findViewById(R.id.verifyNow)
        findViewById<EditText>(R.id.serverUrl).setText(store.serverUrl)
        findViewById<Button>(R.id.registerButton).setOnClickListener { register() }
        permsButton.setOnClickListener { askPermissions() }
        verifyButton.setOnClickListener {
            startActivity(Intent(this, VerifyActivity::class.java).putExtra(VerifyActivity.EXTRA_SESSION, pendingSession))
        }
    }

    override fun onResume() {
        super.onResume()
        refresh()
        checkPendingVerification()
    }

    private fun granted(p: String) = ContextCompat.checkSelfPermission(this, p) == PackageManager.PERMISSION_GRANTED

    private fun missingForeground(): List<String> = buildList {
        add(Manifest.permission.ACCESS_FINE_LOCATION)
        add(Manifest.permission.ACCESS_COARSE_LOCATION)
        if (Build.VERSION.SDK_INT >= 31) add(Manifest.permission.BLUETOOTH_SCAN)
        if (Build.VERSION.SDK_INT >= 33) add(Manifest.permission.POST_NOTIFICATIONS)
        add(Manifest.permission.RECORD_AUDIO)
    }.filterNot(::granted)

    private fun askPermissions() {
        val missing = missingForeground()
        if (missing.isNotEmpty()) {
            AlertDialog.Builder(this)
                .setTitle(R.string.perm_title)
                .setMessage(R.string.perm_explain)
                .setPositiveButton(R.string.cont) { _, _ -> foregroundPerms.launch(missing.toTypedArray()) }
                .show()
        } else if (Build.VERSION.SDK_INT >= 29 && !granted(Manifest.permission.ACCESS_BACKGROUND_LOCATION)) {
            askBackground()
        } else if (!bluetoothOn()) {
            startActivity(Intent(Settings.ACTION_BLUETOOTH_SETTINGS))
        } else if (!locationOn()) {
            startActivity(Intent(Settings.ACTION_LOCATION_SOURCE_SETTINGS))
        } else {
            startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:$packageName")))
        }
    }

    private fun askBackground() {
        AlertDialog.Builder(this)
            .setTitle(R.string.bg_title)
            .setMessage(R.string.bg_explain)
            .setPositiveButton(R.string.cont) { _, _ -> backgroundPerm.launch(Manifest.permission.ACCESS_BACKGROUND_LOCATION) }
            .show()
    }

    private fun bluetoothOn() = getSystemService(BluetoothManager::class.java)?.adapter?.isEnabled == true
    private fun locationOn() = getSystemService(LocationManager::class.java)?.let { LocationManagerCompat.isLocationEnabled(it) } == true

    private fun register() {
        val url = findViewById<EditText>(R.id.serverUrl).text.toString().trim()
        val sid = findViewById<EditText>(R.id.studentId).text.toString()
        val code = findViewById<EditText>(R.id.enrollCode).text.toString()
        if (url.isBlank() || sid.isBlank() || code.isBlank()) {
            Toast.makeText(this, R.string.fill_all, Toast.LENGTH_SHORT).show(); return
        }
        store.serverUrl = url
        lifecycleScope.launch {
            try {
                val r = withContext(Dispatchers.IO) { Api(store).register(sid, code) }
                store.deviceId = r.getString("device_id")
                store.studentName = r.getString("student_name")
                Work.schedulePeriodic(this@MainActivity)
                refresh()
                askPermissions()
            } catch (e: Exception) {
                Toast.makeText(this@MainActivity, getString(R.string.register_failed, e.message), Toast.LENGTH_LONG).show()
            }
        }
    }

    private fun refresh() {
        signup.visibility = if (store.registered) View.GONE else View.VISIBLE
        if (!store.registered) {
            status.setText(R.string.status_signup)
            statusDetail.setText(R.string.status_signup_detail)
            permsButton.visibility = View.GONE
            return
        }
        val problems = buildList {
            if (missingForeground().isNotEmpty() ||
                (Build.VERSION.SDK_INT >= 29 && !granted(Manifest.permission.ACCESS_BACKGROUND_LOCATION)))
                add(getString(R.string.problem_perms))
            if (!bluetoothOn()) add(getString(R.string.problem_bt))
            if (!locationOn()) add(getString(R.string.problem_location))
        }
        if (problems.isEmpty() && BeaconScanner.start(this)) {
            status.text = getString(R.string.status_ok, store.studentName ?: "")
            val seen = store.lastBeaconAt
            statusDetail.text = getString(R.string.status_ok_detail,
                if (seen == 0L) getString(R.string.never)
                else DateUtils.getRelativeTimeSpanString(seen * 1000).toString())
            permsButton.visibility = View.GONE
        } else {
            status.setText(R.string.status_action)
            statusDetail.text = problems.joinToString("\n")
            permsButton.visibility = View.VISIBLE
        }
    }

    private fun checkPendingVerification() {
        if (!store.registered) return
        lifecycleScope.launch {
            val list = runCatching {
                withContext(Dispatchers.IO) { Api(store).signed("/api/tier2/pending", JSONObject()).optJSONArray("tier2") }
            }.getOrNull()
            pendingSession = if (list != null && list.length() > 0) list.getJSONObject(0).getInt("session_id") else -1
            verifyButton.visibility = if (pendingSession >= 0) View.VISIBLE else View.GONE
        }
    }
}
