// session.dart — the conversation: the chat socket, the voice, and what the
// screen shows. One ChangeNotifier the UI listens to.
//
// The socket drops whenever the laptop's server restarts or Android parks the
// app; it reconnects with backoff, and at once when the app comes back.
import 'dart:async';
import 'dart:convert';
import 'dart:io' show WebSocket;

import 'package:flutter/widgets.dart';
import 'package:web_socket_channel/io.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

import 'alarms.dart';
import 'brief.dart';
import 'api.dart';
import 'commands.dart';
import 'link.dart';
import 'remote.dart' show Setup;
import 'solo.dart';
import 'voice.dart';
import 'update.dart';
import 'wled.dart';

enum HudState { idle, listening, thinking, speaking, offline }

class Message {
  Message(this.role, {this.text = '', this.card});
  final String role; // user | assistant | brief | reminder | card
  String text;
  final Map<String, dynamic>? card;
}

class Session extends ChangeNotifier with WidgetsBindingObserver {
  Session() {
    WidgetsBinding.instance.addObserver(this);
    voice.fetchSpeech = Api.instance.speak;
    voice.onSpeaking = _onSpeakingChanged;
    Wled.instance
      ..greet = (() => !_laptopSeesStrip) // when the laptop sees it, the laptop gives it its look
      ..addListener(notifyListeners)
      ..start();
  }

  bool _laptopSeesStrip = false;
  String _mood = '';

  /// The light strip shows what he is doing. The laptop tells it when it sees it, else the phone.
  @override
  void notifyListeners() {
    super.notifyListeners();
    final doing = _background ? 'idle' : switch (state) {
      HudState.listening => 'listening',
      HudState.thinking => 'thinking',
      HudState.speaking => 'speaking',
      _ => 'idle',
    };
    final now = '$doing $laptopHere';
    if (now == _mood || _closed) return;
    _mood = now;
    if (laptopHere) _sendRaw({'mood': doing});
    Wled.instance.mood(doing);
  }

  /// Whether the light strip can be used, from here or through the laptop.
  String get stripNote => Wled.instance.inRange
      ? 'WLED in range, ${Wled.instance.on ? 'on' : 'off'}'
      : laptopHere && _laptopSeesStrip
          ? 'WLED in range of the laptop'
          : 'WLED not in range';

  Future<void> _askStrip() async {
    final seen = laptopHere && await Api.instance.stripInRange();
    if (seen == _laptopSeesStrip || _closed) return;
    _laptopSeesStrip = seen;
    notifyListeners();
  }


  bool _background = false;

  /// Stop a turn that is taking too long (the laptop drops what it was doing).
  void cancelTurn() {
    if (!busy) return;
    if (link == LinkMode.solo || tool == 'light_strip' || tool == 'phone') {
      _soloTurn++;
      if (tool == 'phone') Phone.instance.halt();
      _onMessage(jsonEncode({'type': 'cancelled'}));
      return;
    }
    _sendRaw({'cancel': true});
  }

  final voice = Voice();
  final messages = <Message>[];
  String caption = '';
  String heard = '';
  String? tool;
  String? error;
  bool connected = false;
  bool busy = false;
  bool listening = false;
  bool speaking = false;
  bool muted = false;
  LinkMode link = LinkMode.none;
  String linkNote = ''; // why we're offline, or "On Bluetooth…"
  int _soloTurn = 0; // a stopped or replaced turn's words are dropped

  /// The laptop's state, for the line under his name.
  String get laptopNote => switch (link) {
        LinkMode.wifi => 'Laptop awake, on this Wi-Fi',
        LinkMode.internet => 'Laptop awake, over the internet',
        LinkMode.bluetooth => 'Laptop awake, over Bluetooth',
        LinkMode.solo => linkNote,
        LinkMode.none => '',
      };

  bool get laptopHere => connected && link != LinkMode.solo;
  bool _connecting = false;
  Timer? _upgrade;

  WebSocketChannel? _ch;
  WebSocket? _socket;
  StreamSubscription? _sub;
  Timer? _retry;
  int _delayMs = 1000;
  bool _closed = false;
  String _stream = '';
  // Whether the turn in progress was asked on this phone. Only the asker
  // speaks the reply, so the phone and the laptop don't talk over each other.
  bool _ownTurn = false;

