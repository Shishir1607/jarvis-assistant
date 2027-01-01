// reactor.dart:
//
// The same light as the laptop (frontend/src/hologram.js): a white-hot core, frayed amber
// filaments, broken outer rings, and points that form what he is talking about.
//
// "it is moving 1 frame per second". Every line used to be worked out again on the phone's
// processor for each picture, and to save battery he was drawn 15 and then 6 times a second, which
// looks like lag. Now each bundle of lines is built once and the graphics chip turns it, and he is
// either drawn smoothly or glides to a stop, never in between: listening, thinking, speaking every
// screen frame quiet 30 a second, steady quiet for a minute slows to a stop over two seconds; a
// touch or a word wakes him
import 'dart:async';
import 'dart:math' as math;
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter/scheduler.dart';

import 'session.dart';
import 'smooth.dart';

const _dots = 1500, _tau = math.pi * 2;

/// Milliseconds until the next picture: 0 is the next screen frame, null is not at all.
/// 28 ms lands on every second frame of a 60 Hz screen, every third of 90, every fourth of 120.
int? frameGap({required bool busy, required bool visible, required bool resting}) =>
    !visible || (resting && !busy) ? null : (busy ? 0 : 28);

/// What he is doing has a colour, the same as on the laptop and the light strip: amber when quiet, blue
/// listening, a darker ember thinking, bright gold speaking. He is drawn in amber and turned by this: each row says
/// how much red, green and blue goes into the new red, green and blue.
const _amber = <double>[1, 0, 0, 0, 1, 0, 0, 0, 1];
@visibleForTesting
List<double> hueFor(HudState s) => switch (s) {
      HudState.listening => const [0, 0, .55, 0, .75, 0, 1, 0, 0],
      HudState.thinking => const [.85, 0, 0, 0, .42, 0, 0, 0, .12],
      HudState.speaking => const [1, 0, 0, .18, 1.1, 0, .05, 0, 1.1],
      _ => _amber,
    };

/// His own clock, for the dust behind him: it moves, slows and stops exactly when he does.
final dustClock = ValueNotifier<double>(0);

/// "add some particles moving"), so he is not alone in the dark: nearer motes bigger and faster,
/// warm in the middle, blue at the corners.
class Dust extends StatelessWidget {
  const Dust({super.key});

  @override
  Widget build(BuildContext context) =>
      IgnorePointer(child: RepaintBoundary(child: CustomPaint(size: Size.infinite, painter: DustPainter(dustClock))));
}

@visibleForTesting
class DustPainter extends CustomPainter {
  DustPainter(this.clock) : super(repaint: clock);
  final ValueNotifier<double> clock;
  static const count = 90;
  static final _seed = () {
    final r = math.Random(11);
    return Float32List.fromList([for (var i = 0; i < count * 4; i++) r.nextDouble()]);
  }();
  static final _at = Float32List(count * 4), _col = Int32List(count);
  static final _rect = Float32List.fromList([for (var i = 0; i < count; i++) ...[0.0, 0.0, 32.0, 32.0]]);
  static final _ink = Paint()..blendMode = BlendMode.plus;

  @override
  void paint(Canvas canvas, Size size) {
    if (size.isEmpty || Smooth.instance.thin >= 2) return; // a slow phone keeps its strength for him
    final t = clock.value;
    for (var i = 0; i < count; i++) {
      final a = _seed[i * 4], b = _seed[i * 4 + 1], c = _seed[i * 4 + 2], d = _seed[i * 4 + 3];
      final near = .25 + c * c;
      final x = (a + t * .012 * near * (d - .35) + .02 * math.sin(t * .23 + d * 40)) % 1.0 * 1.1 - .05;
      final y = (b - t * .012 * near + .02 * math.sin(t * .31 + c * 50)) % 1.0 * 1.1 - .05;
      final k = (1.4 + 4.2 * near) / 32, far = ((math.sqrt((x - .5) * (x - .5) + (y - .5) * (y - .5)) - .25) / .4).clamp(0.0, 1.0);
      final light = (.55 + .45 * math.sin(t * (.5 + d * 1.3) + c * 60)) * (.16 + .5 * near);
      _at[i * 4] = k;
      _at[i * 4 + 1] = 0;
      _at[i * 4 + 2] = x * size.width - k * 16;
      _at[i * 4 + 3] = y * size.height - k * 16;
      _col[i] = (light.clamp(0.0, 1.0) * 255).toInt() << 24 |
          (255 - 125 * far).toInt() << 16 | 160 << 8 | (62 + 193 * far).toInt();
    }
    canvas.drawRawAtlas(_spark, _at, _rect, _col, BlendMode.modulate, null, _ink);
  }

