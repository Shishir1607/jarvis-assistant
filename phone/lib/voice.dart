// voice.dart — the phone's microphone and speaker.
//
// The microphone is opened by a tap and closed when sir stops talking (or taps
// again, or leaves the app). The recording is transcribed on the laptop and the
// reply is spoken in the laptop's voice — on Wi-Fi and on Bluetooth alike. Its
// live level drives the HUD's iris.
//
// One path for both links: Now the only difference is the size of the recording: on Bluetooth it is
// compressed (AAC), because the link is slower than Wi-Fi. Same recorder, same sounds, same silence
// detection, same laptop recogniser, same laptop voice.
import 'dart:async';
import 'dart:io';
import 'dart:math' as math;

import 'package:audioplayers/audioplayers.dart';
import 'package:flutter/foundation.dart';
import 'package:path_provider/path_provider.dart';
import 'package:record/record.dart';

// Quiet this long ends the turn. 900 ms cut sir off at a natural pause:
const _silenceMs = 1400;
const _minSpeechMs = 400; // ignore a stray click
const _speechLevel = 0.035; // amplitude above this counts as speech
const _maxTurn = Duration(seconds: 30);

class Voice {
  // Created on first use: nothing touches the audio hardware until sir taps.
  AudioRecorder? _r;
  AudioPlayer? _p;
  AudioRecorder get _rec => _r ??= AudioRecorder();
  AudioPlayer get _player => _p ??= AudioPlayer();
  final level = ValueNotifier<double>(0); // 0..1, what the HUD shows

  StreamSubscription<Amplitude>? _amp;
  Timer? _cap;
  String? _path;
  bool _recording = false;
  bool _compact = false;

  /// The format of the last recording: 'wav' (Wi-Fi) or 'm4a' (Bluetooth).
  String get format => _compact ? 'm4a' : 'wav';

  int _spokeMs = 0;

  /// Record until sir stops talking. [compact] records AAC instead of WAV, a
  /// tenth of the size, for the Bluetooth link; everything else is identical.
  Future<void> startListening(
      {required Future<void> Function() onSilence, bool compact = false}) async {
    if (!await _rec.hasPermission()) {
      throw Exception('Microphone permission refused — allow it in Settings › Apps › Jarvis.');
    }
    await stopSpeaking();
    _compact = compact;
    final dir = await getTemporaryDirectory();
    _path = '${dir.path}/turn.$format';
    await _rec.start(
      RecordConfig(
        encoder: compact ? AudioEncoder.aacLc : AudioEncoder.wav,
        sampleRate: 16000,
        numChannels: 1,
        bitRate: compact ? 32000 : 128000,
        // manageBluetooth defaults to true: it opens a Bluetooth headset call
        // link, and with Phone Link the laptop IS that headset, so each turn
        // rang through the laptop as a call and recorded the laptop's far-off
        // microphone. Off: the phone's own microphone, as before.
        androidConfig: const AndroidRecordConfig(manageBluetooth: false),
      ),
      path: _path!,
    );
    _recording = true;

    var quietMs = 0;
    _spokeMs = 0;
    _amp = _rec.onAmplitudeChanged(const Duration(milliseconds: 100)).listen((a) {
      final v = a.current.isFinite ? math.pow(10, a.current / 20).toDouble() : 0.0;
      level.value = v;
      if (v > _speechLevel) {
        _spokeMs += 100;
        quietMs = 0;
      } else {
        quietMs += 100;
        if (_spokeMs >= _minSpeechMs && quietMs >= _silenceMs) onSilence();
      }
    });
    _cap = Timer(_maxTurn, onSilence);
  }

  /// Stop recording; returns the audio, or null if nothing was recorded.
  Future<Uint8List?> stopListening() async {
    _cap?.cancel();
    await _amp?.cancel();
    _amp = null;
    level.value = 0;
    if (!_recording) return null;
    _recording = false;
    final path = await _rec.stop();
    if (path == null) return null;
    final f = File(path);
    if (!await f.exists()) return null;
    final bytes = await f.readAsBytes();
    await f.delete();
    // Under ~0.1 s is a mis-tap (WAV is ~32 KB a second, AAC ~4 KB).
    return bytes.length > (_compact ? 1000 : 4000) ? bytes : null;
  }