  // A reply cut off by a link change (the laptop sleeping drops Wi-Fi; the phone moves to
  // Bluetooth). "when it moves to Bluetooth... Jarvis doesn't speak").
  String? _asked;          // the question of the turn in flight
  int _fed = 0;            // characters of its reply already handed to the voice
  bool _recovering = false;
  Timer? _recoverTimer;
  bool _transcribing = false;

  /// Something is in progress that a link change would cut off.
  bool get _midTurn =>
      busy || listening || _transcribing || _recovering || voice.speaking;

  HudState get state => !connected
      ? HudState.offline
      : listening
          ? HudState.listening
          : busy
              ? HudState.thinking
              : speaking
                  ? HudState.speaking
                  : HudState.idle;

  Future<void> start() async {
    _connect();
    Phone.instance.loadApps();
    Solo.instance.load();
    try {
      await _loadHistory();
      final b = await Api.instance.brief();
      final screen = (b['screen'] ?? '').toString();
      if (screen.isNotEmpty) {
        messages.add(Message('brief', text: screen));
        caption = (b['spoken'] ?? screen.split('\n').first).toString();
        notifyListeners();
        say(b['spoken']?.toString() ?? '');
      }
    } catch (_) {/* the HUD shows offline; the socket keeps retrying */}
    notifyListeners();
  }

  /// The shared conversation, as the laptop has it. Called on open and after
  /// every reconnect, so a turn taken on the laptop meanwhile shows up here.
  Future<void> _loadHistory() async {
    final hist = await Api.instance.history();
    final briefs = messages.where((m) => m.role == 'brief').toList();
    messages
      ..clear()
      ..addAll([
        for (final m in hist)
          if (m['role'] == 'user' || m['role'] == 'assistant')
            Message(m['role'].toString(), text: (m['content'] ?? '').toString()),
      ])
      ..addAll(briefs);
    notifyListeners();
  }

  /// Ask the laptop which reminders are pending and arm the phone's own alarm
  /// for each. Never throws: if the laptop cannot be reached, the alarms already
  /// scheduled on the phone are left exactly as they are.
  Future<void> _syncAlarms() async {
    try {
      final rows = await Api.instance.reminders();
      if (rows == null) return;
      await Alarms.instance.sync([
        for (final row in rows) ?ReminderAlarm.fromJson(row),
      ]);
    } catch (_) {}
  }

  /// Find the laptop (Wi-Fi first, then Bluetooth) and open the chat over it.
  Future<void> _connect([Laptop? found]) async {
    _look++; // the looking-out below is for between tries
    _retry?.cancel();
    if (_connecting || _closed) return;
    _connecting = true;
    await _sub?.cancel();
    _sub = null;
    final api = Api.instance;
    final mode = await api.link.connect(
        token: api.token ?? '', alone: _recovering || link == LinkMode.solo ? null : _alone, idle: _soloDone,
        found: found, seen: _seen);
    _connecting = false;
    if (_closed) return;
    link = mode;
    linkNote = api.link.reason;
    if (mode == LinkMode.none) {
      connected = false;
      notifyListeners();
      _scheduleRetry();
      return;
    }
    _upgrade?.cancel();
    if (mode == LinkMode.solo) {
      connected ? notifyListeners() : _ready();
      _lookOut();
      return;
    }
    if (mode == LinkMode.bluetooth || mode == LinkMode.internet) {
      _sub = api.link.pipe.chat.listen((raw) {
        if (raw.contains('"_closed"')) {
          _onClosed();
        } else {
          _onMessage(raw);
        }
      });
      _ready();
      // Back to Wi-Fi as soon as it is there: the same Jarvis, just faster.
      _upgrade = Timer.periodic(const Duration(seconds: 30), (_) async {
        if (!api.link.piped || _midTurn || _background) return;
        if (await api.link.discover(wait: const Duration(seconds: 2)) != null &&
            api.link.piped && !_midTurn) {
          await api.link.pipe.disconnect();
          _connect();
        }
      });
      return;
    }
    final ch = IOWebSocketChannel(WebSocket.connect(api.socketUri().toString(), customClient: api.link.pinnedClient())
        .timeout(const Duration(seconds: 8))
        .then((s) => _socket = s..pingInterval = _beat));
    _ch = ch;
    ch.ready.then((_) {
      _ready();
      api.refreshNetinfo();
      Update.instance.check().then((_) {
        if (!_closed) notifyListeners(); // "Version 3.6.0 is ready"
      });
    }).catchError((_) {});
    _sub = ch.stream.listen(_onMessage, onDone: _onClosed, onError: (_) => _onClosed());
  }