  @override
  bool shouldRepaint(covariant DustPainter old) => false;
}

class Reactor extends StatefulWidget {
  const Reactor({super.key, required this.state, required this.level, required this.size, this.shape = 'home'});
  final HudState state;
  final ValueNotifier<double> level;
  final double size;
  final String shape; // home, chip, globe, slides, smile, or words to spell, e.g. 10:30

  @override
  State<Reactor> createState() => _ReactorState();
}

class _ReactorState extends State<Reactor> with WidgetsBindingObserver {
  late final Light _light = Light();
  final _redraw = ValueNotifier(0);
  Timer? _timer;
  bool _woken = true, _asked = false, _going = false, _busy = false, _visible = true;
  Duration _last = Duration.zero, _active = Duration.zero;
  double _pace = 1; // how fast he moves: eased to 0 before he is left still

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    GestureBinding.instance.pointerRouter.addGlobalRoute(_touched);
    if (widget.shape != 'home') _light.become(widget.shape);
    _ask();
  }

  @override
  void didUpdateWidget(Reactor old) {
    super.didUpdateWidget(old);
    if (old.shape != widget.shape) _light.become(widget.shape);
    if (old.shape != widget.shape || old.state != widget.state || old.size != widget.size) _wake();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState s) {
    _visible = s == AppLifecycleState.resumed || s == AppLifecycleState.inactive;
    _going = false; // time spent in another app is not a slow picture
    if (_visible) _wake();
  }

  void _touched(PointerEvent e) {
    if (e is PointerDownEvent) _wake();
  }

  void _wake() {
    _timer?.cancel();
    _woken = true;
    _ask();
  }

  void _ask() {
    if (_asked || !mounted) return;
    _asked = true;
    SchedulerBinding.instance.scheduleFrameCallback(_frame);
  }

  void _frame(Duration now) {
    _asked = false;
    if (!mounted) return;
    final since = (now - _last).inMicroseconds / 1e6;
    final dt = since > .25 ? .016 : since.clamp(0.0, .05); // after a pause he carries on, no jump
    if (_going) Smooth.instance.picture(since, widget.state.name, _busy); // only gaps he meant to fill
    _last = now;
    final s = widget.state;
    final busy = s == HudState.listening || s == HudState.thinking || s == HudState.speaking || _light.moving;
    if (busy || _woken) _active = now;
    _woken = false;
    final rest = !busy && (now - _active).inSeconds >= 60;
    _pace += ((rest ? 0 : 1) - _pace) * math.min(1, dt * (rest ? 1.6 : 5));
    _light.step(dt, _pace, s, widget.level.value);
    _redraw.value++;
    dustClock.value = _light._t;
    final gap = frameGap(busy: busy, visible: _visible, resting: rest && _pace < .02);
    _going = gap != null;
    _busy = gap == 0;
    if (gap == null) return;
    if (gap == 0) return _ask();
    _timer = Timer(Duration(milliseconds: gap), _ask);
  }

  @override
  void dispose() {
    _timer?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    GestureBinding.instance.pointerRouter.removeGlobalRoute(_touched);
    _light.dispose();
    _redraw.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => RepaintBoundary(
        child: CustomPaint(size: Size.square(widget.size), painter: _Painter(_light, _redraw)),
      );
}

/// Thin four-cornered strips, coloured, ready for the graphics chip in one go.
class _Strips {
  _Strips(int n)
      : xy = Float32List(n * 8),
        col = Int32List(n * 4),
        index = Uint16List(n * 6) {
    for (var i = 0; i < n; i++) {
      final v = i * 4, k = i * 6;
      index[k] = v;
      index[k + 1] = index[k + 3] = v + 1;
      index[k + 2] = index[k + 4] = v + 2;
      index[k + 5] = v + 3;
    }
  }
  final Float32List xy;
  final Int32List col;
  final Uint16List index;
  int n = 0;

