// theme.dart: "Film core": amber light on near-black, a little blue in the far corners.
import 'dart:math' as math;
import 'dart:ui' as ui;

import 'package:flutter/material.dart';

const kBg = Color(0xFF0A0502);
const kPanel = Color(0xFF170D06);
const kPanel2 = Color(0xFF24150A);
const kLine = Color(0x57FFB347);
const kText = Color(0xFFFFF3DF);
const kDim = Color(0xFFDCB387);
const kAccent = Color(0xFFFFB347);
const kOn = Color(0xFF2A1400);
const kBad = Color(0xFFFF9C86);

ThemeData jarvisTheme() => ThemeData(
      brightness: Brightness.dark,
      scaffoldBackgroundColor: kBg,
      colorScheme: const ColorScheme.dark(primary: kAccent, onPrimary: kOn, secondary: kAccent, surface: kPanel),
      textTheme: const TextTheme(bodyMedium: TextStyle(color: kText, height: 1.5, fontSize: 16)),
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: kPanel,
        hintStyle: const TextStyle(color: kDim, fontSize: 16),
        contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 13),
        enabledBorder:
            OutlineInputBorder(borderRadius: BorderRadius.circular(9), borderSide: const BorderSide(color: kLine)),
        focusedBorder: OutlineInputBorder(
            borderRadius: BorderRadius.circular(9), borderSide: const BorderSide(color: kAccent, width: 2)),
      ),
    );

/// (Android repaints every layer for every frame, and four screen-sized gradients each time was a
/// large part of the work.)
class Room extends StatefulWidget {
  const Room({super.key});

  @override
  State<Room> createState() => _RoomState();
}

class _RoomState extends State<Room> {
  ui.Image? _picture;
  Size _for = Size.zero;

  ui.Image _draw(Size size, double k) {
    if (_picture != null && _for == size) return _picture!;
    _picture?.dispose();
    _for = size;
    final w = math.max(1, (size.width * k).round()), h = math.max(1, (size.height * k).round());
    final rec = ui.PictureRecorder();
    final canvas = Canvas(rec), all = Rect.fromLTWH(0, 0, w.toDouble(), h.toDouble());
    canvas.drawRect(all, Paint()..color = kBg);
    for (final c in [all.topLeft, all.topRight, all.bottomLeft, all.bottomRight]) {
      canvas.drawRect(
          all,
          Paint()
            ..blendMode = BlendMode.plus
            ..shader = const RadialGradient(colors: [Color(0xFF0A2450), Color(0xFF040F24), Color(0x00000000)], stops: [0, .5, 1])
                .createShader(Rect.fromCircle(center: c, radius: all.shortestSide * .75)));
    }
    final p = rec.endRecording();
    _picture = p.toImageSync(w, h);
    p.dispose();
    return _picture!;
  }

  @override
  void dispose() {
    _picture?.dispose();
    super.dispose();
  }

  // The whole screen, not the space left above the keyboard: otherwise the keyboard sliding up
  // would mean a new full-size picture for every step of the slide.
  @override
  Widget build(BuildContext context) {
    final all = MediaQuery.sizeOf(context);
    return ClipRect(
        child: OverflowBox(
            alignment: Alignment.topCenter,
            minWidth: all.width, maxWidth: all.width, minHeight: all.height, maxHeight: all.height,
            child: RawImage(image: _draw(all, MediaQuery.devicePixelRatioOf(context)), fit: BoxFit.fill,
                width: all.width, height: all.height, filterQuality: FilterQuality.none)));
  }
}
