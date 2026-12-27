// edge_tts.dart: Jarvis's own British voice, made without the laptop. The same service and
// voice the laptop uses (Python's edge-tts); the signing below is ported from its drm.py.
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';
import 'dart:typed_data';

const _client = '6A5AA1D4EAFF4E9FB37E23D68491D6F4';
const _version = '143.0.3650.75';
const _m = 0xFFFFFFFF;

int _rol16(int v) => (((v & _m) << 16) | ((v & _m) >> 16)) & _m;

const _cs64 = [
  [0xE82E91B1, 0xB32700D0], [0x44DE24C6, 0x88DFF51D], [0x3BEB65BC, 0x29514038], [0xC89C5933, 0xB328CBDF],
  [0x8D1EC211, 0xD405B4D5], [0x314EF5D5, 0x26E55F3C], [0xE92491B1, 0x607801C6], [0xF0A5B9D5, 0x82B2C1FB],
  [0x06064CF3, 0xFA51A3DA], [0xDA79FA60, 0x207CC464], [0xBED20560, 0x3C3C74F3], [0x89F9C9F8, 0xD2D14B61],
  [0x35FA38C6, 0xBB04A2C1], [0xCB49E3C6, 0xC5626167],
];

(int, int) _digest(List<int> data, List<int> sha) {
  final head = ByteData.sublistView(Uint8List.fromList(sha));
  final keyA = head.getUint32(0, Endian.little) | 1, keyB = head.getUint32(4, Endian.little) | 1;
  final factors = [(keyA * 0x82893933) & _m, (keyB * 0x82893933) & _m];
  final terms = [for (var i = 0; i < _cs64.length; i++) (_cs64[i][0] * factors[i % 2]) & _m];
  final offsets = [for (final c in _cs64) c[1]];
  final padded = [0, ...data];
  while (padded.length % 4 != 0) {
    padded.add(0);
  }
  final view = ByteData.sublistView(Uint8List.fromList(padded));
  final words = [for (var i = 0; i < padded.length; i += 4) view.getUint32(i, Endian.little)];
  if (words.length.isOdd) words.add(0);
  for (var i = 0; i < words.length; i++) {
    var term = words[i] * (i.isEven ? keyA : keyB);
    var offset = _rol16(words[i]) * (i.isEven ? 0xEF0569FB : 0xC31713DB);
    if (i == 0) {
      term += 0xF2F90B1A * factors[0];
      offset += 0x0B1A0000;
    }
    terms.add(term & _m);
    offsets.add(offset & _m);
  }
  var swapAcc = 0, swapLast = 0, state = 0, acc = 0;
  for (var i = 0; i < terms.length; i += 2) {
    final x = terms[i], y = terms[i + 1];
    var t = _rol16((offsets[i] + x) & _m);
    var q = (t * 0x76F50F34) & _m;
    swapAcc += (_rol16(q) * 0xC3EFEA97 + q) & _m;
    t = _rol16((offsets[i + 1] + y) & _m);
    q = (t * 0x1881CE3C) & _m;
    swapLast = (_rol16(q) * 0x35BD1EC9 + q) & _m;
    swapAcc = (swapAcc + swapLast) & _m;

    state = (state * keyA + x) & _m;
    for (final k in const [0xCF98B111, 0x87085B9F, 0x12CEB96D, 0x257E1D83]) {
      state = (_rol16(state) * k) & _m;
    }
    acc += state;
    t = (state * keyB + y) & _m;
    t = (_rol16(t) * 0xA27416F5) & _m;
    t = (_rol16(t) * 0xD38396FF) & _m;
    state = (_rol16((_rol16(t) * 0x7C932B89) & _m) * 0xBFA49F69) & _m;
    acc = (acc + state) & _m;
  }
  return (swapLast ^ state, swapAcc ^ acc);
}

