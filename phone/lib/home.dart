// home.dart: the phone's main screen. Jarvis, what he is saying, and four buttons.
// Each part has its own row in one column, so nothing can overlap at any size.
import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'api.dart';
import 'link.dart';
import 'reactor.dart';
import 'session.dart';
import 'smooth.dart';
import 'theme.dart';
import 'transcript.dart';
import 'update.dart';
import 'words.dart';

class HomePage extends StatefulWidget {
  const HomePage({super.key});

  @override
  State<HomePage> createState() => _HomePageState();
}

class _HomePageState extends State<HomePage> {
  final s = Session();
  final _text = TextEditingController();
  bool _typing = false;
  String? _toast;
  String _shape = 'home';
  Timer? _back;

  @override
  void initState() {
    super.initState();
    s.addListener(_choose);
    s.start();
    Smooth.instance.start();
    _sayVersion();
  }

  /// Once after an update: which version this now is.
  Future<void> _sayVersion() async {
    try {
      if (await Api.instance.readSetting('version') == kVersion) return;
      await Api.instance.writeSetting('version', kVersion);
      if (!mounted) return;
      setState(() => _toast = 'Updated. This is version $kVersion');
      Future.delayed(const Duration(seconds: 8), () {
        if (mounted) setState(() => _toast = null);
      });
    } catch (_) {}
  }

  @override
  void dispose() {
    Smooth.instance.stop();
    _back?.cancel();
    s.removeListener(_choose);
    s.dispose();
    _text.dispose();
    super.dispose();
  }

  /// The light becomes what he is talking about, and himself again a few seconds after.
  void _choose() {
    final topic = topicOf(s.heard, s.caption);
    if (topic == 'home') {
      _back?.cancel();
      _back = null;
      _shape = 'home';
    } else if (s.busy || s.speaking) {
      _back?.cancel();
      _back = null;
      _shape = topic;
    } else if (_shape != 'home' && _back == null) {
      _back = Timer(const Duration(seconds: 6), () {
        _back = null;
        if (mounted) setState(() => _shape = 'home');
      });
    }
  }

  void _tapOrb() {
    HapticFeedback.lightImpact();
    if (!s.connected) return;
    if (s.busy) return s.cancelTurn(); // a slow turn: tap to stop it
    if (s.speaking) return s.stopSpeaking();
    s.toggleListening();
  }

  Future<void> _openLaptop() async {
    HapticFeedback.selectionClick();
    setState(() => _toast = 'Opening on your laptop');
    String msg;
    try {
      msg = await Api.instance.openOnLaptop();
    } catch (e) {
      msg = e.toString().replaceFirst('Exception: ', '');
    }
    if (!mounted) return;
    setState(() => _toast = msg);
    Future.delayed(const Duration(milliseconds: 3500), () {
      if (mounted) setState(() => _toast = null);
    });
  }

  Future<void> _update() async {
    HapticFeedback.selectionClick();
    final said = await Update.instance.run((note) {
      if (mounted) setState(() => _toast = note);
    });
    if (!mounted) return;
    setState(() => _toast = said);
    Future.delayed(const Duration(seconds: 8), () {
      if (mounted && _toast == said) setState(() => _toast = null);
    });
  }

  void _send() {
    s.send(_text.text);
    _text.clear();
    setState(() => _typing = false);
    FocusScope.of(context).unfocus();
  }

