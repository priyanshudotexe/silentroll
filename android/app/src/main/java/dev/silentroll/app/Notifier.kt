package dev.silentroll.app

import android.Manifest
import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import org.json.JSONArray

class SilentRollApp : Application() {
    override fun onCreate() {
        super.onCreate()
        val ch = NotificationChannel(Notifier.CHANNEL, getString(R.string.channel_name),
            NotificationManager.IMPORTANCE_HIGH).apply { description = getString(R.string.channel_desc) }
        getSystemService(NotificationManager::class.java).createNotificationChannel(ch)
    }
}

/** Tier 2: the only time a student is interrupted, and only with a single tap. */
object Notifier {
    const val CHANNEL = "verify"

    fun handleTier2(ctx: Context, requests: JSONArray?) {
        if (requests == null) return
        val store = Store(ctx)
        for (i in 0 until requests.length()) {
            val r = requests.getJSONObject(i)
            val sid = r.getInt("session_id")
            if (store.wasNotified(sid)) continue
            show(ctx, sid)
            store.markNotified(sid)
        }
    }

    private fun show(ctx: Context, sessionId: Int) {
        if (ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS)
            != PackageManager.PERMISSION_GRANTED && android.os.Build.VERSION.SDK_INT >= 33) return
        val open = Intent(ctx, VerifyActivity::class.java)
            .putExtra(VerifyActivity.EXTRA_SESSION, sessionId)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        val pi = PendingIntent.getActivity(ctx, sessionId, open,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val n = NotificationCompat.Builder(ctx, CHANNEL)
            .setSmallIcon(android.R.drawable.ic_lock_idle_alarm)
            .setContentTitle(ctx.getString(R.string.verify_title))
            .setContentText(ctx.getString(R.string.verify_text))
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setCategory(NotificationCompat.CATEGORY_REMINDER)
            .setAutoCancel(true)
            .setTimeoutAfter(20 * 60 * 1000L)
            .setContentIntent(pi)
            .build()
        @Suppress("MissingPermission")
        NotificationManagerCompat.from(ctx).notify(sessionId, n)
    }
}