  void add(double x1, double y1, double x2, double y2, double w, int argb) {
    var nx = y1 - y2, ny = x2 - x1;
    final l = math.sqrt(nx * nx + ny * ny) + 1e-9;
    nx = nx / l * w;
    ny = ny / l * w;
    final i = n * 8, c = n * 4;
    xy[i] = x1 + nx;
    xy[i + 1] = y1 + ny;
    xy[i + 2] = x1 - nx;
    xy[i + 3] = y1 - ny;
    xy[i + 4] = x2 + nx;
    xy[i + 5] = y2 + ny;
    xy[i + 6] = x2 - nx;
    xy[i + 7] = y2 - ny;
    col[c] = col[c + 1] = col[c + 2] = col[c + 3] = argb;
    n++;
  }

  ui.Vertices done() => ui.Vertices.raw(ui.VertexMode.triangles, Float32List.sublistView(xy, 0, n * 8),
      colors: Int32List.sublistView(col, 0, n * 4), indices: Uint16List.sublistView(index, 0, n * 6));
}

/// One soft round spark.
final ui.Image _spark = () {
  final rec = ui.PictureRecorder();
  Canvas(rec).drawCircle(
      const Offset(16, 16),
      16,
      Paint()
        ..shader = ui.Gradient.radial(const Offset(16, 16), 16,
            const [Color(0xFFFFFFFF), Color(0xF0FFFFFF), Color(0x40FFFFFF), Color(0x00FFFFFF)], const [0, .35, .7, 1]));
  final p = rec.endRecording();
  final img = p.toImageSync(32, 32);
  p.dispose();
  return img;
}();

/// The light that bleeds off a line (the laptop's bloom): a wide band, bright along the middle
/// and nothing at its edges. Built once like the lines, so it costs the processor nothing.
class _Halo {
  final xy = <double>[];
  final col = <int>[], index = <int>[];

  /// [a1], [a2]: how strong it is at each end, so a filament's glow fades out where it ends.
  void add(double x1, double y1, double x2, double y2, double w, int rgb, double a1, double a2) {
    var nx = y1 - y2, ny = x2 - x1;
    final l = math.sqrt(nx * nx + ny * ny) + 1e-9, v = xy.length ~/ 2;
    nx = nx / l * w;
    ny = ny / l * w;
    xy.addAll([x1 + nx, y1 + ny, x1, y1, x1 - nx, y1 - ny, x2 + nx, y2 + ny, x2, y2, x2 - nx, y2 - ny]);
    final c = rgb & 0xFFFFFF, c1 = (a1 * 255).toInt() << 24 | c, c2 = (a2 * 255).toInt() << 24 | c;
    col.addAll([c, c1, c, c, c2, c]);
    index.addAll([v, v + 1, v + 3, v + 1, v + 3, v + 4, v + 1, v + 2, v + 4, v + 2, v + 4, v + 5]);
  }

  ui.Vertices done() => ui.Vertices.raw(ui.VertexMode.triangles, Float32List.fromList(xy),
      colors: Int32List.fromList(col), indices: Uint16List.fromList(index));
}

/// One flat bundle of filaments that turns together: its own tilt and speed. Built once.
class _Group {
  _Group(this.tx, this.tz, this.speed, this.kind, this.lines, this.halo);
  final double tx, tz, speed;
  final int kind; // 0 filaments, 1 broken ring, 2 spokes of the core
  final ui.Vertices lines, halo;
  final matrix = Float64List(16);
  double strength = 0;
}