const _k = [
  0x428A2F98, 0x71374491, 0xB5C0FBCF, 0xE9B5DBA5, 0x3956C25B, 0x59F111F1, 0x923F82A4, 0xAB1C5ED5,
  0xD807AA98, 0x12835B01, 0x243185BE, 0x550C7DC3, 0x72BE5D74, 0x80DEB1FE, 0x9BDC06A7, 0xC19BF174,
  0xE49B69C1, 0xEFBE4786, 0x0FC19DC6, 0x240CA1CC, 0x2DE92C6F, 0x4A7484AA, 0x5CB0A9DC, 0x76F988DA,
  0x983E5152, 0xA831C66D, 0xB00327C8, 0xBF597FC7, 0xC6E00BF3, 0xD5A79147, 0x06CA6351, 0x14292967,
  0x27B70A85, 0x2E1B2138, 0x4D2C6DFC, 0x53380D13, 0x650A7354, 0x766A0ABB, 0x81C2C92E, 0x92722C85,
  0xA2BFE8A1, 0xA81A664B, 0xC24B8B70, 0xC76C51A3, 0xD192E819, 0xD6990624, 0xF40E3585, 0x106AA070,
  0x19A4C116, 0x1E376C08, 0x2748774C, 0x34B0BCB5, 0x391C0CB3, 0x4ED8AA4A, 0x5B9CCA4F, 0x682E6FF3,
  0x748F82EE, 0x78A5636F, 0x84C87814, 0x8CC70208, 0x90BEFFFA, 0xA4506CEB, 0xBEF9A3F7, 0xC67178F2
];
const _initial = [
  0x6A09E667, 0xBB67AE85, 0x3C6EF372, 0xA54FF53A, 0x510E527F, 0x9B05688C, 0x1F83D9AB, 0x5BE0CD19
];
const _seeded = [
  0xFD9FBEA2, 0x91243CE7, 0xBE499094, 0xCD2E1E0A, 0x6C006F49, 0x04BD35AB, 0xFEB0A7E4, 0x03EFFBD2
];
const _schedule = [
  0xEB24BF9E, 0x1558691F, 0xA0C09EE2, 0x0CFA32BA, 0xA622EE8C, 0xD1DD9491, 0xC0DD25A0, 0xF9E70AB6,
  0xF0C31573, 0x7058CE4E, 0x7188E606, 0x00E5AB33, 0xD258B060, 0x72766564
];
const _adjust = 0xC9DC06A7, _adjust0 = 0x059C0B80, _adjust1 = 0x000B92C0;

int _ror(int v, int n) => ((v >> n) | (v << (32 - n))) & _m;
int _s0(int v) => _ror(v, 7) ^ _ror(v, 18) ^ (v >> 3);
int _s1(int v) => _ror(v, 17) ^ _ror(v, 19) ^ (v >> 10);

List<int> _rounds(List<int> state, List<int> w, {int first = 0}) {
  var [a, b, c, d, e, f, g, h] = state;
  for (var i = first; i < 64; i++) {
    final k = first == 14 && i == 14 ? _adjust : _k[i];
    final t1 = h + (_ror(e, 6) ^ _ror(e, 11) ^ _ror(e, 25)) + (g ^ (e & (f ^ g))) + k + w[i];
    final t2 = (_ror(a, 2) ^ _ror(a, 13) ^ _ror(a, 22)) + ((a & b) | (c & (a | b)));
    h = g;
    g = f;
    f = e;
    e = (d + t1) & _m;
    d = c;
    c = b;
    b = a;
    a = (t1 + t2) & _m;
  }
  return [a, b, c, d, e, f, g, h];
}

void _expand(List<int> w) {
  while (w.length < 64) {
    final i = w.length;
    w.add((_s1(w[i - 2]) + w[i - 7] + _s0(w[i - 15]) + w[i - 16]) & _m);
  }
}