  // ── speaking as the reply streams ──────────────────────────────────────────
  // Speech used to wait for the whole reply and then synthesise all of it:
  // 5–10 s of silence after the text appeared. Now the stream is cut into
  // sentences as it arrives; each is synthesised as soon as it is complete
  // (a few ahead) and played in order.
  static const _prefetch = 3;
  // Set by Session so this file needs no knowledge of the API.
  Future<Uint8List?> Function(String text)? fetchSpeech;
  void Function(bool speaking)? onSpeaking;

  final _cutter = Cutter();
  final _code = CodeFilter();
  final _queue = <_Line>[];
  bool _playing = false, _open = false;
  int _gen = 0;
  Completer<void>? _cut;

  bool get speaking => _open || _playing || _queue.isNotEmpty;
  void _report() => onSpeaking?.call(speaking);

  /// A reply that will arrive in pieces.
  void begin() {
    _code.reset();
    _open = true;
    _report();
  }

  void feed(String text) {
    _enqueue(_cutter.push(_code.push(text)));
  }

  /// The reply is complete: say what is left.
  void end() {
    _enqueue(_cutter.push(_code.push('', flush: true), last: true));
    // A reply that was only code: say where it is instead of staying silent.
    if (_code.saw && _spokenCount == 0) {
      _enqueue([Piece("Here's the code, sir. It's on your screen.", false)]);
    }
    _open = false;
    _report();
  }

  /// Say a whole piece of text (the brief, a reminder).
  void say(String text) {
    begin();
    feed(text);
    end();
  }

  Future<void> stopSpeaking() async {
    _code.reset();
    _gen++;
    _queue.clear();
    _cutter.reset();
    _open = false;
    _spokenCount = 0;
    if (_cut != null && !_cut!.isCompleted) _cut!.complete();
    await _p?.stop();
    _playing = false;
    _report();
  }

  int _spokenCount = 0;   // reset each turn in stopSpeaking()

  void _enqueue(List<Piece> pieces) {
    if (pieces.isEmpty || fetchSpeech == null) return;
    for (final p in pieces) {
      _queue.add(_Line(p.text, p.pause));
      _spokenCount++;
    }
    _prefetchAhead();
    _pump();
  }

  void _prefetchAhead() {
    for (final l in _queue.take(_prefetch)) {
      l.audio ??= fetchSpeech!(l.text).catchError((_) => null);
    }
  }

  Future<void> _pump() async {
    if (_playing) return;
    _playing = true;
    _report();
    final my = _gen;
    while (_queue.isNotEmpty && my == _gen) {
      final line = _queue.first;
      line.audio ??= fetchSpeech!(line.text).catchError((_) => null);
      var bytes = await line.audio!;
      if (my != _gen) break;
      if (bytes == null) {
        // Fetched just as the link changed (Wi-Fi gone, Bluetooth coming up):
        // one more try a moment later, rather than silently skipping it.
        await Future.delayed(const Duration(milliseconds: 2500));
        if (my != _gen) break;
        bytes = await fetchSpeech!(line.text).catchError((_) => null);
        if (my != _gen) break;
      }
      _queue.removeAt(0);
      _prefetchAhead();
      if (bytes == null) continue;
      if (line.pause) await Future.delayed(const Duration(milliseconds: 380)); // before the next point
      if (my != _gen) break;
      _cut = Completer<void>();
      final done = _player.onPlayerComplete.first;
      try {
        await _player.play(BytesSource(bytes, mimeType: 'audio/mpeg'));
        await Future.any([done, _cut!.future]);
      } catch (_) {/* a sentence that won't play is skipped */}
    }
    if (my == _gen) {
      _playing = false;
      _report();
    }
  }

  void dispose() {
    _cap?.cancel();
    _amp?.cancel();
    _r?.dispose();
    _p?.dispose();
  }
}

/// Takes the code out of a streamed reply before it is spoken. The speaker cuts the stream
/// into sentences, so a piece from the middle of a code block has no ``` in it and used to be
/// read aloud. This keeps state across chunks: what sits between fences is dropped.
class CodeFilter {
  bool _inCode = false, saw = false;
  String _hold = '';

  void reset() {
    _inCode = false;
    saw = false;
    _hold = '';
  }

