package com.jarvis.assistant

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.AccessibilityServiceInfo
import android.accessibilityservice.GestureDescription
import android.annotation.SuppressLint
import android.app.KeyguardManager
import android.content.Intent
import android.graphics.Color
import android.graphics.Path
import android.graphics.PixelFormat
import android.graphics.Rect
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.provider.Settings
import android.view.Gravity
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.WindowManager
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import android.view.accessibility.AccessibilityWindowInfo
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.SynchronousQueue
import java.util.concurrent.TimeUnit
import org.json.JSONArray
import org.json.JSONObject

/** An AI to ask: the address, key and settings the app already uses for chat. */
class PilotRoute(val url: String, val key: String, val body: JSONObject)

/**
 * Pilot on the phone: reads the screen as a numbered list, asks the AI for the next steps, does them.
 * Android starts this only after you switch Jarvis on under Settings > Accessibility, and it does
 * nothing until the app hands it a request. Risky taps wait for your Yes on Jarvis's own bar.
 * Stop: the STOP button, or Volume Down twice.
 *
 * Adapted from Open Ultron's PilotService.kt (Apache 2.0, Copyright 2026 Nitish, github.com/codeWithNitish01/OpenUltron).
 * Changed: no teaching of tasks, events are listened to only during a job, and it waits for the free AI allowance.
 *
 * Reading the windows and falling back from a click to a tap follow OpenPhoneUse
 * (MIT, Copyright (c) 2026 joungminsung, github.com/joungminsung/OpenPhoneUse): see phone/CREDITS.md.
 */
class PilotService : AccessibilityService() {
    private class Item(val node: AccessibilityNodeInfo, val label: String, val pkg: String, val title: String = "") {
        var switch: AccessibilityNodeInfo? = null // itself, or the one switch in this row
        var row: List<String> = emptyList() // the texts in the list row around it
        /** The numbers of its row ("9:00"), which tell it from the rows beside it. */
        val near by lazy { row.filter { t -> t.any(Char::isDigit) }.distinct().take(3).joinToString("\n").take(120) }
    }
    private class Screen(val pkg: String, val text: String, val items: List<Item>)
    private class Stopped(why: String) : Exception(why)

    private val main = Handler(Looper.getMainLooper())
    @Volatile private var lastEvent = 0L
    @Volatile private var stopped = ""
    private val calls: MutableSet<HttpURLConnection> = ConcurrentHashMap.newKeySet() // the AIs being asked now
    @Volatile private var refused = 0
    @Volatile private var running = false
    private var volumeAt = 0L
    private var bar: LinearLayout? = null
    private val answers = SynchronousQueue<Boolean>()
    @Volatile private var openedPage = 0L // when any app last opened a page

    override fun onServiceConnected() { on = this; listen(false) }