@visibleForTesting
class Light {
  Light() {
    final r = math.Random(7);
    double g2() => (r.nextDouble() + r.nextDouble() + r.nextDouble() - 1.5) / 1.5;
    var halo = _Halo();
    void group(double tx, double tz, double sp, int kind, int most, void Function(_Strips) fill) {
      final s = _Strips(most);
      halo = _Halo();
      fill(s);
      _groups.add(_Group(tx, tz, sp, kind, s.done(), halo.done()));
    }

    void line(_Strips s, double r1, double a1, double r2, double a2, double seed, int kind, [int at = -1, int of = 0]) {
      final m = r.nextDouble() * .45 + seed * .55, a = kind == 2 ? .9 : .45 + .55 * r.nextDouble();
      final green = kind == 2 ? 184 : (61 + 97 * m).toInt(), blue = kind == 2 ? 77 : (5 + 38 * m).toInt();
      final x1 = math.cos(a1) * r1, y1 = math.sin(a1) * r1, x2 = math.cos(a2) * r2, y2 = math.sin(a2) * r2;
      final rgb = 0xFF0000 | green << 8 | blue;
      s.add(x1, y1, x2, y2, .0046, (a * 255).toInt() << 24 | rgb);
      if (at < 0) return; // the small ticks on the rings: their ring glows for them
      final g = kind == 2 ? .20 : .17;
      halo.add(x1, y1, x2, y2, kind == 2 ? .035 : .042, rgb, at == 0 ? 0 : g, at == of - 1 ? 0 : g);
    }

    for (var o = 0; o < 30; o++) {
      group(r.nextDouble() * math.pi, r.nextDouble() * math.pi, (r.nextDouble() - .5) * .9, 0, 120, (s) {
        for (var k = 0; k < 13; k++) {
          var pr = .62 + g2() * .19;
          final a = r.nextDouble() * _tau, len = .12 + math.pow(r.nextDouble(), 2) * 1.5, sd = r.nextDouble();
          for (var i = 0; i < 9; i++) {
            final r2 = pr + (r.nextDouble() - .5) * .014;
            line(s, pr, a + len * i / 9, r2, a + len * (i + 1) / 9, sd, 0, i, 9);
            pr = r2;
          }
        }
      });
    }
    const rings = [
      [.12, .1, .5], [1.35, .25, -.4], [.75, 1.1, .33], [2.2, .5, -.55], [1.7, 1.4, .45], [.4, 2.3, -.3], [1.1, 2.7, .6],
    ];
    for (var o = 0; o < rings.length; o++) {
      group(rings[o][0], rings[o][1], rings[o][2], 1, 460, (s) {
        final rr = .86 + o * .03;
        var gap = 0;
        for (var k = 0; k < 230; k++) {
          if (gap > 0) {
            gap--;
            continue;
          }
          if (r.nextDouble() < .03) gap = 5 + r.nextInt(18);
          final a = k / 230 * _tau, h = r.nextDouble() < .12 ? .075 : .014 + r.nextDouble() * .034;
          line(s, rr, a, rr + h, a, r.nextDouble(), 1);
        }
        for (final e in const [-.018, 0.0, .085, .1]) {
          for (var c = 0; c < 4; c++) {
            final a = r.nextDouble() * _tau, len = .35 + r.nextDouble() * 1.1, sd = r.nextDouble();
            for (var i = 0; i < 14; i++) {
              line(s, rr + e, a + len * i / 14, rr + e, a + len * (i + 1) / 14, sd, 1, i, 14);
            }
          }
        }
      });
    }
    for (var o = 0; o < 10; o++) {
      group(r.nextDouble() * math.pi, r.nextDouble() * math.pi, .2, 2, 60, (s) {
        for (var k = 0; k < 12; k++) {
          var a = r.nextDouble() * _tau, q = .06 + r.nextDouble() * .08;
          final e = (.33 + r.nextDouble() * .4 - q) / 5, sd = r.nextDouble();
          for (var i = 0; i < 5; i++) {
            final a2 = a + (r.nextDouble() - .45) * .22;
            line(s, q, a, q + e, a2, sd, 2, i, 5);
            a = a2;
            q += e;
          }
        }
      });
    }
    for (var i = 0; i < _dots; i++) {
      _dotSeed[i] = r.nextDouble();
    }
    _from = _to = _home;
  }

  final _groups = <_Group>[];
  final _dotSeed = Float32List(_dots);
  final _spots = Float32List(_dots * 4), _spotCol = Int32List(_dots);
  static final _spotRect = Float32List.fromList([for (var i = 0; i < _dots; i++) ...[0.0, 0.0, 32.0, 32.0]]);

  void dispose() {
    for (final g in _groups) {
      g.lines.dispose();
      g.halo.dispose();
    }
  }

  static final _ink = Paint()..blendMode = BlendMode.plus;

  late Float32List _from, _to;
  final Float32List _home = shapePoints('home');
  String _name = 'home';
  double _mix = 1, _boot = 0, _voice = 0, _think = 0, _listen = 0, _open = 0, _phase = 0, _t = 0, _dim = 1;

  List<double> _hue = _amber;

  bool get moving => _mix < 1 || _boot < 1;