  String push(String chunk, {bool flush = false}) {
    var s = _hold + chunk;
    var out = '';
    _hold = '';
    while (true) {
      final i = s.indexOf('```');
      if (i < 0) break;
      if (!_inCode) out += '${s.substring(0, i)}\n';
      s = s.substring(i + 3);
      _inCode = !_inCode;
      if (_inCode) saw = true;
    }
    if (!flush) {
      final m = RegExp(r'`{1,2}$').firstMatch(s);
      if (m != null) {
        _hold = m.group(0)!;
        s = s.substring(0, m.start);
      }
    }
    if (!_inCode) out += s;
    return out;
  }
}

class _Line {
  _Line(this.text, this.pause);
  final String text;
  final bool pause;
  Future<Uint8List?>? audio;
}

/// What should be said aloud: no markdown, code, tables or raw links. Every line ends like a
/// sentence: headlines have no full stop, and two of them were read as one.
String speakable(String text) => text
    .replaceAll(RegExp(r'```[\s\S]*?```'), ' ')
    .replaceAll(RegExp(r'```[\s\S]*$'), ' ')
    .split('\n')
    .where((l) => !l.trimLeft().startsWith('|'))
    .join('\n')
    .replaceAllMapped(RegExp(r'\[([^\]]+)\]\([^)]+\)'), (m) => m[1]!)
    .replaceAll(RegExp(r'https?://\S+'), 'the link on screen')
    .replaceAll(RegExp(r'^\s*[-•*]\s+', multiLine: true), '')
    .replaceAll(RegExp(r'[*_`#>]'), '')
    .split('\n')
    .map((l) => l.trim())
    .where((l) => l.isNotEmpty)
    .map((l) => RegExp(r'''[.!?…,:;—-]["'”’)\]]*$''').hasMatch(l) ? l : '$l.')
    .join(' ')
    .replaceAll(RegExp(r'\s+'), ' ')
    .trim();

class Piece {
  const Piece(this.text, this.pause);
  final String text;
  final bool pause; // a new point of a list starts here
}

/// Cuts a streamed reply into pieces to say. The same rules as frontend/src/speech.js.
class Cutter {
  // The first piece is spoken as soon as a few words land, so Jarvis starts talking in under a
  // second; later ones break only on sentence-ends, and join "Dr." to what follows.
  static const _firstChunk = 18, _minChunk = 40;
  static final _point = RegExp(r'^\s*(?:[-•*]|\d{1,2}[.)])\s+');
  static final _number = RegExp(r'^\s*\d{1,2}[.)]\s+$');
  String _buf = '', _pending = '';
  int _count = 0;
  bool _atPoint = false;

  void reset() {
    _buf = _pending = '';
    _count = 0;
    _atPoint = false;
  }

  List<Piece> push(String text, {bool last = false}) {
    final out = <Piece>[];
    void emit(String raw) {
      final t = speakable(raw);
      if (t.isNotEmpty) {
        out.add(Piece(t, _atPoint && _count > 0));
        _count++;
      }
      _atPoint = false;
    }

    _buf += text;
    // Hold back an unfinished ``` block until it closes.
    final usable = '```'.allMatches(_buf).length.isOdd ? _buf.substring(0, _buf.lastIndexOf('```')) : _buf;
    final keep = _buf.substring(usable.length);
    final splitter = _count == 0
        ? RegExp(r'''[.!?…,:;—]["')\]]*\s+|\n+''')
        : RegExp(r'''[.!?…]+["')\]]*\s+|\n+''');
    final minLen = _count == 0 ? _firstChunk : _minChunk;
    var start = 0;
    for (final m in splitter.allMatches(usable)) {
      final part = usable.substring(start, m.end), fresh = _pending.trim().isEmpty;
      if (fresh && _number.hasMatch(part)) continue; // "1. " is not a sentence
      if (fresh && _point.hasMatch(part)) _atPoint = true;
      _pending += part;
      start = m.end;
      // The end of a point is always the end of a piece, however short the headline.
      final pointOver = m[0]!.contains('\n') && (_atPoint || _point.hasMatch(_pending) || _point.hasMatch(usable.substring(m.end)));
      if (_pending.trim().length >= minLen || pointOver) {
        emit(_pending);
        _pending = '';
      }
    }
    _buf = usable.substring(start) + keep;
    if (last) {
      if (_pending.trim().isEmpty && _point.hasMatch(_buf)) _atPoint = true;
      emit(_pending + _buf);
      _pending = _buf = '';
    }
    return out;
  }
}