  /// Usable at once, on the phone's own, while the laptop is still being looked for.
  void _alone() {
    if (_closed) return;
    link = LinkMode.solo;
    linkNote = 'Looking for your laptop';
    _ready();
  }

  /// The laptop is back: let an answer the phone has begun finish first.
  Future<void> _soloDone() async {
    while (link == LinkMode.solo && _midTurn && !_closed) {
      await Future<void>.delayed(const Duration(milliseconds: 400));
    }
  }

  /// How soon a laptop gone quiet is noticed: twice this. Quick on screen, slow off it (battery).
  Duration get _beat => Duration(seconds: _background ? 20 : 8);

  /// Heard on this Wi-Fi: say so at once, even if an answer has to finish before moving to it.
  void _seen() {
    if (_closed || link != LinkMode.solo) return;
    linkNote = 'Laptop awake, joining it';
    notifyListeners();
  }

  int _look = 0;

  /// On his own and on screen: listen for the laptop all the time (it announces itself every 3 s, and
  /// listening costs little), and try the internet and Bluetooth every 30 s, never in the middle of
  /// anything. It was one look every 30 s, put off by another 30 whenever he was talking.
  Future<void> _lookOut() async {
    final mine = ++_look;
    final since = DateTime.now();
    bool on() => mine == _look && !_closed && link == LinkMode.solo && !_background;
    while (on()) {
      final began = DateTime.now();
      Laptop? l;
      try {
        l = await Api.instance.link.discover();
      } catch (_) {}
      if (!on()) return; // opening the app again looks at once
      if (l != null || (DateTime.now().difference(since).inSeconds >= 30 && !_midTurn)) {
        _connect(l);
        return;
      }
      if (DateTime.now().difference(began).inMilliseconds < 500) await Future<void>.delayed(const Duration(seconds: 1)); // no network
    }
  }

  Future<void> _catchUp() async {
    if (link != LinkMode.solo) await Api.instance.handOver();
    await _loadHistory();
  }

  void _ready() {
    connected = true;
    error = null;
    _delayMs = 1000;
    // Alarms after the hand-over: a reminder made here must be on the laptop first, or
    // matching the laptop's list would cancel it.
    _catchUp().then((_) {
      if (_recovering && link != LinkMode.solo) _recover(finalTry: false);
    }).catchError((_) {}).whenComplete(_syncAlarms);
    if (link == LinkMode.solo) _recovering = false;
    _askStrip();
    if (_recovering) busy = true;     // still thinking, as far as sir can tell
    notifyListeners();
  }

  /// Tests: drop the Wi-Fi socket as the laptop going to sleep would.
  @visibleForTesting
  void dropLinkForTest() => _ch?.sink.close();

  /// Fetch the cut-off reply from the laptop's saved conversation and say what
  /// was not yet said. Called on reconnect, on the turn's 'done', and once more
  /// after a timeout; gives up honestly if the question never reached it.
  Future<void> _recover({required bool finalTry}) async {
    if (!_recovering) return;
    List<dynamic> hist;
    try {
      hist = await Api.instance.history();
    } catch (_) {
      hist = const [];
    }
    var reply = '';
    for (var i = hist.length - 2; i >= 0; i--) {
      final m = hist[i], next = hist[i + 1];
      if (m['role'] == 'user' && next['role'] == 'assistant') {
        if ((m['content'] ?? '').toString().trim() == _asked) {
          reply = (next['content'] ?? '').toString();
        }
        break;
      }
    }
    if (!_recovering) return;
    if (reply.isEmpty && !finalTry) {
      _recoverTimer?.cancel();
      _recoverTimer = Timer(const Duration(seconds: 60), () => _recover(finalTry: true));
      return;
    }
    _recovering = false;
    _recoverTimer?.cancel();
    busy = false;
    tool = null;
    _asked = null;
    if (reply.isEmpty) {
      voice.end();
      error = "I lost that reply while the connection changed, sir. Please ask again.";
    } else {
      await _loadHistory().catchError((_) {});
      caption = reply;
      if (!muted) {
        if (!voice.speaking) voice.begin();
        voice.feed(_fed < reply.length ? reply.substring(_fed) : '');
        voice.end();
      }
    }
    notifyListeners();
  }

