package com.jarvis.assistant

import android.content.ComponentName
import android.content.pm.PackageManager
import android.content.Context
import android.content.Intent
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.content.ActivityNotFoundException
import android.app.AlarmManager
import android.media.AudioManager
import android.os.BatteryManager
import android.os.Build
import android.provider.AlarmClock
import android.provider.Settings
import android.view.KeyEvent
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import kotlin.concurrent.thread
import org.json.JSONObject

/** What the phone does by itself (lib/commands.dart). None of it needs a permission. */
class MainActivity : FlutterActivity() {
    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "jarvis/phone").setMethodCallHandler { call, result ->
            try {
                if (call.method == "install") return@setMethodCallHandler updater.install(call.argument("text") ?: "", result)
                if (call.method == "fly") return@setMethodCallHandler fly(call.argument("text") ?: "", call.argument("key") ?: "", result)
                if (call.method == "alarm") return@setMethodCallHandler result.success(setAlarm(call.argument<Int>("n") ?: 0, call.argument<String>("text") ?: "", call.argument<List<Int>>("days") ?: emptyList()))
                result.success(act(call.method, call.argument<Int>("n") ?: 0, call.argument<String>("text") ?: ""))
            } catch (e: Exception) {
                result.error("phone", e.javaClass.simpleName, null)
            }
        }
    }

    private val updater by lazy { Updater(this) }

    override fun onDestroy() {
        updater.close()
        super.onDestroy()
    }

    private val audio get() = getSystemService(Context.AUDIO_SERVICE) as AudioManager

    private fun act(what: String, n: Int, text: String): Any? = when (what) {
        "torch" -> torch(n == 1)
        "battery" -> (getSystemService(Context.BATTERY_SERVICE) as BatteryManager).let {
            listOf(it.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY), if (it.isCharging) 1 else 0)
        }
        "volume" -> {
            val most = audio.getStreamMaxVolume(AudioManager.STREAM_MUSIC)
            audio.setStreamVolume(AudioManager.STREAM_MUSIC, Math.round(n.coerceIn(0, 100) * most / 100f), AudioManager.FLAG_SHOW_UI)
            level()
        }
        "louder" -> { audio.adjustStreamVolume(AudioManager.STREAM_MUSIC, n, AudioManager.FLAG_SHOW_UI); level() }
        "key" -> {
            audio.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_DOWN, n))
            audio.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_UP, n))
            true
        }
        "playing" -> audio.isMusicActive
        "timer" -> {
            startActivity(Intent(AlarmClock.ACTION_SET_TIMER).putExtra(AlarmClock.EXTRA_LENGTH, n)
                .putExtra(AlarmClock.EXTRA_MESSAGE, "Jarvis").putExtra(AlarmClock.EXTRA_SKIP_UI, true))
            true
        }
        "next" -> (getSystemService(Context.ALARM_SERVICE) as AlarmManager).nextAlarmClock?.let {
            listOf(it.triggerTime, if (it.showIntent?.creatorPackage == packageName) 1 else 0)
        }
        "alarms" -> { startActivity(Intent(AlarmClock.ACTION_SHOW_ALARMS)); true }
        "unalarm" -> alarmOff(n)
        "apps" -> packageManager.queryIntentActivities(Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER), 0)
            .filter { it.activityInfo.packageName != packageName }
            .map { listOf(it.loadLabel(packageManager).toString(), it.activityInfo.packageName) }
        "open" -> packageManager.getLaunchIntentForPackage(text)?.let { startActivity(it); true } ?: false
        "pilot" -> if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) "old" else if (!hasPilot()) "none" else if (PilotService.on == null) "off" else "ready"
        "allow" -> if (!hasPilot()) false else { startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)); true }
        "halt" -> { PilotService.on?.halt("Stopped, sir."); true }
        else -> null
    }

    /** Whether this build has Pilot in it (build.ps1 -Pilot). */
    private fun hasPilot() = try {
        packageManager.getServiceInfo(ComponentName(this, PilotService::class.java), 0); true
    } catch (e: PackageManager.NameNotFoundException) { false }

    /** Hands a request to Pilot, off the main thread, and answers when it is over. */
    private fun fly(request: String, key: String, result: MethodChannel.Result) {
        val pilot = PilotService.on ?: return result.success("off")
        val routes = listOf("openai/gpt-oss-120b" to "low", "openai/gpt-oss-20b" to "low", "qwen/qwen3.8-27b" to "none").map { (model, effort) ->
            PilotRoute("https://api.groq.com/openai/v1/chat/completions", key, JSONObject().put("model", model).put("reasoning_effort", effort).put("max_tokens", 900).put("temperature", 0.1))
        }
        thread(isDaemon = true) { val said = pilot.fly(request, routes); runOnUiThread { result.success(said) } }
    }

    /** One alarm in the phone's own Clock app, [n] minutes after midnight; [days] as Android counts them (Sunday = 1). */
    private fun setAlarm(n: Int, label: String, days: List<Int>): Boolean {
        val ask = Intent(AlarmClock.ACTION_SET_ALARM).putExtra(AlarmClock.EXTRA_HOUR, n / 60).putExtra(AlarmClock.EXTRA_MINUTES, n % 60)
            .putExtra(AlarmClock.EXTRA_MESSAGE, label).putExtra(AlarmClock.EXTRA_SKIP_UI, true)
        if (days.isNotEmpty()) ask.putIntegerArrayListExtra(AlarmClock.EXTRA_DAYS, ArrayList(days))
        startActivity(ask)
        return true
    }

    /** -1 the next alarm, -2 all of them, else the one at [n] minutes. A clock that cannot do it shows its list instead. */
    private fun alarmOff(n: Int): Boolean {
        val ask = Intent(AlarmClock.ACTION_DISMISS_ALARM).putExtra(AlarmClock.EXTRA_ALARM_SEARCH_MODE, when (n) {
            -1 -> AlarmClock.ALARM_SEARCH_MODE_NEXT
            -2 -> AlarmClock.ALARM_SEARCH_MODE_ALL
            else -> AlarmClock.ALARM_SEARCH_MODE_TIME
        })
        if (n >= 0) ask.putExtra(AlarmClock.EXTRA_HOUR, n / 60).putExtra(AlarmClock.EXTRA_MINUTES, n % 60).putExtra(AlarmClock.EXTRA_IS_PM, n >= 720)
        return try { startActivity(ask); true } catch (e: ActivityNotFoundException) {
            startActivity(Intent(AlarmClock.ACTION_SHOW_ALARMS)); false
        }
    }

    private fun level() = Math.round(100f * audio.getStreamVolume(AudioManager.STREAM_MUSIC) / audio.getStreamMaxVolume(AudioManager.STREAM_MUSIC))

    private fun torch(on: Boolean): Boolean {
        val cameras = getSystemService(Context.CAMERA_SERVICE) as CameraManager
        val id = cameras.cameraIdList.firstOrNull {
            cameras.getCameraCharacteristics(it).get(CameraCharacteristics.FLASH_INFO_AVAILABLE) == true
        } ?: return false
        cameras.setTorchMode(id, on)
        return true
    }
}
