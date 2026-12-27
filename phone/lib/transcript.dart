// transcript.dart — the conversation and the detail cards, for the sheet.
//
// Cards are drawn from the structured data the tools emitted, never from the
// model's prose: a table of real figures should not be re-typed by a language
// model on its way to the screen.
import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

import 'session.dart';
import 'theme.dart';
import 'words.dart';

final _link = RegExp(r'''\[([^\]]+)\]\((https?://[^)\s]+)\)|https?://[^\s<>()]*[^\s<>().,;:!?"']''');

/// Text with its web links tappable; a tap opens the phone's browser.
class LinkText extends StatelessWidget {
  const LinkText(this.text, {super.key, this.style, this.textAlign});
  final String text;
  final TextStyle? style;
  final TextAlign? textAlign;

  @override
  Widget build(BuildContext context) {
    final spans = <InlineSpan>[];
    var last = 0;
    for (final m in _link.allMatches(text)) {
      if (m.start > last) spans.add(TextSpan(text: text.substring(last, m.start)));
      final url = m[2] ?? m[0]!;
      final label = m[1] ?? url.replaceFirst(RegExp(r'^https?://(www\.)?'), '');
      spans.add(TextSpan(
        text: label,
        style: const TextStyle(color: kAccent, decoration: TextDecoration.underline, decorationColor: kAccent),
        recognizer: TapGestureRecognizer()
          ..onTap = () => launchUrl(Uri.parse(url), mode: LaunchMode.externalApplication),
      ));
      last = m.end;
    }
    if (last < text.length) spans.add(TextSpan(text: text.substring(last)));
    return SelectableText.rich(TextSpan(style: style, children: spans), textAlign: textAlign);
  }
}

/// Light markdown cleanup for display on the phone. Tables are folded to
/// bullet lines because `| col | col |` looks like a wall of pipes on a narrow
/// screen; the prompt also tells Jarvis not to use tables, but older replies
/// in the history still carry them.
String plain(String md) {
  final lines = md.split('\n');
  final out = <String>[];
  for (final raw in lines) {
    final line = raw.trimRight();
    if (RegExp(r'^\s*\|?\s*-+\s*(\|\s*-+\s*)+\|?\s*$').hasMatch(line)) continue;   // table separator
    if (line.trimLeft().startsWith('|')) {
      final cells = line.split('|').map((c) => c.trim()).where((c) => c.isNotEmpty).toList();
      if (cells.isNotEmpty) out.add('• ${cells.join(" · ")}');
      continue;
    }
    out.add(line);
  }
  return out.join('\n')
      .replaceAll(RegExp(r'\*\*|__'), '')
      .replaceAll(RegExp(r'^#{1,6}\s*', multiLine: true), '')
      .replaceAll(RegExp(r'^\s*[-*]\s+', multiLine: true), '• ')
      .replaceAll('`', '');
}

class Transcript extends StatelessWidget {
  const Transcript({super.key, required this.messages, this.tool});
  final List<Message> messages;
  final String? tool;

  @override
  Widget build(BuildContext context) {
    final items = [...messages.reversed];
    return ListView.builder(
      reverse: true,
      padding: const EdgeInsets.fromLTRB(20, 4, 20, 28),
      itemCount: items.length + (tool != null ? 1 : 0),
      itemBuilder: (_, i) {
        if (tool != null) {
          if (i == 0) {
            return Padding(
              padding: const EdgeInsets.all(8),
              child: Text(doing(HudState.thinking, tool), style: const TextStyle(color: kDim, fontSize: 15)),
            );
          }
          i -= 1;
        }
        final m = items[i];
        return Padding(
          padding: const EdgeInsets.only(bottom: 10),
          child: m.role == 'card' ? CardView(card: m.card!) : _Bubble(m),
        );
      },
    );
  }
}

class _Bubble extends StatelessWidget {
  const _Bubble(this.m);
  final Message m;