  void _scheduleRetry() {
    if (_closed) return;
    _retry?.cancel();
    _retry = Timer(Duration(milliseconds: retryWait(_delayMs, _background, _recovering)), _connect);
    _delayMs = (_delayMs * 2).clamp(1000, 10000);
  }

  /// Looking for the laptop wakes the Wi-Fi and Bluetooth radios. Doing it every 10 s with
  /// Jarvis off screen drained the battery for nothing: off screen it is every
  /// 5 minutes, unless a reply was cut off. Opening the app always looks at once.
  static int retryWait(int delayMs, bool background, bool recovering) =>
      background && !recovering ? 300000 : delayMs;

  void _sendRaw(Map<String, dynamic> data) {
    if (link == LinkMode.solo) {
      final turn = ++_soloTurn;
      Solo.instance.ask(data['message'].toString(), (m) {
        if (turn == _soloTurn && !_closed) _onMessage(jsonEncode(m));
      });
    } else if (Api.instance.link.piped) {
      Api.instance.link.pipe.sendChat(data).catchError((_) => _onClosed());
    } else {
      _ch?.sink.add(jsonEncode(data));
    }
  }

  void _onClosed() {
    if (link == LinkMode.wifi && _ch?.closeCode == 4401) {
      Api.instance.forget();
      Api.instance.onUnauthorised?.call();
      return;
    }
    // Cut off mid-reply: remember it, and pick it up after reconnecting.
    if (busy && _ownTurn && _asked != null) _recovering = true;
    connected = false;
    busy = false;
    tool = null;
    link = LinkMode.none;
    Api.instance.link.mode = LinkMode.none;
    linkNote = '';
    notifyListeners();
    _scheduleRetry();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    final away = state == AppLifecycleState.paused;
    if (away != _background && state != AppLifecycleState.inactive &&
        state != AppLifecycleState.hidden) {
      _background = away;
      try {
        _socket?.pingInterval = _beat;
      } catch (_) {}
    }
    if (state == AppLifecycleState.resumed && !connected && !_closed) {
      _delayMs = 1000;
      _connect();
    }
    if (state == AppLifecycleState.resumed) Wled.instance.start();
    if (state == AppLifecycleState.resumed) Phone.instance.loadApps(); // one may be new
    if (state == AppLifecycleState.paused) Wled.instance.stop();
    if (laptopHere && (state == AppLifecycleState.resumed || state == AppLifecycleState.paused)) {
      _sendRaw({'on_screen': state == AppLifecycleState.resumed});
    }
    if (state == AppLifecycleState.resumed && connected) _askStrip();
    if (state == AppLifecycleState.resumed && connected) _syncAlarms();
    if (state == AppLifecycleState.resumed && link == LinkMode.solo) _connect();
    if (state == AppLifecycleState.paused) {
      if (!connected && !_connecting) _scheduleRetry();     // slow down a retry already waiting
      if (listening) cancelListening();
      voice.stopSpeaking();
    }
  }