  /// Fly from wherever every point is now into another shape.
  Future<void> become(String name) async {
    _name = name;
    final next = name == 'home' ? _home : await _shape(name);
    if (_name != name) return; // changed again meanwhile
    final now = Float32List(_dots * 3);
    for (var i = 0; i < _dots; i++) {
      final k = _ease(i);
      for (var d = i * 3; d < i * 3 + 3; d++) {
        now[d] = _from[d] + (_to[d] - _from[d]) * k;
      }
    }
    _from = now;
    _to = next;
    _mix = 0;
  }

  double _ease(int i) {
    final k = (_mix * 1.8 - _dotSeed[i] * .8).clamp(0.0, 1.0);
    return k * k * (3 - 2 * k);
  }

  void step(double dt, double pace, HudState s, double mic) {
    double e(double a, double b, double k) => a + (b - a) * math.min(1, dt * k);
    final now = _t += dt * pace;
    final want = switch (s) {
      HudState.listening => .15 + (mic * 5).clamp(0.0, 1.0) * .75,
      HudState.speaking => .25 + .6 * (math.sin(now * 9.1) * math.sin(now * 3.3 + 1)).abs(),
      HudState.offline => 0.0,
      _ => .05,
    };
    _voice = e(_voice, want, 9);
    _think = e(_think, s == HudState.thinking ? 1 : 0, 4);
    _listen = e(_listen, s == HudState.listening ? 1 : 0, 4);
    _open = e(_open, _name == 'home' ? 0 : 1, 2.6);
    final tone = hueFor(s);
    if (!identical(_hue, tone)) {
      _hue = [for (var i = 0; i < 9; i++) e(_hue[i], tone[i], 5)];
      if ([for (var i = 0; i < 9; i++) (_hue[i] - tone[i]).abs()].every((d) => d < .004)) _hue = tone;
    }
    _dim = e(_dim, s == HudState.offline ? .3 : 1, 3);
    _mix = math.min(1, _mix + dt / 1.35);
    _boot = math.min(1, _boot + dt / 1.6);
    _phase += dt * pace * (s == HudState.offline ? .12 : .55 + _think * 4.2 + _voice * .7);
  }