  @override
  Widget build(BuildContext context) {
    final user = m.role == 'user', note = m.role == 'brief' || m.role == 'reminder';
    return Container(
      width: double.infinity,
      margin: const EdgeInsets.only(bottom: 10),
      padding: user ? const EdgeInsets.only(left: 12) : EdgeInsets.all(note ? 14 : 0),
      decoration: user
          ? const BoxDecoration(border: Border(left: BorderSide(color: kAccent, width: 2)))
          : note
              ? BoxDecoration(color: kPanel2, borderRadius: BorderRadius.circular(9))
              : null,
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        if (note)
          Text(m.role == 'brief' ? 'While you were away' : 'Reminder',
              style: const TextStyle(color: kAccent, fontSize: 15.5, fontWeight: FontWeight.w600)),
        LinkText(m.text.isEmpty ? 'Thinking' : plain(m.text),
            style: TextStyle(color: user || m.text.isEmpty ? kDim : kText, height: 1.55, fontSize: 16.5)),
      ]),
    );
  }
}

class CardView extends StatelessWidget {
  const CardView({super.key, required this.card});
  final Map<String, dynamic> card;

  List _l(String k) => (card[k] as List?) ?? const [];

  @override
  Widget build(BuildContext context) {
    final tone = card['tone'];
    final border = tone == 'warn'
        ? kAccent
        : tone == 'good'
            ? const Color(0x6649D0A0)
            : kLine;
    final columns = _l('columns');
    final rows = _l('rows');
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
          color: kPanel2, borderRadius: BorderRadius.circular(12), border: Border.all(color: border)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text((card['title'] ?? '').toString(),
            style: const TextStyle(color: kText, fontSize: 18)),
        if ((card['subtitle'] ?? '').toString().isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(top: 3),
            child: Text(card['subtitle'].toString(), style: const TextStyle(color: kDim, fontSize: 14.5)),
          ),
        if (_l('stats').isNotEmpty) ...[
          const SizedBox(height: 10),
          Wrap(spacing: 20, runSpacing: 8, children: [
            for (final st in _l('stats'))
              Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text('${st['value']}',
                    style: const TextStyle(fontSize: 23, fontWeight: FontWeight.w300, color: kText)),
                Text('${st['label']}',
                    style: const TextStyle(fontSize: 14, color: kDim)),
              ]),
          ]),
        ],
        if (columns.isNotEmpty && rows.isNotEmpty) ...[
          const SizedBox(height: 10),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: DataTable(
              headingRowHeight: 34,
              dataRowMinHeight: 36,
              dataRowMaxHeight: 64,
              horizontalMargin: 0,
              columnSpacing: 16,
              headingTextStyle:
                  const TextStyle(fontSize: 14, color: kDim),
              dataTextStyle: const TextStyle(fontSize: 15, color: kText),
              columns: [for (final c in columns) DataColumn(label: Text('$c'))],
              rows: [
                for (final r in rows)
                  DataRow(cells: [
                    for (var i = 0; i < columns.length; i++)
                      DataCell(ConstrainedBox(
                        constraints: const BoxConstraints(maxWidth: 220),
                        child: Text(i < (r as List).length ? '${r[i]}' : ''),
                      )),
                  ]),
              ],
            ),
          ),
        ],
        for (final line in _l('lines'))
          Padding(
            padding: const EdgeInsets.only(top: 6),
            child: Text('• $line', style: const TextStyle(fontSize: 16, color: kText)),
          ),
        if (_l('chips').isNotEmpty) ...[
          const SizedBox(height: 10),
          Wrap(spacing: 5, runSpacing: 5, children: [
            for (final c in _l('chips'))
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 2),
                decoration: BoxDecoration(
                    color: kPanel,
                    borderRadius: BorderRadius.circular(20),
                    border: Border.all(color: kLine)),
                child: Text('$c', style: const TextStyle(fontSize: 14, color: kDim)),
              ),
          ]),
        ],
      ]),
    );
  }
}