/// The service's own variant of SHA-256: it behaves as if 57 unseen bytes came first.
List<int> _sha(List<int> data) {
  int word(int from, int to) => data.sublist(from, to).fold(0, (v, b) => (v << 8) | b);
  final w = [...List.filled(14, 0), word(0, 3), word(3, 7)];
  for (var i = 16; i < 30; i++) {
    var v = _schedule[i - 16];
    if (i - 2 >= 14) v += _s1(w[i - 2]) ^ (i == 16 ? _adjust1 : 0);
    if (i - 7 >= 14) v += w[i - 7];
    if (i - 15 >= 14) v += _s0(w[i - 15]) ^ (i == 29 ? _adjust0 : 0);
    w.add(v & _m);
  }
  w.add((_s1(w[28]) + w[23] + _s0(w[15]) + w[14] + _adjust - _k[14]) & _m);
  _expand(w);
  final start = _rounds(_seeded, w, first: 14);
  var state = [for (var i = 0; i < 8; i++) (_initial[i] + start[i]) & _m];
  final length = 57 + data.length;
  final tail = [...data.sublist(7), 0x80, ...List.filled((55 - length) % 64, 0)];
  tail.addAll([for (var i = 7; i >= 0; i--) ((length * 8) >> (8 * i)) & 255]);
  for (var at = 0; at < tail.length; at += 64) {
    final view = ByteData.sublistView(Uint8List.fromList(tail.sublist(at, at + 64)));
    final block = [for (var i = 0; i < 64; i += 4) view.getUint32(i)];
    _expand(block);
    final out = _rounds(state, block);
    state = [for (var i = 0; i < 8; i++) (state[i] + out[i]) & _m];
  }
  return [for (final x in state) for (var i = 24; i >= 0; i -= 8) (x >> i) & 255];
}

/// The service's time-based token, good for five minutes.
String secMsGec(int unixSeconds) {
  var t = unixSeconds + 11644473600;
  t -= t % 300;
  final data = ascii.encode('${t * 10000000}$_client');
  final sha = _sha(data);
  final (a, b) = _digest(data, sha);
  String le(int v) => [for (var i = 0; i < 4; i++) ((v >> (8 * i)) & 255).toRadixString(16).padLeft(2, '0')].join();
  return '${le(a)}${le(b)}-${sha.map((x) => x.toRadixString(16).padLeft(2, '0')).join()}'.toUpperCase();
}

String _hex(int n) {
  final r = Random.secure();
  return [for (var i = 0; i < n; i++) r.nextInt(256).toRadixString(16).padLeft(2, '0')].join();
}

/// [text] spoken by [voice], as mp3; null if the service could not be reached.
Future<Uint8List?> edgeSpeak(String text, {String voice = 'en-GB-ThomasNeural'}) async {
  WebSocket? ws;
  try {
    final url = 'wss://speech.platform.bing.com/consumer/speech/synthesize/readaloud/edge/v1'
        '?TrustedClientToken=$_client&ConnectionId=${_hex(16)}'
        '&Sec-MS-GEC=${secMsGec(DateTime.now().millisecondsSinceEpoch ~/ 1000)}'
        '&Sec-MS-GEC-Version=2-$_version';
    ws = await WebSocket.connect(url,
        headers: {
          'Origin': 'chrome-extension://jdiccldimpdaibmpdkjnbmckianbfold',
          'Cookie': 'muid=${_hex(16).toUpperCase()};',
          'Accept-Language': 'en-US,en;q=0.9',
        },
        customClient: HttpClient()
          ..userAgent = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
              'Chrome/143.0.0.0 Safari/537.36 Edg/143.0.0.0').timeout(const Duration(seconds: 8));
    final said = const HtmlEscape(HtmlEscapeMode.element).convert(text);
    ws.add('Content-Type:application/json; charset=utf-8\r\nPath:speech.config\r\n\r\n'
        '{"context":{"synthesis":{"audio":{"metadataoptions":{"sentenceBoundaryEnabled":"false",'
        '"wordBoundaryEnabled":"false"},"outputFormat":"audio-24khz-48kbitrate-mono-mp3"}}}}\r\n');
    ws.add('X-RequestId:${_hex(16)}\r\nContent-Type:application/ssml+xml\r\nPath:ssml\r\n\r\n'
        "<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='en-US'>"
        "<voice name='$voice'>$said</voice></speak>");
    final audio = BytesBuilder();
    await for (final m in ws.timeout(const Duration(seconds: 15))) {
      if (m is List<int>) {
        final head = (m[0] << 8) | m[1];
        audio.add(m.sublist(2 + head));
      } else if (m.toString().contains('Path:turn.end')) {
        break;
      }
    }
    return audio.isEmpty ? null : audio.takeBytes();
  } catch (_) {
    return null;
  } finally {
    ws?.close();
  }
}