    /** Events and keys reach Jarvis only during a job. Listening all day would cost battery, and is nobody's business. */
    private fun listen(yes: Boolean) {
        serviceInfo = serviceInfo?.apply {
            eventTypes = if (yes) AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED or AccessibilityEvent.TYPE_WINDOW_CONTENT_CHANGED or
                AccessibilityEvent.TYPE_WINDOWS_CHANGED or AccessibilityEvent.TYPE_VIEW_SCROLLED else 0
            flags = if (yes) flags or AccessibilityServiceInfo.FLAG_REQUEST_FILTER_KEY_EVENTS else flags and AccessibilityServiceInfo.FLAG_REQUEST_FILTER_KEY_EVENTS.inv()
        } ?: return
    }
    override fun onUnbind(intent: Intent?): Boolean { on = null; halt("Pilot was switched off."); return super.onUnbind(intent) }
    override fun onInterrupt() = halt("Android stopped me.")
    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        lastEvent = SystemClock.uptimeMillis()
        if (event?.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED && event.packageName != packageName) openedPage = lastEvent
    }

    override fun onKeyEvent(event: KeyEvent): Boolean {
        if (running && event.action == KeyEvent.ACTION_DOWN && event.keyCode == KeyEvent.KEYCODE_VOLUME_DOWN && event.repeatCount == 0) {
            if (event.eventTime - volumeAt < 700) halt("You pressed Volume Down twice, so I stopped.")
            volumeAt = event.eventTime
        }
        return false // the volume still changes
    }

    fun halt(why: String) {
        if (!running) return
        stopped = why
        answers.offer(false)
        hangUp()
    }

    private fun hangUp() = calls.toList().forEach { c -> Thread { c.disconnect() }.start() }

    /** Does the request, off the main thread. Returns what to tell the user. */
    fun fly(request: String, routes: List<PilotRoute>): String {
        if (!claim()) return "I'm already driving. Press STOP first."
        val said = try { drive(request, routes.toMutableList()) } catch (e: Stopped) { e.message!! } catch (_: Exception) { "I hit a problem, sir, so I stopped." }
        return finish(said)
    }

    /** One job at a time. */
    private fun claim(): Boolean = synchronized(this) {
        if (running) return false
        running = true
        stopped = ""
        listen(true)
        true
    }

    private fun finish(said: String): String {
        running = false
        listen(false)
        show(said, null)
        main.postDelayed({ if (!running) hide() }, 8000)
        return said
    }

    private fun drive(request: String, routes: MutableList<PilotRoute>): String {
        val did = ArrayList<String>()
        var last = ""
        var same = 0
        var doubted = false
        // The app named first needs no AI to find it, and a slow one makes you wait.
        PilotRules.firstApp(request, apps().map { it.first })?.let { app ->
            show("open \"$app\"", listOf("STOP"))
            did.add("open \"$app\" -> ${open(app, "")}")
            settle()
        }
        repeat(ROUNDS) {
            show("Looking", listOf("STOP"))
            var screen = read()
            // Android hides some private screens (passwords, payments) from apps like this one.
            if (screen.items.isEmpty() && screen.pkg != packageName) // read() already looked three times
                // Nothing at all from the start: an app update can leave Android's switch on but dead.
                return if (did.isEmpty() && screen.pkg.isEmpty()) "Android isn't showing me your screen. In its Accessibility settings, switch Jarvis off and on again."
                else "I can't see this screen, Android keeps it private. Please do this part yourself."
            show("Thinking", listOf("STOP"))
            val reply = ask(routes, "Request: $request\n\nDone so far:\n${did.takeLast(12).joinToString("\n").ifEmpty { "(nothing yet)" }}\n\nScreen now:\n${screen.text}")
            var acted = false
            for (line in PilotRules.commands(reply)) {
                val step = PilotRules.parse(line) ?: continue
                check()
                // Claimed right after acting: look at the result first.
                if (step.cmd == "done") {
                    if (acted) break
                    val missing = PilotRules.unproved(step.text, screen.text) ?: return step.text
                    if (doubted) return "${step.text.trimEnd('.')}. But I can't see $missing on the screen, so please check."
                    doubted = true
                    did.add("done -> NOT accepted: the screen doesn't show $missing. Read what it shows, and do it again if it's wrong")
                    acted = true
                    break
                }
                if (step.cmd == "open" && did.any { it.startsWith("${line.trim()} -> $NO_APP") }) return "There is no app called ${step.text} on this phone."
                same = if (line.trim() + screen.text == last) same + 1 else 1
                last = line.trim() + screen.text
                if (same >= 3 && step.cmd == "open" && screen.pkg != packageName) return "${appName(screen.pkg)} is open, but I couldn't work out the next step, so I stopped."
                if (same >= 3 && did.last().endsWith(OPEN_ALREADY)) return "${step.text} is open. Tell me if there's more to do."
                if (same >= 3) return "I tried ${line.trim().take(40)} three times and nothing changed, so I stopped."
                show(line.trim().take(60), listOf("STOP"))
                val result = act(step, screen)
                did.add("${line.trim().take(120)} -> $result")
                acted = true
                settle()
                if (step.cmd == "type" || step.cmd == "wait") continue
                // A keypad keeps its buttons, so the AI's next tap still means the same one. Else: new screen, new numbers.
                val now = if (step.cmd == "click") read() else break
                if (now.pkg != screen.pkg || !PilotRules.sameControls(screen.items.map { it.label }, now.items.map { it.label })) break
                screen = now
            }
            if (!acted) return "I couldn't work out what to do next, so I stopped."
        }
        return "I stopped after $ROUNDS screens. Tell me if there's more to do."
    }

    private fun check() {
        if (stopped.isNotEmpty()) throw Stopped(stopped)
        if (!getSystemService(PowerManager::class.java).isInteractive || getSystemService(KeyguardManager::class.java).isKeyguardLocked)
            throw Stopped("The phone locked, so I stopped.")
    }

    // -------------------------------------------------------------- reading
    /** Mid-animation a screen can read as empty, and the AI then guesses: look again first. */
    private fun read(): Screen {
        repeat(3) { readOnce().let { if (it.items.isNotEmpty()) return it }; SystemClock.sleep(700) }
        return readOnce()
    }

    private fun readOnce(): Screen {
        check()
        val items = ArrayList<Item>()
        val out = StringBuilder()
        var front = ""
        val seen = HashSet<String>()
        for (w in windows) { // the top window comes first
            if (w.type == AccessibilityWindowInfo.TYPE_INPUT_METHOD || w.type == AccessibilityWindowInfo.TYPE_ACCESSIBILITY_OVERLAY) continue
            val root = w.root ?: continue
            val pkg = root.packageName?.toString() ?: continue
            if (w.type != AccessibilityWindowInfo.TYPE_APPLICATION && !w.isActive) continue // status and navigation bars
            guard(pkg)
            if (front.isEmpty() || w.isActive) front = pkg
            if (pkg == packageName) { out.append("(Jarvis itself is in front: open the app you need)\n"); continue }
            out.append("App: ${appName(pkg)}\n")
            walk(root, pkg, items, out, seen)
        }
        if (out.isEmpty()) out.append("(this screen shows me no buttons or text)")
        return Screen(front, PilotRules.listed(out.toString()).take(6000), items)
    }

    private fun walk(n: AccessibilityNodeInfo, pkg: String, items: MutableList<Item>, out: StringBuilder, seen: MutableSet<String>, row: MutableList<String>? = null) {
        if (!n.isVisibleToUser || items.size >= 120) return
        val own = own(n)
        if (own.isNotEmpty()) row?.add(own)
        val use = n.isClickable || n.isEditable || n.isCheckable
        var at: Item? = null
        if (use || n.isScrollable) {
            val parts = if (use && own.isEmpty()) pieces(n) else emptyList()
            val label = own.ifEmpty { joined(parts) }
            val item = Item(n, label, pkg, if (parts.size > 1) titled(n) ?: parts[0] else parts.firstOrNull() ?: "")
            at = item
            row?.let { item.row = it } // still filling up: complete once the whole row is read
            val kind = when { n.isEditable -> "field"; n.isCheckable -> "switch"; n.isClickable -> "button"; else -> "scroll area" }
            items.add(item)
            out.append("#${items.size} $kind \"${PilotRules.redact(label.ifEmpty { codeName(n) })}\"")
            if (n.isPassword) out.append(" (password: only the user may fill this)")
            else if (n.isEditable && !n.text.isNullOrEmpty() && !n.isShowingHintText) out.append(" = \"${PilotRules.redact(n.text.toString().take(200))}\"")
            if (n.isCheckable) out.append(if (n.isChecked) " on" else " off")
            if (n.isSelected) out.append(" selected")
            if (!n.isEnabled) out.append(" greyed out")
            out.append('\n')
            seen.add(label)
        } else if (own.isNotEmpty() && seen.none { own in it }) {
            out.append("text \"${PilotRules.redact(own)}\"\n")
        }
        val from = items.size
        if (row == null && (n.collectionInfo != null || n.className?.let { it.endsWith("RecyclerView") || it.endsWith("ListView") } == true)) rows(n, pkg, items, out, seen)
        else for (i in 0 until n.childCount) n.getChild(i)?.let { walk(it, pkg, items, out, seen, row) }
        at?.switch = if (n.isCheckable) n else items.subList(from, items.size).filter { it.node.isCheckable }.singleOrNull()?.node
    }

    /** Reads a list and keeps the texts of each row together. */
    private fun rows(list: AccessibilityNodeInfo, pkg: String, items: MutableList<Item>, out: StringBuilder, seen: MutableSet<String>) {
        var row = ArrayList<String>()
        val names = HashSet<String>()
        for (i in 0 until list.childCount) {
            val n = list.getChild(i) ?: continue
            val name = codeName(n)
            if (n.childCount > 0) {
                val from = items.size
                walk(n, pkg, items, out, seen, if (page(n)) null else ArrayList())
                // The row itself: its words say which one it is, unless they are the same for every row ("Alarm").
                items.getOrNull(from)?.takeIf { it.node == n }?.let { me ->
                    val own = own(n)
                    if (own.isEmpty() || own.any(Char::isDigit) || me.row.count { it == own } > 1) me.row = emptyList()
                }
            } else {
                // Android often leaves the row out and gives its parts side by side: a name that comes back starts the next one.
                if (name.isNotEmpty() && !names.add(name)) { row = ArrayList(); names.clear(); names.add(name) }
                walk(n, pkg, items, out, seen, if (name.isEmpty()) null else row)
            }
        }
    }

    /** A page you swipe through is in a list too, but it takes nearly the whole screen. */
    private fun page(n: AccessibilityNodeInfo) = Rect().also { n.getBoundsInScreen(it) }.height() > resources.displayMetrics.heightPixels * 0.7

    private fun own(n: AccessibilityNodeInfo): String {
        val hint = if (android.os.Build.VERSION.SDK_INT >= 26) n.hintText else null
        val words = if (n.isEditable) n.contentDescription ?: hint ?: n.text?.takeIf { n.isShowingHintText } else n.contentDescription?.takeIf { it.isNotBlank() } ?: n.text
        return words?.toString()?.replace(Regex("\\s+"), " ")?.trim()?.take(120) ?: ""
    }

    /** A row's words sit in its children. */
    private fun inside(n: AccessibilityNodeInfo): String = joined(pieces(n))

    /** What a row in Android's own lists is called: some phones put its value first ("Off", then "Wi-Fi"). */
    private fun titled(n: AccessibilityNodeInfo, depth: Int = 0): String? {
        for (i in 0 until if (depth > 4) 0 else n.childCount) {
            val c = n.getChild(i) ?: continue
            if (c.viewIdResourceName == "android:id/title" && c.isVisibleToUser) own(c).ifEmpty { null }?.let { return it }
            titled(c, depth + 1)?.let { return it }
        }
        return null
    }

    private fun joined(parts: List<String>) = parts.joinToString(", ").take(160)

    private fun pieces(n: AccessibilityNodeInfo, depth: Int = 0): List<String> {
        if (depth > 4) return emptyList()
        val parts = ArrayList<String>()
        for (i in 0 until n.childCount) {
            val c = n.getChild(i) ?: continue
            if (c.isVisibleToUser && !c.isPassword) own(c).let { if (it.isNotEmpty()) parts.add(it) else parts.addAll(pieces(c, depth + 1)) }
        }
        return parts
    }

    private fun codeName(n: AccessibilityNodeInfo) = n.viewIdResourceName?.substringAfterLast('/') ?: ""

    private fun appName(pkg: String) = try { packageManager.getApplicationLabel(packageManager.getApplicationInfo(pkg, 0)).toString() } catch (_: Exception) { pkg }

    private fun guard(pkg: String) {
        if (PilotRules.blocked(pkg, appName(pkg)))
            throw Stopped("I stay out of money, password and permission screens. Please do that part yourself.")
    }

    // --------------------------------------------------------------- acting
    private fun act(s: PilotRules.Step, screen: Screen): String {
        val item = if (s.cmd == "click") {
            val (at, problem) = PilotRules.pick(screen.items.map { PilotRules.redact(it.label.ifEmpty { codeName(it.node) }) }, s.id, s.text)
            screen.items[at ?: return problem]
        } else s.id?.let { screen.items.getOrNull(it - 1) ?: return "there is no #$it" }
        if (item != null && (!item.node.refresh() || !item.node.isVisibleToUser)) return "#${s.id} is gone, look again"
        if (item != null) guard(item.pkg)
        return when (s.cmd) {
            "open" -> open(s.text, screen.pkg)
            "click" -> {
                val n = item!!.node
                if (n.isPassword) return "that is a password box: only the user may touch it"
                val label = own(n).ifEmpty { inside(n) }
                val already = if (n.isSelected) OPEN_ALREADY else ""
                if (click(item, screen)) "tapped \"${PilotRules.redact(label)}\"$already" else "the tap didn't work"
            }
            "type" -> {
                if (!item!!.node.isEditable) return "#${s.id} is not a field"
                write(item, s.text)
            }
            "press" -> when (s.text) {
                "enter" -> enter()
                else -> if (performGlobalAction(when (s.text) { "back" -> GLOBAL_ACTION_BACK; "home" -> GLOBAL_ACTION_HOME; else -> GLOBAL_ACTION_NOTIFICATIONS })) "ok" else "that didn't work"
            }
            "scroll" -> {
                val target = item?.node ?: screen.items.map { it.node }.filter { it.isScrollable }.maxByOrNull { val r = Rect(); it.getBoundsInScreen(r); r.width() * r.height() }
                // Only up/down: "forward" on a sideways pager (TikTok) opens the creator's profile.
                val way = (if (s.text == "up") AccessibilityNodeInfo.AccessibilityAction.ACTION_SCROLL_UP else AccessibilityNodeInfo.AccessibilityAction.ACTION_SCROLL_DOWN).id
                if (target != null && target.actionList.any { it.id == way } && target.performAction(way)) {
                    // A list moves a page at a time, a web page only a fifth of one.
                    if (target.className?.contains("WebView") == true) repeat(2) { SystemClock.sleep(150); target.performAction(way) }
                    settle()
                    if (readOnce().text != screen.text) return "ok"
                }
                // Video feeds (TikTok, YouTube Shorts) have no up/down action, or ignore it: move a finger instead.
                val r = Rect().also { target?.getBoundsInScreen(it) }
                if (r.isEmpty) r.set(0, 0, resources.displayMetrics.widthPixels, resources.displayMetrics.heightPixels)
                if (swipe(r, s.text == "up")) { settle(); if (readOnce().text != screen.text) return "ok" }
                if (target == null) "nothing scrolls here" else "it doesn't scroll further"
            }
            else -> { SystemClock.sleep(s.text.toLong()); "ok" }
        }
    }

    /** Taps it, after your Yes if that could send, buy or delete something. */
    private fun click(item: Item, screen: Screen): Boolean {
        val n = item.node
        if (n.isPassword) throw Stopped("That's a password box. Please fill it in yourself.")
        val label = own(n).ifEmpty { inside(n) } // as it reads now, not as it did before
        val drafted = screen.items.any { it.node.isEditable && it.node.refresh() && !it.node.isShowingHintText && !it.node.text.isNullOrBlank() && !PilotRules.enterIsSafe(it.label, codeName(it.node)) }
        if (!n.isEditable && PilotRules.risky(label, codeName(n), drafted)) {
            if (!yes("Tap \"${label.ifEmpty { "a button with no name" }}\" in ${appName(item.pkg)}?${if (item.near.isEmpty()) "" else " It's next to \"${item.near.replace("\n", ", ")}\"."}")) throw Stopped("Okay, I didn't do it.")
            // A list reuses its rows: after your Yes, this must still be the one I asked about.
            if (item.near.isNotEmpty() && readOnce().items.none { it.node == n && it.near == item.near }) throw Stopped("The screen changed while I asked, so I didn't tap.")
        }
        return n.refresh() && push(n)
    }

    private fun write(item: Item, text: String): String {
        val n = item.node
        if (n.isPassword) throw Stopped("That's a password box. Please fill it in yourself.")
        if (!PilotRules.typable(text)) throw Stopped("That looks like a card number. Please type it yourself.")
        n.performAction(AccessibilityNodeInfo.ACTION_FOCUS)
        return if (n.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, Bundle().apply { putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text) })) "ok" else "typing didn't work"
    }

    private fun enter(): String {
        val f = findFocus(AccessibilityNodeInfo.FOCUS_INPUT) ?: return "no field is selected"
        guard(f.packageName?.toString() ?: "")
        if (f.isPassword) throw Stopped("That's a password box. Please finish it yourself.")
        if (!PilotRules.enterIsSafe(own(f), codeName(f)) && !yes("Press Enter in ${appName(f.packageName.toString())}? It may send this."))
            throw Stopped("Okay, I didn't send it.")
        return if (f.refresh() && f.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.id)) "ok" else "Enter didn't work"
    }

    /** Asks the app to press it, and uses a finger if that did nothing. */
    private fun push(n: AccessibilityNodeInfo): Boolean {
        val before = state(n)
        val t = SystemClock.uptimeMillis()
        if (press(n)) return true
        if (!n.isClickable) return tap(n)
        // Some apps say no and do it all the same: a finger now would land on whatever just opened there.
        SystemClock.sleep(500)
        return openedPage >= t || !n.refresh() || state(n) != before || tap(n)
    }

    private fun state(n: AccessibilityNodeInfo) = listOf(Rect().also { n.getBoundsInScreen(it) }, n.isChecked, n.isSelected, n.isEnabled, own(n))

    private fun press(n: AccessibilityNodeInfo): Boolean = n.isClickable && n.performAction(AccessibilityNodeInfo.ACTION_CLICK)

    private fun tap(n: AccessibilityNodeInfo): Boolean {
        val r = Rect()
        n.getBoundsInScreen(r)
        if (r.isEmpty) return false
        return gesture(Path().apply { moveTo(r.exactCenterX(), r.exactCenterY()) }, 60)
    }

    /** A finger up the middle of [r] (content moves down, "scroll down"), or down it for [up]. */
    private fun swipe(r: Rect, up: Boolean): Boolean {
        val (from, to) = if (up) 0.3f to 0.7f else 0.7f to 0.3f
        // Slow, so a list doesn't fly past what Pilot has to read.
        return gesture(Path().apply { moveTo(r.exactCenterX(), r.top + r.height() * from); lineTo(r.exactCenterX(), r.top + r.height() * to) }, 700)
    }

    private fun gesture(path: Path, ms: Long): Boolean {
        val done = SynchronousQueue<Boolean>()
        val g = GestureDescription.Builder().addStroke(GestureDescription.StrokeDescription(path, 0, ms)).build()
        return dispatchGesture(g, object : GestureResultCallback() {
            override fun onCompleted(d: GestureDescription?) { done.offer(true, 1, TimeUnit.SECONDS) }
            override fun onCancelled(d: GestureDescription?) { done.offer(false, 1, TimeUnit.SECONDS) }
        }, null) && done.poll(2, TimeUnit.SECONDS) == true
    }

    private fun apps() = packageManager.queryIntentActivities(Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER), 0).map { it.loadLabel(packageManager).toString() to it.activityInfo.packageName }

    private fun open(name: String, front: String): String {
        val site = Regex("""^(https?://)?([\w-]+(\.[\w-]+)+(/\S*)?)$""").find(name.trim())
        val intent = if (site != null) Intent(Intent.ACTION_VIEW, Uri.parse("https://" + site.groupValues[2])) else {
            val apps = apps()
            val want = name.trim().lowercase()
            val (label, pkg) = apps.firstOrNull { it.first.lowercase() == want } ?: apps.filter { want in it.first.lowercase() || it.first.lowercase() in want }.maxByOrNull { it.first.length }
                ?: return "$NO_APP \"$name\" on this phone"
            if (PilotRules.blocked(pkg, label)) throw Stopped("I stay out of money, password and permission apps. Please open $label yourself.")
            if (pkg == front) return "$label is already open and in front: go on from this screen, don't open it again"
            packageManager.getLaunchIntentForPackage(pkg) ?: return "$label can't be opened"
        }
        val before = SystemClock.uptimeMillis()
        try { startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) } catch (_: Exception) { return "it didn't open" }
        while (lastEvent < before && SystemClock.uptimeMillis() - before < 4000) SystemClock.sleep(50)
        SystemClock.sleep(600)
        return "ok"
    }

    /** Waits until the screen has been quiet for a moment, 3 seconds at most. */
    private fun settle() {
        val t = SystemClock.uptimeMillis()
        SystemClock.sleep(250)
        while (SystemClock.uptimeMillis() - lastEvent < 350 && SystemClock.uptimeMillis() - t < 3000) SystemClock.sleep(50)
        check()
    }

    // --------------------------------------------------------------- asking
    private fun ask(routes: MutableList<PilotRoute>, user: String): String {
        refused = 0
        val said = PilotRules.quickest(routes, 6_000, { check(); waitForAi() }) { r ->
            check()
            var c: HttpURLConnection? = null
            try {
                c = URL(r.url).openConnection() as HttpURLConnection
                calls.add(c)
                c.instanceFollowRedirects = false // the key goes nowhere else
                c.connectTimeout = 8_000
                c.readTimeout = 25_000
                c.requestMethod = "POST"
                c.doOutput = true
                c.setRequestProperty("Content-Type", "application/json")
                c.setRequestProperty("Authorization", "Bearer ${r.key}")
                val messages = JSONArray().put(JSONObject().put("role", "system").put("content", PilotRules.PROMPT)).put(JSONObject().put("role", "user").put("content", user))
                val body = JSONObject(r.body.toString()).put("messages", messages).put("stream", false)
                c.outputStream.use { it.write(body.toString().toByteArray()) }
                if (c.responseCode != 200) { refused = c.responseCode; return@quickest null }
                val text = JSONObject(c.inputStream.bufferedReader().readText()).getJSONArray("choices").getJSONObject(0).getJSONObject("message").optString("content")
                val plain = text.replace(Regex("(?s)<think>.*?</think>"), "").trim()
                if (plain.isNotEmpty() && plain != "null") return@quickest plain
            } catch (_: Exception) {
                // this one is busy or away: the next one answers
            } finally {
                c?.let { calls.remove(it); it.disconnect() }
            }
            null
        }
        hangUp() // whoever is still thinking about this screen
        check()
        return said ?: throw Stopped(PilotRules.silent(refused))
    }

    /** The free allowance is counted by the minute: a short wait gets the job done where giving up would not. */
    private fun waitForAi() {
        if (refused == 429) show("Waiting for my free AI allowance", listOf("STOP"))
        val until = SystemClock.uptimeMillis() + if (refused == 429) 20_000 else 2_000
        while (SystemClock.uptimeMillis() < until) { SystemClock.sleep(200); check() }
    }

    /** Your yes, on Jarvis's own bar. No answer in 30 seconds means no. */
    private fun yes(question: String): Boolean {
        show(question, listOf("No", "Yes"))
        val ok = answers.poll(30, TimeUnit.SECONDS) == true
        check()
        return ok
    }

    // -------------------------------------------------------------- the bar
    @SuppressLint("SetTextI18n")
    private fun show(text: String, buttons: List<String>?, tapped: (String) -> Unit = { if (it == "STOP") halt("You pressed STOP, so I stopped.") else answers.offer(it == "Yes") }) { main.post {
        val d = resources.displayMetrics.density
        fun px(v: Int) = (v * d).toInt()
        val manager = getSystemService(WindowManager::class.java)
        val box = bar ?: LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            setPadding(px(16), px(8), px(8), px(8))
            background = GradientDrawable().apply { setColor(Color.parseColor("#F0140E06")); cornerRadius = 24 * d; setStroke(px(1), Color.parseColor("#FFB347")) }
            filterTouchesWhenObscured = true // no other app may cover the question
            val p = WindowManager.LayoutParams(resources.displayMetrics.widthPixels - px(24), WindowManager.LayoutParams.WRAP_CONTENT, WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN, PixelFormat.TRANSLUCENT)
            p.gravity = Gravity.TOP
            p.y = px(40)
            try { manager.addView(this, p) } catch (_: Exception) { return@post }
            bar = this
        }
        box.removeAllViews()
        val many = (buttons?.size ?: 0) > 2 // the teaching bar: words above, buttons below
        box.orientation = if (many) LinearLayout.VERTICAL else LinearLayout.HORIZONTAL
        val row = if (many) LinearLayout(this) else box
        box.addView(TextView(this).apply {
            this.text = "Jarvis: $text"
            setTextColor(Color.WHITE)
            textSize = 14f
            maxLines = 4
            if (many) setPadding(0, px(6), px(8), px(6))
            var from = 0f
            // It can cover an app's own buttons: drag it up or down by its words.
            setOnTouchListener { _, m ->
                val p = box.layoutParams as WindowManager.LayoutParams
                if (m.action == MotionEvent.ACTION_DOWN) from = m.rawY - p.y
                else if (m.action == MotionEvent.ACTION_MOVE) { p.y = (m.rawY - from).toInt().coerceIn(px(24), (resources.displayMetrics.heightPixels - box.height).coerceAtLeast(px(24))); manager.updateViewLayout(box, p) }
                true
            }
        }, LinearLayout.LayoutParams(if (many) LinearLayout.LayoutParams.MATCH_PARENT else 0, LinearLayout.LayoutParams.WRAP_CONTENT, if (many) 0f else 1f))
        if (many) box.addView(row, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT))
        for (b in buttons ?: emptyList()) row.addView(Button(this).apply {
            this.text = b
            isAllCaps = false
            if (many) setPadding(0, paddingTop, 0, paddingBottom) // five in a row on a narrow phone
            filterTouchesWhenObscured = true
            setOnClickListener { tapped(b) }
        }, if (many) LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f) else LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT))
    } }

    private fun hide() {
        bar?.let { try { getSystemService(WindowManager::class.java).removeView(it) } catch (_: Exception) {} }
        bar = null
    }

    companion object {
        const val ROUNDS = 25 // screens looked at per request
        private const val NO_APP = "no app called"
        private const val OPEN_ALREADY = ", which was already selected: if that is all the request asked for, say done"
        @Volatile var on: PilotService? = null
    }
}
