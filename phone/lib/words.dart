// words.dart: the plain words for what Jarvis is doing, and what the light becomes for an answer.
// Keep in step with frontend/src/words.js and topics.js.
import 'session.dart';

const _tools = {
  'phone': 'Doing it on your phone', 'brief': 'Putting your morning together', 'timer': 'Setting the clock', 'browser': 'Using your browser', 'write_file': 'Writing the file', 'ask_claude': 'Asking Claude', 'weather': 'Checking the weather', 'calendar': 'Checking your calendar', 'clipboard': 'Reading what you copied', 'power': 'Laptop power', 'routine': 'Running your routine', 'controls': 'Setting the laptop', 'reminder': 'Your reminders', 'laptop': 'Checking the laptop',
  'web_search': 'Searching the web', 'news_search': 'Reading the news', 'read_file': 'Reading your file',
  'find_on_laptop': 'Looking on your laptop', 'search_brain': 'Looking through your files',
  'set_reminder': 'Setting your reminder', 'check_reminders': 'Checking your reminders',
  'check_inbox': 'Checking your inbox', 'create_document': 'Writing your document',
  'create_presentation': 'Making your slides', 'open_slide_maker': 'Opening the slide maker',
  'draft_email': 'Drafting the email', 'youtube_videos': 'Finding videos',
  'play_music': 'Finding your song', 'music_control': 'Checking the music', 'light_strip': 'Checking the lights', 'remember': 'Noting that',
};

String doing(HudState s, String? tool) => tool != null
    ? _tools[tool] ?? 'Working on it'
    : switch (s) {
        HudState.idle => 'Ready',
        HudState.listening => 'Listening',
        HudState.thinking => 'Thinking',
        HudState.speaking => 'Speaking',
        HudState.offline => 'Looking for your laptop',
      };

String hello(DateTime now) => switch (now.hour) {
      < 5 => 'Still up, sir?',
      < 12 => 'Good morning, sir.',
      < 17 => 'Good afternoon, sir.',
      _ => 'Good evening, sir.',
    };

bool _has(String re, String s) => RegExp(re, caseSensitive: false).hasMatch(s);

String topicOf(String asked, String reply) {
  if (reply.isEmpty) return 'home';
  if (_has(r'\b(joke|make me laugh|something funny)\b', asked)) return 'smile';
  if (_has(r'\b(news|headlines?)\b', asked)) return 'globe';
  if (_has(r'\b(slides?|ppt|powerpoint|presentation|slide deck)\b', asked)) return 'slides';
  const timed = r"\b(remind(er)?|alarm|appointment|meeting|dentist|doctor|wake me|what('s| is) the time|what time)\b";
  if (_has(timed, asked) || _has(timed, reply.length > 160 ? reply.substring(0, 160) : reply)) {
    final m = RegExp(r'\b(\d{1,2}[:.]\d{2})\b').firstMatch(reply);
    if (m != null) return m[1]!.replaceAll('.', ':');
  }
  if (_has(r'\b(weather|temperature|how (hot|cold)|forecast)\b', asked)) {
    final m = RegExp(r'(-?\d{1,2})(?:\.\d)?\s?°').firstMatch(reply);
    if (m != null) return '${m[1]}°';
  }
  if (_has(r'\b(price|cost|rate|how much)\b', asked)) {
    final m = RegExp(r'₹\s?[\d,]*\d').firstMatch(reply);
    if (m != null && m[0]!.length <= 11) return m[0]!.replaceAll(' ', '');
  }
  if (_has(r'\b(esp ?-?32|esp ?-?8266|stm ?-?32|arduino|microcontroller|mcu|fpga|vlsi|chip|pcb|kicad|verilog|raspberry pi)\b', asked)) {
    return 'chip';
  }
  return 'home';
}