  void _onMessage(dynamic raw) {
    final Map<String, dynamic> msg;
    try {
      msg = jsonDecode(raw as String) as Map<String, dynamic>;
    } catch (_) {
      return;
    }
    switch (msg['type']) {
      case 'user':
        // Asked on the laptop: show it here as it happens.
        _ownTurn = false;
        _stream = '';
        messages
          ..add(Message('user', text: msg['text'].toString()))
          ..add(Message('assistant'));
        heard = msg['text'].toString();
        caption = '';
        busy = true;
      case 'cancelled':
        // Sir stopped a slow turn (from the icon or the orb): nothing more arrives.
        busy = false;
        tool = null;
        voice.stopSpeaking();
        caption = 'Stopped, sir.';
        if (messages.isNotEmpty && messages.last.role == 'assistant') messages.last.text = 'Stopped, sir.';
      case 'tool':
        tool = msg['tool']?.toString();
      case 'card':
        final at = messages.isEmpty ? 0 : messages.length - 1;
        messages.insert(at, Message('card', card: Map<String, dynamic>.from(msg['card'] as Map)));
      case 'token':
        // While recovering, the rest of a cut-off reply arrives with a gap in
        // it; the whole reply is fetched on 'done' instead.
        if (_recovering) break;
        _stream += msg['text'].toString();
        messages.last.text = _stream;
        caption = _stream;
        if (_ownTurn && !muted) {
          voice.feed(msg['text'].toString());
          _fed += msg['text'].toString().length;
        }
      case 'done':
        if (_recovering) {
          _recover(finalTry: true);
          break;
        }
        _asked = null;
        busy = false;
        tool = null;
        _syncAlarms(); // this turn may have set or cancelled a reminder
        if (_ownTurn && msg['speak'] != false) voice.end();
      case 'error':
        _recovering = false;
        _recoverTimer?.cancel();
        _asked = null;
        messages.last.text = msg['message'].toString();
        caption = messages.last.text;
        busy = false;
        tool = null;
        voice.stopSpeaking();
      case 'note':
        // A background research report, finished while sir did other things.
        messages.add(Message('assistant', text: msg['text'].toString()));
        caption = msg['text'].toString();
        say("Your research is ready, sir: "
            "${msg['title'].toString().replaceFirst(RegExp(r'^Research:\s*'), '')}.");
      case 'reminder':
        messages.add(Message('reminder', text: msg['text'].toString()));
        caption = 'REMINDER // ${msg['text']}';
        heard = '';
        say('Reminder, sir. ${msg['text']}');
    }
    notifyListeners();
  }

  void send(String text) {
    text = text.trim();
    // The strip is on this Wi-Fi: the phone tells it directly, laptop or no laptop.
    // Not while the laptop is showing him off to guests: it must see each line to give them the next one.
    final before = _saidBefore;
    final show = link != LinkMode.solo && before.isNotEmpty && inShow(before.last);
    final light = !show && (Wled.instance.inRange || link == LinkMode.solo) ? wanted(text, before) : null;
    if (text.isEmpty || !connected || busy) return;
    final own = light != null
        ? () => Wled.instance.reply(light.$1, light.$2)
        : show ? null : _phoneCan(text);
    voice.stopSpeaking();
    _ownTurn = true;
    if (!muted) voice.begin();
    messages
      ..add(Message('user', text: text))
      ..add(Message('assistant'));
    heard = text;
    caption = '';
    _stream = '';
    _asked = text;
    _fed = 0;
    busy = true;
    error = null;
    if (own != null) {
      _byPhone(text, light != null ? 'light_strip' : 'phone', own, ++_soloTurn);
    } else {
      _sendRaw({'message': text});
    }
    notifyListeners();
  }

  /// What was said before, so "change it to default" can mean the lights.
  List<String> get _saidBefore => [
        for (final m in messages)
          if ((m.role == 'user' || m.role == 'assistant') && m.text.isNotEmpty) m.text,
      ];

  /// What the phone does itself for [text], laptop or no laptop; null leaves it to Jarvis.
  Future<String> Function()? _phoneCan(String text) {
    final solo = Solo.instance, phone = Phone.instance;
    final asked = routine(text);
    if (asked != null) {
      // More than the phone can do ("make the lights follow my screen"), or not kept here: the laptop's.
      final mine = asked.$1 == 'make' || asked.$1 == 'taken' || solo.hasRoutine(asked.$2);
      if (!laptopHere || (asked.$1 != 'bad' && mine)) return () => solo.routineReply(asked);
      if (asked.$1 == 'bad') solo.dropRoutine(asked.$2); // or the old one here would answer to the phrase
      return null;
    }
    final saved = solo.routineFor(text);
    if (saved != null) return () => _runRoutine(saved);
    if (asksForUpdate(text)) return () => Update.instance.run((_) {});
    if (allowsPilot(text)) return phone.allow;
    // With the laptop here, the brief is his: it has the live calendar.
    if (link == LinkMode.solo && asksForBrief(text)) return solo.morning;
    final task = pilotTask(text, phone.apps);
    // Without Pilot in this build, "use Calculator to ..." is the laptop's when it is here.
    if (task != null && (phone.pilot || !laptopHere)) return () => phone.fly(task, Setup.instance.groq);
    final step = parse(text);
    if (phone.can(step)) return () => phone.run(step!);
    // Music plays on the laptop when it is here, so only the lone phone is told.
    final music = link == LinkMode.solo ? player(text) : null;
    return music == null ? null : () => phone.run(music);
  }

