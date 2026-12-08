package dev.silentroll.app

import android.bluetooth.le.BluetoothLeScanner
import android.bluetooth.le.ScanResult
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build
import android.util.Log

/** Woken by the OS with BLE scan results. Stores samples and schedules an upload. */
class BeaconScanReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val err = intent.getIntExtra(BluetoothLeScanner.EXTRA_ERROR_CODE, 0)
        if (err != 0) {
            Log.w("SilentRoll", "scan error $err")
            return
        }
        val results: List<ScanResult> = if (Build.VERSION.SDK_INT >= 33) {
            intent.getParcelableArrayListExtra(BluetoothLeScanner.EXTRA_LIST_SCAN_RESULT, ScanResult::class.java)
        } else {
            @Suppress("DEPRECATION")
            intent.getParcelableArrayListExtra(BluetoothLeScanner.EXTRA_LIST_SCAN_RESULT)
        } ?: return
        val store = Store(context)
        if (!store.registered) return
        val now = System.currentTimeMillis() / 1000
        var any = false
        for (r in results) {
            val (major, minor) = BeaconScanner.parse(r) ?: continue
            store.addSample(major, minor, r.rssi, now)
            any = true
        }
        if (any) Work.scheduleUpload(context)
    }

    companion object {
        const val ACTION = "dev.silentroll.app.BEACON"
    }
}

/** Re-arms the background scan after a reboot or an app update. */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (Store(context).registered) {
            BeaconScanner.start(context)
            Work.schedulePeriodic(context)
        }
    }
}
