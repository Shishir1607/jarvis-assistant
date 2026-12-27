// pair.dart — first run: find the laptop on this Wi-Fi, then enter the 6-digit
// code it shows under "Pair a phone". The code works once, for five minutes.
// Pairing also teaches the phone the laptop's certificate fingerprint, so from
// then on it talks only to that laptop, on any network.
import 'package:flutter/material.dart';

import 'api.dart';
import 'link.dart';
import 'theme.dart';

class PairPage extends StatefulWidget {
  const PairPage({super.key, required this.onPaired});
  final VoidCallback onPaired;

  @override
  State<PairPage> createState() => _PairPageState();
}

class _PairPageState extends State<PairPage> {
  final _code = TextEditingController();
  String? _error;
  bool _busy = false;
  bool _searching = true;
  Laptop? _laptop;
  String _wifi = '';

  @override
  void initState() {
    super.initState();
    _find();
  }

  Future<void> _find() async {
    setState(() {
      _searching = true;
      _error = null;
    });
    final link = Link.instance;
    final l = await link.discover(pinned: false, wait: const Duration(seconds: 4));
    final wifi = await link.phoneWifi();
    if (!mounted) return;
    setState(() {
      _laptop = l;
      _wifi = wifi;
      _searching = false;
    });
  }

  Future<void> _submit() async {
    final l = _laptop;
    if (_code.text.length != 6 || _busy || l == null) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await Api.instance.pair(_code.text, l);
      widget.onPaired();
    } catch (e) {
      setState(() {
        _error = e.toString().replaceFirst('Exception: ', '');
        _code.clear();
      });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final l = _laptop;
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(24),
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              const Text('Jarvis',
                  style: TextStyle(color: kDim, fontSize: 17)),
              const SizedBox(height: 16),
              const Text('Connect this phone',
                  style: TextStyle(fontSize: 26, fontWeight: FontWeight.w300, color: kText)),
              const SizedBox(height: 12),
              if (_searching)
                const Text('Looking for your laptop on this Wi-Fi…',
                    textAlign: TextAlign.center, style: TextStyle(color: kDim))
              else if (l == null) ...[
                Text(
                  _wifi.isEmpty
                      ? 'Connect this phone to the same Wi-Fi as the laptop (or put the laptop on '
                          "this phone's hotspot), make sure Jarvis is running there, then search again."
                      : "No Jarvis laptop answered on '$_wifi'. Put the laptop on this Wi-Fi (or on "
                          "this phone's hotspot), make sure Jarvis is running, then search again.",
                  textAlign: TextAlign.center,
                  style: const TextStyle(color: kDim),
                ),
                const SizedBox(height: 16),
                OutlinedButton(onPressed: _find, child: const Text('Search again')),
              ] else ...[
                Text(
                  'Found ${l.name}${l.wifi.isNotEmpty ? " on '${l.wifi}'" : ''}.\n'
                  'On the laptop, open Jarvis and choose Connect phone. Enter the six digits it shows.',
                  textAlign: TextAlign.center,
                  style: const TextStyle(color: kDim),
                ),
                const SizedBox(height: 24),
                TextField(
                  controller: _code,
                  autofocus: true,
                  keyboardType: TextInputType.number,
                  maxLength: 6,
                  textAlign: TextAlign.center,
                  style: const TextStyle(
                      fontSize: 28, letterSpacing: 12, color: kText),
                  decoration: const InputDecoration(counterText: '', hintText: '••••••'),
                  onChanged: (v) {
                    if (v.length == 6) _submit();
                  },
                ),
                const SizedBox(height: 16),
                FilledButton(
                  onPressed: _busy ? null : _submit,
                  style: FilledButton.styleFrom(
                      backgroundColor: kAccent,
                      foregroundColor: kOn,
                      padding: const EdgeInsets.symmetric(horizontal: 32, vertical: 14)),
                  child: Text(_busy ? 'Connecting…' : 'Connect'),
                ),
              ],
              if (_error != null) ...[
                const SizedBox(height: 14),
                Text(_error!, style: const TextStyle(color: kBad)),
              ],
              const SizedBox(height: 20),
              const Text('Jarvis never asks for a password.',
                  style: TextStyle(color: kDim, fontSize: 15)),
            ]),
          ),
        ),
      ),
    );
  }
}
