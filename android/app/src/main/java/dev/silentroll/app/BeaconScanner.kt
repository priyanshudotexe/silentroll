package dev.silentroll.app

import android.Manifest
import android.annotation.SuppressLint
import android.app.PendingIntent
import android.bluetooth.BluetoothManager
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.util.Log
import androidx.core.content.ContextCompat
import java.util.UUID

/**
 * Tier 1. Registers a *PendingIntent* BLE scan with the OS. The OS keeps scanning with
 * hardware filtering while the app is closed and the screen is off, and starts
 * [BeaconScanReceiver] whenever a SilentRoll room unit is in range.
 */
object BeaconScanner {
    private const val TAG = "SilentRoll"
    const val APPLE_ID = 0x004C
    val UUID_BEACON: UUID = UUID.fromString("5f1c0a8e-3b7d-4c2a-9e61-7a4d2b8c9e10")

    fun hasPermissions(ctx: Context): Boolean {
        val needed = buildList {
            add(Manifest.permission.ACCESS_FINE_LOCATION)
            if (Build.VERSION.SDK_INT >= 29) add(Manifest.permission.ACCESS_BACKGROUND_LOCATION)
            if (Build.VERSION.SDK_INT >= 31) add(Manifest.permission.BLUETOOTH_SCAN)
        }
        return needed.all { ContextCompat.checkSelfPermission(ctx, it) == PackageManager.PERMISSION_GRANTED }
    }

    private fun pendingIntent(ctx: Context): PendingIntent {
        val i = Intent(ctx, BeaconScanReceiver::class.java).setAction(BeaconScanReceiver.ACTION)
        // Must be mutable: the OS adds the scan results as extras.
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or
            (if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0)
        return PendingIntent.getBroadcast(ctx, 1, i, flags)
    }

    private fun filter(): ScanFilter {
        // iBeacon manufacturer data = 02 15 <uuid:16> <major:2> <minor:2> <power:1>; match the first 18 bytes.
        val data = ByteArray(18)
        data[0] = 0x02; data[1] = 0x15
        val msb = UUID_BEACON.mostSignificantBits
        val lsb = UUID_BEACON.leastSignificantBits
        for (i in 0 until 8) {
            data[2 + i] = (msb shr (56 - 8 * i)).toByte()
            data[10 + i] = (lsb shr (56 - 8 * i)).toByte()
        }
        val mask = ByteArray(18) { 0xFF.toByte() }
        return ScanFilter.Builder().setManufacturerData(APPLE_ID, data, mask).build()
    }

    /** Safe to call repeatedly: restarts the OS-level scan. Returns false if it could not start. */
    @SuppressLint("MissingPermission")
    fun start(ctx: Context): Boolean {
        if (!hasPermissions(ctx)) return false
        val adapter = ctx.getSystemService(BluetoothManager::class.java)?.adapter ?: return false
        if (!adapter.isEnabled) return false
        val scanner = adapter.bluetoothLeScanner ?: return false
        val pi = pendingIntent(ctx)
        runCatching { scanner.stopScan(pi) }
        val settings = ScanSettings.Builder()
            .setScanMode(ScanSettings.SCAN_MODE_LOW_POWER)
            .setCallbackType(ScanSettings.CALLBACK_TYPE_ALL_MATCHES)
            .setReportDelay(0)
            .build()
        val rc = scanner.startScan(listOf(filter()), settings, pi)
        Log.i(TAG, "background scan start rc=$rc")
        return rc == 0
    }

    /** Parses an iBeacon from a scan result; returns (major, minor) for SilentRoll beacons only. */
    fun parse(result: ScanResult): Pair<Int, Int>? {
        val d = result.scanRecord?.getManufacturerSpecificData(APPLE_ID) ?: return null
        if (d.size < 23 || d[0] != 0x02.toByte() || d[1] != 0x15.toByte()) return null
        val f = filter().manufacturerData!!
        for (i in 0 until 18) if (d[i] != f[i]) return null
        val major = (d[18].toInt() and 0xFF shl 8) or (d[19].toInt() and 0xFF)
        val minor = (d[20].toInt() and 0xFF shl 8) or (d[21].toInt() and 0xFF)
        return major to minor
    }
}
