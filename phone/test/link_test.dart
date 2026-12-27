// The lid was shut and he could not talk to Jarvis until every way to the laptop had failed.
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:jarvis/link.dart';
import 'package:jarvis/remote.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('the phone answers alone while it still looks', () async {
    final link = Link.instance..pinnedFp = 'no such laptop';
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger.setMockMethodCallHandler(
        const MethodChannel('dev.fluttercommunity.plus/network_info'), (_) async => null);
    Setup.instance.groq = 'x';
    final started = DateTime.now();
    Duration? after;
    try {
      await link.connect(token: '', alone: () {
        after = DateTime.now().difference(started);
        expect(link.mode, LinkMode.solo);
      }).timeout(const Duration(seconds: 15));
    } catch (_) {} // Bluetooth does not exist here
    expect(after, isNotNull);
    expect(after!.inSeconds, lessThan(5));
  });
}
