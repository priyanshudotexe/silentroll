package dev.silentroll.app

import android.content.Context
import android.util.Log
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.TimeUnit

object Work {
    private val online = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()

    /** Upload ~20 s after the first sample of a slot, so a few RSSI readings accumulate. */
    fun scheduleUpload(ctx: Context) {
        val req = OneTimeWorkRequestBuilder<UploadWorker>()
            .setInitialDelay(20, TimeUnit.SECONDS)
            .setConstraints(online)
            .build()
        WorkManager.getInstance(ctx).enqueueUniqueWork("upload", ExistingWorkPolicy.KEEP, req)
    }

    /**
     * Every 15 min: re-arm the OS scan (some Android builds silently downgrade very long
     * scans) and flush anything left from when the phone was offline.
     */
    fun schedulePeriodic(ctx: Context) {
        val req = PeriodicWorkRequestBuilder<KeeperWorker>(15, TimeUnit.MINUTES).build()
        WorkManager.getInstance(ctx).enqueueUniquePeriodicWork("keeper", ExistingPeriodicWorkPolicy.UPDATE, req)
    }
}

class UploadWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {
    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val store = Store(applicationContext)
        if (!store.registered) return@withContext Result.success()
        val obs = store.loadObservations()
        if (obs.isEmpty()) return@withContext Result.success()
        val arr = JSONArray()
        obs.forEach {
            arr.put(JSONObject().put("major", it.major).put("minor", it.minor)
                .put("seen_at", it.seenAt).put("rssi", JSONArray(it.rssi)))
        }
        try {
            val resp = Api(store).signed("/api/observations", JSONObject().put("observations", arr))
            val now = System.currentTimeMillis() / 1000
            store.pruneUploaded(now)
            store.lastUploadAt = now
            Notifier.handleTier2(applicationContext, resp.optJSONArray("tier2"))
            Result.success()
        } catch (e: ApiException) {
            Log.w("SilentRoll", "upload rejected: ${e.code} ${e.message}")
            if (e.code >= 500) Result.retry() else Result.failure()
        } catch (e: Exception) {
            Log.w("SilentRoll", "upload failed, will retry", e)
            Result.retry()
        }
    }
}

class KeeperWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {
    override suspend fun doWork(): Result {
        if (Store(applicationContext).registered) {
            BeaconScanner.start(applicationContext)
            if (Store(applicationContext).loadObservations().isNotEmpty()) Work.scheduleUpload(applicationContext)
        }
        return Result.success()
    }
}
