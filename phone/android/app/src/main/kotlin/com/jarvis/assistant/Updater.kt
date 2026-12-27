package com.jarvis.assistant

import android.app.Activity
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageInstaller
import android.net.Uri
import android.os.Build
import android.provider.Settings
import io.flutter.plugin.common.MethodChannel
import java.io.File
import kotlin.concurrent.thread

/** Android accepts it only for this package and only when it is signed with the same key as the one running. */
class Updater(private val activity: Activity) {
    private val action = "com.jarvis.assistant.UPDATE"
    private var waiting: MethodChannel.Result? = null
    private var ears: BroadcastReceiver? = null

    fun install(path: String, result: MethodChannel.Result) {
        if (!activity.packageManager.canRequestPackageInstalls()) {
            activity.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${activity.packageName}")))
            return result.success("permission")
        }
        if (waiting != null) return result.success("busy")
        waiting = result
        listen()
        thread(isDaemon = true) {
            try {
                hand(File(path))
            } catch (e: Exception) {
                activity.runOnUiThread { answer("failed: ${e.javaClass.simpleName}") }
            }
        }
    }

    private fun hand(apk: File) {
        val installer = activity.packageManager.packageInstaller
        val how = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
        how.setAppPackageName(activity.packageName)
        how.setSize(apk.length())
        // He has pressed Update in Jarvis already; Android still asks when it wants to.
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) how.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
        installer.openSession(installer.createSession(how)).use { session ->
            session.openWrite("jarvis", 0, apk.length()).use { out ->
                apk.inputStream().use { it.copyTo(out) }
                session.fsync(out)
            }
            val flags = PendingIntent.FLAG_UPDATE_CURRENT or (if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) PendingIntent.FLAG_MUTABLE else 0)
            session.commit(PendingIntent.getBroadcast(activity, 1, Intent(action).setPackage(activity.packageName), flags).intentSender)
        }
    }

    private fun listen() {
        if (ears != null) return
        ears = object : BroadcastReceiver() {
            override fun onReceive(context: Context, intent: Intent) {
                when (val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)) {
                    PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                        @Suppress("DEPRECATION")
                        val ask = intent.getParcelableExtra<Intent>(Intent.EXTRA_INTENT)
                        if (ask != null) activity.startActivity(ask) else answer("failed: no question")
                    }
                    PackageInstaller.STATUS_SUCCESS -> answer("ok")          // seldom seen: Android closes the old one
                    PackageInstaller.STATUS_FAILURE_ABORTED -> answer("cancelled")
                    PackageInstaller.STATUS_FAILURE_BLOCKED -> answer("blocked")
                    PackageInstaller.STATUS_FAILURE_STORAGE -> answer("space")
                    else -> answer("failed: $status")
                }
            }
        }
        val filter = IntentFilter(action)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            activity.registerReceiver(ears, filter, Context.RECEIVER_NOT_EXPORTED)
        } else {
            @Suppress("UnspecifiedRegisterReceiverFlag")
            activity.registerReceiver(ears, filter)
        }
    }

    private fun answer(what: String) {
        waiting?.success(what)
        waiting = null
    }

    fun close() {
        ears?.let { activity.unregisterReceiver(it) }
        ears = null
    }
}