  /// Draw this moment, centred on 0,0. Only the matrices and the points are worked out here.
  void paint(Canvas canvas, double R) {
    final yaw = _t * .16, cy = math.cos(yaw), sy = math.sin(yaw);
    const pitch = .18;
    final cp = math.cos(pitch), sp = math.sin(pitch);
    final boot = 1 - math.pow(1 - _boot, 3).toDouble();
    final glow = Smooth.instance.thin == 0, thin = math.max(0, Smooth.instance.thin - 1);
    for (final (i, g) in _groups.indexed) {
      if (g.kind == 0 && i % (1 << thin) != 0) continue; // a slow phone gets fewer filaments
      final wave = math.sin(_t * 5 + g.tz * 9);
      final grow = switch (g.kind) {
            0 => (1 + .10 * _voice * wave + _open * .5 + _think * .05 * wave) * (1 - .13 * _listen),
            1 => 1 + _open * .16 - .07 * _listen + _voice * .09 * (math.sin(_t * 7 + g.tx * 5) * math.sin(_t * 4.3 - g.tz * 3)).abs(),
            _ => 1 + .25 * _voice,
          } *
          (1 + (1 - boot) * 1.6);
      final strength = switch (g.kind) { 0 => .52 * (1 - _open * .8), 1 => .80, _ => .42 * (1 - _open) } *
          boot * _dim * (1 + _voice * .45 + _think * .3) * (.85 + .15 * math.sin(_t * 1.7 + g.tx * 40));
      if (strength < .02) continue;
      final spin = g.speed * _phase, cs = math.cos(spin), ss = math.sin(spin);
      final tilt = g.tx + .16 * math.sin(_t * .35 + g.tz * 2), ct = math.cos(tilt), st = math.sin(tilt);
      final cz = math.cos(g.tz), sz = math.sin(g.tz);
      final m = g.matrix;
      // Where the bundle's own two axes point on the screen, with perspective in the last row.
      void axis(int col, double x, double z) {
        final by = -z * st, bz = z * ct;
        final cx = x * cz - by * sz, cyy = x * sz + by * cz;
        final dx = cx * cy + bz * sy, dz = bz * cy - cx * sy;
        m[col] = dx * R * grow;
        m[col + 1] = -(cyy * cp - dz * sp) * R * grow;
        m[col + 3] = -(cyy * sp + dz * cp) * grow / 2.6;
      }

      axis(0, cs, ss);
      axis(4, -ss, cs);
      m[10] = 1;
      m[15] = 3.6 / 2.6;
      canvas.save();
      canvas.transform(m);
      if (glow) {
        canvas.drawVertices(g.halo, BlendMode.modulate, _ink..color = Color.fromRGBO(255, 255, 255, strength.clamp(0.0, 1.0)));
      }
      canvas.drawVertices(
          g.lines,
          BlendMode.modulate,
          _ink..color = Color.fromRGBO(255, 255, 255, strength.clamp(0.0, 1.0)));
      canvas.restore();
    }
    var n = 0;
    final obj = _name != 'home';
    final tiltTo = _name == 'chip' ? -.85 : .04;
    final oy = _name == 'globe' ? _t * .25 : .3 * math.sin(_t * .5) + (_name == 'slides' ? -.45 : 0);
    final yawP = yaw + (oy - yaw) * _open, tiltP = pitch + (tiltTo - pitch) * _open;
    final c1 = math.cos(yawP), s1 = math.sin(yawP), c2 = math.cos(tiltP), s2 = math.sin(tiltP);
    final small = _name.length > 1 && !_known.contains(_name) ? .86 : _name == 'smile' ? .64 : .78;
    final still = _mix >= 1;
    for (var i = 0; i < _dots; i += obj ? 1 : 1 << thin) {
      final k = still ? 1.0 : _ease(i), o = obj ? k : 1 - k, seed = _dotSeed[i], j = i * 3;
      final puff = (1 + (1 - o) * _voice * .3 * (.6 + .4 * math.sin(_t * 9 + seed * 20))) * (1 + (1 - boot) * (1 + seed * 2)) *
          (1 + (small - 1) * o);
      final fly = still ? 0.0 : math.sin(k * math.pi) * .3;
      final x = (_from[j] + (_to[j] - _from[j]) * k + fly * math.sin(seed * 40 + _t)) * puff;
      final y = (_from[j + 1] + (_to[j + 1] - _from[j + 1]) * k + fly * math.cos(seed * 57 + _t)) * puff;
      final z = (_from[j + 2] + (_to[j + 2] - _from[j + 2]) * k + fly * math.sin(seed * 23 - _t)) * puff;
      final dx = x * c1 + z * s1, dz = z * c1 - x * s1;
      final ey = y * c2 - dz * s2, ez = y * s2 + dz * c2, q = 2.6 / (3.6 - ez) * R;
      final l = ((ez + 1.2) / 2.1).clamp(.15, 1.0);
      final near = 1 - (math.sqrt(x * x + y * y + z * z) * 1.7).clamp(0.0, 1.0);
      final a = ((.30 + .30 * l) * (1 - o) * (1 + _voice * .8) + (.22 + .55 * l) * o) * _dim * boot;
      final w = R * (.0055 + .0012 * o + .003 * seed), px = dx * q, py = -ey * q;
      final green = (128 + 109 * near + (206 - 128 - 109 * near) * o).toInt();
      final blue = (31 + 147 * near + (120 - 31 - 147 * near) * o).toInt();
      final c = w * 3.1 / 32, k4 = n * 4; // a soft round spark, a little wider than its bright middle
      _spots[k4] = c;
      _spots[k4 + 1] = 0;
      _spots[k4 + 2] = px - c * 16;
      _spots[k4 + 3] = py - c * 16;
      _spotCol[n++] = (a.clamp(0.0, 1.0) * 255).toInt() << 24 | 0xFF0000 | green << 8 | blue;
    }
    canvas.drawRawAtlas(_spark, Float32List.sublistView(_spots, 0, n * 4), Float32List.sublistView(_spotRect, 0, n * 4),
        Int32List.sublistView(_spotCol, 0, n), BlendMode.modulate, null, _ink..color = const Color(0xFFFFFFFF));
  }
}

class _Painter extends CustomPainter {
  _Painter(this.h, Listenable redraw) : super(repaint: redraw);
  final Light h;

