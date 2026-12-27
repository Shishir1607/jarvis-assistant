//
// The phone is the HUD and little else: tap it to talk, Jarvis answers aloud
// and in a caption, and the detail lives in a pull-up sheet. The brain, the
// memory and every tool stay on the laptop; this app holds only the access
// token, in the Android Keystore.
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'api.dart';
import 'home.dart';
import 'pair.dart';
import 'theme.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  SystemChrome.setSystemUIOverlayStyle(const SystemUiOverlayStyle(
    statusBarColor: Colors.transparent,
    statusBarIconBrightness: Brightness.light,
    systemNavigationBarColor: kBg,
    systemNavigationBarIconBrightness: Brightness.light,
  ));
  runApp(const JarvisApp());
}

class JarvisApp extends StatefulWidget {
  const JarvisApp({super.key});

  @override
  State<JarvisApp> createState() => _JarvisAppState();
}

class _JarvisAppState extends State<JarvisApp> {
  bool? _paired;

  @override
  void initState() {
    super.initState();
    Api.instance.onUnauthorised = () => setState(() => _paired = false);
    Api.instance.loadToken().then((t) => setState(() => _paired = t != null));
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Jarvis',
      debugShowCheckedModeBanner: false,
      theme: jarvisTheme(),
      home: switch (_paired) {
        null => const Scaffold(backgroundColor: kBg),
        false => PairPage(onPaired: () => setState(() => _paired = true)),
        true => const HomePage(),
      },
    );
  }
}
