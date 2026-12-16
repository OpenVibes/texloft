package com.openvibes.texloft

import android.Manifest
import android.app.*
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import androidx.work.*
import java.time.LocalDate
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.*

object Notify {
    const val CHANNEL_BUILDS = "builds"
    const val CHANNEL_LIBRARY = "library"

    fun ensureChannels(context: Context) {
        val nm = context.getSystemService(NotificationManager::class.java)
        nm.createNotificationChannels(
            listOf(
                NotificationChannel(CHANNEL_BUILDS, "Builds", NotificationManager.IMPORTANCE_DEFAULT).apply {
                    description = "Build progress and finished/failed results"
                },
                NotificationChannel(CHANNEL_LIBRARY, "Library", NotificationManager.IMPORTANCE_DEFAULT).apply {
                    description = "Deadline reminders, new versions, and missing figures after scans"
                },
            )
        )
    }

    fun hasPermission(context: Context): Boolean =
        Build.VERSION.SDK_INT < 33 ||
            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) ==
                PackageManager.PERMISSION_GRANTED

    fun buildNotification(
        context: Context,
        channel: String,
        title: String,
        body: String,
        projectId: Int? = null,
        ongoing: Boolean = false,
    ): Notification {
        ensureChannels(context)
        val open = Intent(context, MainActivity::class.java).apply {
            action = "com.openvibes.texloft.OPEN"
            if (projectId != null) putExtra("open_project_id", projectId)
            addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        }
        val pi = PendingIntent.getActivity(
            context,
            projectId ?: 0,
            open,
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        return NotificationCompat.Builder(context, channel)
            .setSmallIcon(R.drawable.ic_stat_texloft)
            .setContentTitle(title)
            .setContentText(body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setOngoing(ongoing)
            .setAutoCancel(!ongoing)
            .setOnlyAlertOnce(ongoing)
            .setContentIntent(pi)
            .build()
    }

    /** While the app is on screen the result shows there, so no notification. */
    @Volatile var appInFront = false

    fun post(
        context: Context,
        channel: String,
        id: Int,
        title: String,
        body: String,
        projectId: Int? = null,
    ) {
        if (!hasPermission(context)) return
        context.getSystemService(NotificationManager::class.java)
            .notify(id, buildNotification(context, channel, title, body, projectId = projectId))
    }

    fun followBuild(context: Context, buildId: Int, projectId: Int, title: String) {
        val store = Store(context)
        if (!store.notifyBuilds) return
        val intent = Intent(context, BuildFollowService::class.java).apply {
            putExtra("build_id", buildId)
            putExtra("project_id", projectId)
            putExtra("title", title)
        }
        runCatching { ContextCompat.startForegroundService(context, intent) }
    }

    fun scheduleDeadlines(context: Context) {
        val constraints = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()
        val req = PeriodicWorkRequestBuilder<DeadlineReminderWorker>(12, TimeUnit.HOURS)
            .setConstraints(constraints)
            .build()
        WorkManager.getInstance(context).enqueueUniquePeriodicWork(
            "texloft-deadlines",
            ExistingPeriodicWorkPolicy.KEEP,
            req,
        )
    }

    fun cancelAllWork(context: Context) {
        WorkManager.getInstance(context).cancelUniqueWork("texloft-deadlines")
        context.stopService(Intent(context, BuildFollowService::class.java))
    }
}

/**
 * Small foreground service that follows one user-initiated build after leaving the app,
 * posts the finished/failed result notification on the Builds channel, and stops itself.
 */
class BuildFollowService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var activeJob: Job? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val buildId = intent?.getIntExtra("build_id", -1) ?: -1
        val projectId = intent?.getIntExtra("project_id", -1) ?: -1
        val title = intent?.getStringExtra("title").orEmpty().ifBlank { "Document" }
        if (buildId <= 0) {
            stopSelf(startId)
            return START_NOT_STICKY
        }

        startForeground(
            FG_ID,
            Notify.buildNotification(
                this,
                Notify.CHANNEL_BUILDS,
                "Building $title",
                "Compiling on your computer…",
                projectId = projectId.takeIf { it > 0 },
                ongoing = true,
            ),
        )

        activeJob?.cancel()
        activeJob = scope.launch {
            val api = Store(this@BuildFollowService).api()
            if (api == null) {
                stopSelf()
                return@launch
            }
            val deadlineMs = System.currentTimeMillis() + 6L * 60L * 1000L
            while (isActive && System.currentTimeMillis() < deadlineMs) {
                try {
                    val b = BuildInfo.from(api.get("builds/$buildId").obj("build"))
                    if (!b.isActive) {
                        val (headline, body) = when (b.status) {
                            "ok" -> {
                                val pages = b.pages?.let { count(it, "page") } ?: "Ready to read"
                                val sec = b.seconds?.let { String.format(" in %.1f s", it) }.orEmpty()
                                "Built $title" to pages + sec
                            }
                            "cancelled" -> "Build cancelled" to title
                            "timeout" -> "Build timed out" to title
                            else -> {
                                val firstMsg = b.problems.firstOrNull { it.level == "error" }?.message
                                "Build failed: $title" to listOfNotNull(problemWords(b.errors, b.warnings), firstMsg).joinToString("\n")
                            }
                        }
                        if (Store(this@BuildFollowService).notifyBuilds && !Notify.appInFront) {
                            Notify.post(
                                this@BuildFollowService,
                                Notify.CHANNEL_BUILDS,
                                4000 + (buildId % 1000),
                                headline,
                                body,
                                projectId = b.projectId,
                            )
                        }
                        break
                    }
                } catch (_: Exception) {
                    // Retry until deadline
                }
                delay(2500)
            }
            stopSelf()
        }
        return START_NOT_STICKY
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onDestroy() {
        activeJob?.cancel()
        scope.cancel()
        super.onDestroy()
    }

    companion object {
        private const val FG_ID = 301
    }
}

/**
 * WorkManager job that posts deadline reminders 7 days and 1 day before a due date.
 */
class DeadlineReminderWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val c = applicationContext
        val store = Store(c)
        val api = store.api() ?: return Result.success()
        return try {
            val home = HomeResponse.from(api.get("home"))
            val today = LocalDate.now()
            for (proj in home.deadlines) {
                val dl = describeDeadline(proj.deadline, today) ?: continue
                if (!isDeadlineReminderWindow(dl.daysLeft)) continue
                val key = "dl-${proj.id}-${proj.deadline}-${dl.daysLeft}"
                if (store.hasNotifiedDeadline(key)) continue
                val body = listOfNotNull(dl.text, proj.venue).joinToString(" · ")
                Notify.post(
                    c,
                    Notify.CHANNEL_LIBRARY,
                    5000 + (proj.id % 1000),
                    "Deadline: ${proj.title}",
                    body,
                    projectId = proj.id,
                )
                store.markNotifiedDeadline(key)
            }
            Result.success()
        } catch (_: java.io.IOException) {
            Result.retry()
        }
    }
}
