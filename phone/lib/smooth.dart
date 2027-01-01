// smooth.dart: watches how smoothly the phone really draws Jarvis. If it cannot keep up he is
// drawn with fewer lines until it can, and the figures go to the laptop's
// data/logs/phone_perf.log, so a complaint about lag can be checked, not guessed at.
//
// At one picture a second that is two and a half minutes, so the phone that needed help most never
// got it. It now looks every 2.5 seconds, however few pictures there were.
//
import 'dart:math' as math;
import 'dart:ui';

import 'package:flutter/scheduler.dart';

import 'api.dart';

const kVersion = '3.5.14'; // the same as pubspec.yaml (checked by a test)

class Smooth {
  Smooth._();
  static final instance = Smooth._();

  final keeper = Keeper();

  /// 0 everything, 1 without the glow, 2 half the filaments as well, 3 a quarter.
  int get thin => keeper.level;
  int _sent = 0, _windows = 0, _pictures = 0;
  double _time = 0, _worst = 0;
  bool _allBusy = true;
  bool _on = false;
  final _work = <double>[];
  final _waiting = <String>[];

  void start() {
    if (_on) return;
    _on = true;
    SchedulerBinding.instance.addTimingsCallback(_take);
  }

  void stop() {
    if (_on) SchedulerBinding.instance.removeTimingsCallback(_take);
    _on = false;
  }

  void _take(List<FrameTiming> t) {
    for (final f in t) {
      _work.add(math.max(f.buildDuration.inMicroseconds, f.rasterDuration.inMicroseconds) / 1000);
    }
    if (_work.length > 600) _work.removeRange(0, _work.length - 600);
  }

  /// Called for every picture of him, with the seconds since the one before.
  /// [busy]: he meant to draw it on the very next screen frame.
  void picture(double since, String state, bool busy) {
    if (!_on) return;
    _pictures++;
    _allBusy = _allBusy && busy;
    _time += since;
    _worst = math.max(_worst, since);
    if (_time < 2.5) return;
    final fps = _pictures / _time, before = thin;
    final mean = _work.isEmpty ? 0.0 : _work.reduce((a, b) => a + b) / _work.length;
    // The first look is while the app is still opening, when everything is slow.
    if (_windows++ > 0) keeper.look(fps, _allBusy);
    if (_sent + _waiting.length < 12 || (thin != before && _sent + _waiting.length < 60)) {
      final hz = PlatformDispatcher.instance.displays.isEmpty ? 0.0 : PlatformDispatcher.instance.displays.first.refreshRate;
      _waiting.add('$kVersion $state${_allBusy ? '' : ' (part quiet)'} fps ${fps.toStringAsFixed(1)} of ${hz.toStringAsFixed(0)}, '
          'work ${mean.toStringAsFixed(1)} ms, worst gap ${(_worst * 1000).toStringAsFixed(0)} ms, detail $before>$thin');
    }
    _pictures = 0;
    _allBusy = true;
    _time = _worst = 0;
    _work.clear();
    _send();
  }

  bool _sending = false;
  Future<void> _send() async {
    if (_sending) return;
    _sending = true;
    while (_waiting.isNotEmpty && await Api.instance.perf(_waiting.first)) {
      _waiting.removeAt(0);
      _sent++;
    }
    _sending = false; // no laptop yet: kept, and tried again at the next look
  }
}

/// Decides how much of him to draw, from the frame rate alone.
class Keeper {
  int level = 0;
  int _slow = 0, _good = 0, _patience = 3;

  /// One look: [fps] over the last 2.5 seconds; [busy] if he was drawn flat out all of it.
  /// (When he is quiet 30 a second is what was asked for, so that is not slow.)
  void look(double fps, bool busy) {
    if (fps < 8) {
      // "1 frame per second". No waiting for a second look.
      if (level < 3) _patience = math.min(48, _patience * 2);
      level = 3;
      _slow = _good = 0;
      return;
    }
    if (fps < (busy ? 40 : 22)) {
      _good = 0;
      if (++_slow < 2 || level == 3) return;
      level++;
      _slow = 0;
      _patience = math.min(48, _patience * 2); // next time, wait longer before putting it back
      return;
    }
    _slow = 0;
    if (level == 0 || fps < (busy ? 50 : 26)) return;
    if (++_good < _patience) return;
    level--;
    _good = 0;
  }
}