  void _openSheet() {
    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: kPanel,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(16))),
      builder: (_) => ListenableBuilder(
        listenable: s,
        builder: (_, _) => SizedBox(
          height: MediaQuery.of(context).size.height * 0.84,
          child: Column(children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 10, 8, 6),
              child: Row(children: [
                const Expanded(child: Text('Conversation', style: TextStyle(fontSize: 20, color: kText))),
                if (s.messages.isNotEmpty)
                  TextButton(onPressed: s.clearChat, child: const Text('Clear', style: TextStyle(color: kDim, fontSize: 16))),
                IconButton(
                    onPressed: () => Navigator.of(context).pop(),
                    tooltip: 'Close',
                    icon: const Icon(Icons.close, color: kDim)),
              ]),
            ),
            Expanded(child: Transcript(messages: s.messages, tool: s.tool)),
          ]),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: s,
      builder: (context, _) => Scaffold(
        resizeToAvoidBottomInset: true,
        body: Stack(children: [
          const Positioned.fill(child: Room()),
          const Positioned.fill(child: Dust()),
          SafeArea(
            child: HomeLayout(
              top: _topBar(),
              jarvis: (size) => Semantics(
                button: true,
                label: 'Talk to Jarvis',
                child: GestureDetector(
                  behavior: HitTestBehavior.opaque,
                  onTap: _tapOrb,
                  child: Reactor(state: s.state, level: s.voice.level, size: size, shape: _shape),
                ),
              ),
              words: Words(
                heard: s.heard,
                caption: s.caption,
                error: s.error ?? (s.connected ? null : s.linkNote),
                onDetails: s.messages.any((m) => m.role == 'card') ? _openSheet : null,
              ),
              bottom: _typing ? _typeBar() : _dock(),
            ),
          ),
          if (_toast != null)
            Positioned(
              top: MediaQuery.of(context).padding.top + 58,
              left: 20,
              right: 20,
              child: Container(
                padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 11),
                decoration: BoxDecoration(color: kPanel2, borderRadius: BorderRadius.circular(9)),
                child: Text(_toast!, textAlign: TextAlign.center, style: const TextStyle(color: kText)),
              ),
            ),
        ]),
      ),
    );
  }

  Widget _topBar() => Padding(
        padding: const EdgeInsets.fromLTRB(20, 6, 8, 0),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
        Row(children: [
          const Text('Jarvis', style: TextStyle(fontSize: 21, color: kText)),
          const SizedBox(width: 12),
          Expanded(
              child: Text(doing(s.state, s.tool),
                  maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 16, color: kDim))),
          if (s.link == LinkMode.bluetooth)
            const Tooltip(message: 'Connected by Bluetooth', child: Icon(Icons.bluetooth, size: 20, color: kDim)),
          IconButton(
              onPressed: s.laptopHere ? _openLaptop : null,
              tooltip: 'Open on the laptop',
              icon: const Icon(Icons.laptop_outlined, size: 22),
              color: kDim),
        ]),
        if (s.laptopNote.isNotEmpty)
          Text(s.laptopNote,
              maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 13.5, color: kDim)),
        Text(s.stripNote,
            maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 13.5, color: kDim)),
        if (Update.instance.version.isNotEmpty && s.link == LinkMode.wifi)
          TextButton(
              onPressed: _update,
              child: Text('Version ${Update.instance.version} is ready. Update', style: const TextStyle(fontSize: 15))),
        ]),
      );

  Widget _dock() {
    final stop = s.state == HudState.listening || s.state == HudState.speaking || s.busy;
    Widget small(IconData i, String tip, VoidCallback f) => _Round(icon: i, tip: tip, onTap: f);
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 8, 16, 18),
      child: Row(mainAxisAlignment: MainAxisAlignment.spaceEvenly, children: [
        small(Icons.keyboard_outlined, 'Type', () => setState(() => _typing = true)),
        small(Icons.chat_bubble_outline_rounded, 'Conversation', _openSheet),
        _Round(
            icon: stop ? Icons.stop_rounded : Icons.mic_none_rounded,
            tip: stop ? 'Stop' : 'Talk',
            big: true,
            onTap: _tapOrb),
        small(s.muted ? Icons.volume_off_outlined : Icons.volume_up_outlined,
            s.muted ? 'Turn his voice on' : 'Turn his voice off', s.toggleMute),
      ]),
    );
  }

  Widget _typeBar() => Padding(
        padding: const EdgeInsets.fromLTRB(14, 8, 6, 14),
        child: Row(children: [
          Expanded(
            child: TextField(
              controller: _text,
              autofocus: true,
              textInputAction: TextInputAction.send,
              onSubmitted: (_) => _send(),
              style: const TextStyle(color: kText, fontSize: 16),
              decoration: const InputDecoration(hintText: 'Ask Jarvis anything'),
            ),
          ),
          const SizedBox(width: 8),
          IconButton.filled(onPressed: _send, tooltip: 'Send', icon: const Icon(Icons.arrow_upward_rounded)),
          IconButton(
              onPressed: () => setState(() => _typing = false),
              tooltip: 'Close the keyboard',
              icon: const Icon(Icons.close, color: kDim)),
        ]),
      );
}

/// Top bar, Jarvis, words, buttons: one under the other. He takes whatever the words leave,
/// and the words scroll inside their own part instead of running under the buttons.
class HomeLayout extends StatelessWidget {
  const HomeLayout({super.key, required this.top, required this.jarvis, required this.words, required this.bottom});
  final Widget top, words, bottom;
  final Widget Function(double size) jarvis;

  @override
  Widget build(BuildContext context) => Column(children: [
        top,
        Expanded(
          child: LayoutBuilder(
            builder: (_, box) => Column(children: [
              Expanded(
                child: LayoutBuilder(
                    builder: (_, b) => Center(child: jarvis(math.max(0, math.min(b.maxWidth, b.maxHeight))))),
              ),
              ConstrainedBox(constraints: BoxConstraints(maxHeight: box.maxHeight * .5), child: words),
            ]),
          ),
        ),
        bottom,
      ]);
}

class Words extends StatelessWidget {
  const Words({super.key, required this.heard, required this.caption, this.error, this.onDetails});
  final String heard, caption;
  final String? error;
  final VoidCallback? onDetails;

  @override
  Widget build(BuildContext context) {
    final text = plain(caption);
    return SingleChildScrollView(
      reverse: true,
      padding: const EdgeInsets.fromLTRB(24, 4, 24, 8),
      child: SizedBox(
        width: double.infinity,
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          if (heard.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(bottom: 6),
              child: Text(heard,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  textAlign: TextAlign.center,
                  style: const TextStyle(color: kDim, fontSize: 15.5)),
            ),
          if (text.isNotEmpty || heard.isEmpty)
            LinkText(text.isEmpty ? hello(DateTime.now()) : text,
                textAlign: text.length > 220 || text.contains('\n') ? TextAlign.start : TextAlign.center,
                style: TextStyle(
                    fontSize: text.length > 220 ? 17 : 22, height: 1.4, fontWeight: FontWeight.w300, color: kText)),
          if ((error ?? '').isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text(error!, textAlign: TextAlign.center, style: const TextStyle(color: kBad, fontSize: 15)),
            ),
          if (onDetails != null)
            TextButton(onPressed: onDetails, child: const Text('Show the details', style: TextStyle(fontSize: 16))),
        ]),
      ),
    );
  }
}

class _Round extends StatelessWidget {
  const _Round({required this.icon, required this.tip, required this.onTap, this.big = false});
  final IconData icon;
  final String tip;
  final VoidCallback onTap;
  final bool big;

  @override
  Widget build(BuildContext context) => Tooltip(
        message: tip,
        child: Material(
          color: big ? kAccent : kPanel2,
          shape: const CircleBorder(),
          child: InkWell(
            customBorder: const CircleBorder(),
            onTap: () {
              HapticFeedback.selectionClick();
              onTap();
            },
            child: SizedBox.square(dimension: big ? 72 : 54, child: Icon(icon, size: big ? 32 : 23, color: big ? kOn : kText)),
          ),
        ),
      );
}