  @override
  void paint(Canvas canvas, Size size) {
    // His rings swing out to 1.25 times R, so 0.8 keeps all of him inside the box he was given.
    final R = size.width / 2 * .8, on = h._dim * h._boot;
    canvas.translate(size.width / 2, size.height / 2);
    final q = h._hue, tinted = !identical(q, _amber); // quiet, he costs nothing extra
    if (tinted) {
      canvas.saveLayer(
          Rect.fromCircle(center: Offset.zero, radius: R * 1.9),
          Paint()
            ..blendMode = BlendMode.plus
            ..colorFilter = ColorFilter.matrix([q[0], q[1], q[2], 0, 0, q[3], q[4], q[5], 0, 0, q[6], q[7], q[8], 0, 0, 0, 0, 0, 1, 0]));
    }
    void glow(double r, List<Color> c, List<double> at) => canvas.drawCircle(
        Offset.zero,
        r,
        Paint()
          ..blendMode = BlendMode.plus
          ..shader = ui.Gradient.radial(Offset.zero, r, c, at));
    glow(R * 1.9, [
      const Color(0xFFC84E0A).withValues(alpha: (.34 + .22 * h._voice) * on),
      const Color(0xFF8A3206).withValues(alpha: .13 * on),
      const Color(0x00401400),
    ], const [0, .42, 1]);
    h.paint(canvas, R);
    final hot = (1 - h._open * .85) * on;
    glow(R * (.42 + .12 * h._voice), [
      const Color(0xFFFFF6DC).withValues(alpha: hot),
      const Color(0xFFFFB84A).withValues(alpha: .62 * hot),
      const Color(0x00FF7A10),
    ], const [0, .22, 1]);
    if (!tinted) return;
    canvas.restore();
    // White cannot be turned without going dull, so his white-hot middle is lit again on top.
    glow(R * .26, [Color.fromRGBO(255, 244, 225, .85 * hot), Color.fromRGBO(255, 244, 225, .25 * hot), const Color(0x00FFF4E1)], const [0, .4, 1]);
  }

  @override
  bool shouldRepaint(covariant _Painter old) => old.h != h;
}

// ---------------------------------------------------------------- what the light can become

const _known = {'home', 'chip', 'globe', 'slides', 'smile'};
final _made = <String, Float32List>{};

Future<Float32List> _shape(String name) async =>
    _made[name] ??= _known.contains(name) ? shapePoints(name) : await _spell(name);

Float32List _fill(List<double> Function(int i) f) {
  final out = Float32List(_dots * 3);
  for (var i = 0; i < _dots; i++) {
    out.setAll(i * 3, f(i));
  }
  return out;
}