  Future<String> _runRoutine(List<String> steps) async {
    final said = <String>[];
    // Opening an app puts Jarvis behind it, so that comes last.
    final order = [...steps.where((s) => parse(s)?.$1 != 'open'), ...steps.where((s) => parse(s)?.$1 == 'open')];
    for (final s in order) {
      final step = parse(s) ?? player(s);
      final light = step == null ? wanted(s) : null;
      said.add(step != null
          ? await Phone.instance.run(step)
          : light != null ? await Wled.instance.reply(light.$1, light.$2) : "I couldn't do: $s.");
    }
    return said.join(' ').replaceAll(RegExp(r',? sir(?=\.)(?!\.$)'), '');
  }

  Future<void> _byPhone(String text, String tool, Future<String> Function() act, int turn) async {
    _onMessage(jsonEncode({'type': 'tool', 'tool': tool}));
    final said = await act();
    await Solo.instance.note(text, said);
    if (turn != _soloTurn || _closed) return;
    _onMessage(jsonEncode({'type': 'token', 'text': said}));
    _onMessage(jsonEncode({'type': 'done'}));
    if (laptopHere) Api.instance.handOver(); // so the laptop knows what was said here
  }

  Future<void> clearChat() async {
    try {
      await Api.instance.clearHistory();
      messages.clear();
      heard = '';
      caption = '';
      notifyListeners();
    } catch (_) {}
  }

  void _onSpeakingChanged(bool v) {
    speaking = v;
    notifyListeners();
  }

  void say(String text) {
    if (muted || text.trim().isEmpty) return;
    voice.say(text);
  }

  void stopSpeaking() => voice.stopSpeaking();

  void toggleMute() {
    muted = !muted;
    if (muted) stopSpeaking();
    notifyListeners();
  }

  // ── microphone: on only between a tap and the end of the sentence ─────────
  Future<void> toggleListening() async {
    error = null;
    if (listening) return finishListening();
    if (speaking) stopSpeaking();
    try {
      // The same recorder on both links; only smaller on Bluetooth.
      await voice.startListening(
          onSilence: finishListening, compact: link != LinkMode.wifi);
      listening = true;
    } catch (e) {
      error = e.toString().replaceFirst('Exception: ', '');
    }
    notifyListeners();
  }

  Future<void> finishListening() async {
    if (!listening) return;
    listening = false;
    notifyListeners();
    try {
      final audio = await voice.stopListening();
      if (audio == null) return;
      _transcribing = true;
      final String text;
      try {
        text = await Api.instance.listen(audio, format: voice.format);
      } finally {
        _transcribing = false;
      }
      if (text.isEmpty) {
        error = "I didn't catch that, sir.";
        say("Sorry, I didn't catch that, sir.");
      } else {
        send(text);
      }
    } catch (e) {
      error = isUnreachable(e) || e.toString().contains('upload failed')
          ? "I couldn't reach the laptop just then, sir. Please say that again."
          : e.toString().replaceFirst('Exception: ', '');
    }
    notifyListeners();
  }

  Future<void> cancelListening() async {
    listening = false;
    await voice.stopListening();
    notifyListeners();
  }

  @override
  void dispose() {
    _closed = true;
    Wled.instance
      ..stop()
      ..removeListener(notifyListeners);
    _retry?.cancel();
    _upgrade?.cancel();
    Api.instance.link.ble.disconnect();
    Api.instance.link.remote.disconnect();
    _sub?.cancel();
    _ch?.sink.close();
    voice.dispose();
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }
}