Float32List shapePoints(String name) {
  final r = math.Random(11);
  double d() => r.nextDouble();
  List<double> ball(double radius) {
    final y = 1 - 2 * d(), q = math.sqrt(1 - y * y), t = d() * _tau;
    return [math.cos(t) * q * radius, y * radius, math.sin(t) * q * radius];
  }

  final l = <List<double>>[];
  void box(double x, double y, double w, double h, double z, int times) {
    for (var k = 0; k < times; k++) {
      l.addAll([
        [x, y, z, x + w, y, z], [x + w, y, z, x + w, y + h, z], [x + w, y + h, z, x, y + h, z], [x, y + h, z, x, y, z],
      ]);
    }
  }

  Float32List lines() {
    final len = [for (final s in l) math.sqrt(math.pow(s[3] - s[0], 2) + math.pow(s[4] - s[1], 2) + math.pow(s[5] - s[2], 2))];
    final total = len.reduce((a, b) => a + b);
    return _fill((_) {
      var x = d() * total, k = 0;
      while (k < l.length - 1 && x > len[k]) {
        x -= len[k++];
      }
      final s = l[k], t = d();
      return [for (var c = 0; c < 3; c++) s[c] + (s[c + 3] - s[c]) * t + (d() - .5) * .006];
    });
  }

  switch (name) {
    case 'chip':
      box(-.72, -.72, 1.44, 1.44, .07, 3);
      box(-.72, -.72, 1.44, 1.44, -.07, 1);
      box(-.3, -.3, .6, .6, .12, 3);
      for (var k = 0; k < 12; k++) {
        final p = -.6 + k * .109, t = k.isOdd ? .33 : .27;
        for (final s in const [-1.0, 1.0]) {
          l.addAll([[s * .72, p, 0, s * .95, p, 0], [p, s * .72, 0, p, s * .95, 0]]);
        }
        l.addAll([[p * .5, -t, .1, p, -.7, .07], [p * .5, t, .1, p, .7, .07], [-t, p * .5, .1, -.7, p, .07], [t, p * .5, .1, .7, p, .07]]);
      }
      return lines();
    case 'slides':
      for (final (n, c) in const [[-.62, .2, -.55], [-.3, 0.0, -.1], [.02, -.2, .35]].indexed) {
        final x = c[0], y = c[1], z = c[2];
        box(x - .55, y - .36, 1.2, .72, z, 3);
        l.add([x - .45, y + .22, z, x + .2, y + .22, z]);
        for (var k = 0; k < 4; k++) {
          l.add([x - .45, y + .08 - k * .1, z, x + (n == 2 ? -.05 : .4) - k % 2 * .1, y + .08 - k * .1, z]);
        }
        if (n == 2) {
          for (final (k, h) in const [.12, .24, .18, .36].indexed) {
            for (var u = 0; u < 6; u++) {
              final a = x + .08 + k * .13 + u * .012;
              l.add([a, y - .26, z, a, y - .26 + h, z]);
            }
          }
        }
      }
      return lines();
    case 'globe':
      const cities = [[78, 22], [77, 13], [88, 23], [73, 19], [0, 51], [2, 48], [-74, 41], [-122, 37], [139, 35], [116, 40], [31, 30], [151, -34], [-46, -23], [18, -34], [37, -1]];
      return _fill((i) {
        double la, lo, q = 1;
        if (i < _dots * .36) {
          la = (r.nextInt(13) * 15 - 90) * math.pi / 180;
          lo = d() * _tau;
        } else if (i < _dots * .74) {
          lo = r.nextInt(24) / 24 * _tau;
          la = (d() - .5) * math.pi;
        } else {
          final c = cities[r.nextInt(cities.length)], s = d();
          la = c[1] * math.pi / 180 + (d() - .5) * .05 * (1 - s);
          lo = c[0] * math.pi / 180 + (d() - .5) * .05 * (1 - s);
          q = 1 + s * .3;
        }
        return [math.cos(la) * math.sin(lo - 1.3) * q, math.sin(la) * q, math.cos(la) * math.cos(lo - 1.3) * q];
      });
    case 'smile':
      return _fill((i) {
        final q = i / _dots;
        if (q < .5) {
          final b = ball(1);
          return [b[0], b[1], b[2] * .35];
        }
        if (q < .68) {
          final s = d() < .5 ? -1 : 1, a = d() * _tau, p = .1 * math.sqrt(d());
          return [s * .34 + math.cos(a) * p, .24 + math.sin(a) * p * 1.5, .42];
        }
        final a = math.pi * (1.12 + d() * .78), p = .56 + d() * .06;
        return [math.cos(a) * p, math.sin(a) * p + .08, .42];
      });
    default:
      return _fill((i) {
        final q = i / _dots;
        return ball(q < .45 ? .2 * math.pow(d(), .55) : q < .8 ? .2 + .42 * d() * d() : .55 + .3 * d());
      });
  }
}

/// A time or a price, spelled out in points.
Future<Float32List> _spell(String words) async {
  const w = 450, h = 180;
  var size = 150.0;
  late TextPainter t;
  do {
    t = TextPainter(
        text: TextSpan(text: words, style: TextStyle(fontSize: size, fontWeight: FontWeight.w600, color: Colors.white)),
        textDirection: TextDirection.ltr)
      ..layout();
    size -= 6;
  } while (t.width > w - 20);
  final rec = ui.PictureRecorder();
  t.paint(Canvas(rec), Offset((w - t.width) / 2, (h - t.height) / 2));
  final img = await rec.endRecording().toImage(w, h);
  final data = await img.toByteData();
  img.dispose();
  final on = <(int, int)>[
    for (var y = 0; y < h; y++)
      for (var x = 0; x < w; x++)
        if (data!.getUint8((y * w + x) * 4 + 3) > 128) (x, y),
  ];
  if (on.isEmpty) return shapePoints('home');
  final r = math.Random(5);
  return _fill((_) {
    final (x, y) = on[r.nextInt(on.length)];
    return [(x - w / 2 + r.nextDouble()) / 195, (h / 2 - y + r.nextDouble()) / 195, (r.nextDouble() - .5) * .13];
  });
}
