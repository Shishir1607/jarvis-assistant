// alarms.dart — reminder alarms rung by the phone's own clock.
//
// Each pending reminder becomes one exact Android alarm (AlarmManager,
// "alarm clock" mode, which also fires in Doze). Android itself wakes the phone
// at the due time: no service runs in the background, nothing watches the
// clock, and a reminder that is not set costs nothing. Once scheduled, the
// alarm needs neither the laptop nor this app to be running, and it survives a
// reboot. The laptop is only asked, when reachable, which reminders exist.
import 'dart:typed_data';

import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:timezone/data/latest.dart' as tzdata;
import 'package:timezone/timezone.dart' as tz;

class ReminderAlarm {
  const ReminderAlarm(this.id, this.text, this.dueMs);
  final int id;
  final String text;
  final int dueMs; // UTC epoch milliseconds, so time zones cannot shift it

  /// From the server's reminder list; null if the row is not usable.
  static ReminderAlarm? fromJson(Object? row) {
    if (row is! Map) return null;
    final id = row['id'];
    final due = row['due_ts'];
    if (id is! int || due is! int) return null;
    return ReminderAlarm(id, (row['text'] ?? '').toString(), due * 1000);
  }
}

class Alarms {
  Alarms._();
  static final Alarms instance = Alarms._();

  final _plugin = FlutterLocalNotificationsPlugin();
  bool _ready = false;
  bool _asked = false;

  // Alarm sound on the alarm volume, repeating (FLAG_INSISTENT = 4) until sir
  // dismisses it, and shown on the lock screen.
  late final NotificationDetails _details = NotificationDetails(
    android: AndroidNotificationDetails(
      'jarvis_reminders',
      'Reminders',
      channelDescription: 'Rings when a reminder you set with Jarvis is due',
      importance: Importance.max,
      priority: Priority.high,
      category: AndroidNotificationCategory.alarm,
      audioAttributesUsage: AudioAttributesUsage.alarm,
      visibility: NotificationVisibility.public,
      additionalFlags: Int32List.fromList(<int>[4]),
      ticker: 'Reminder',
    ),
  );

  Future<void> init() async {
    if (_ready) return;
    tzdata.initializeTimeZones();
    await _plugin.initialize(
      settings: const InitializationSettings(
        android: AndroidInitializationSettings('@mipmap/ic_launcher'),
      ),
    );
    _ready = true;
  }

  /// Make the phone's scheduled alarms match [reminders] exactly: schedule the
  /// new or changed ones, and withdraw any that are no longer pending.
  /// Alarms already ringing or shown are left alone.
  Future<void> sync(List<ReminderAlarm> reminders) async {
    await init();
    final now = DateTime.now().millisecondsSinceEpoch;
    final want = {
      for (final r in reminders)
        if (r.dueMs > now) r.id: r,
    };
    final have = {
      for (final p in await _plugin.pendingNotificationRequests()) p.id: p.payload,
    };

    for (final id in have.keys) {
      if (!want.containsKey(id)) await _plugin.cancel(id: id);
    }
    final fresh = want.values.where((r) => have[r.id] != '${r.dueMs}').toList();
    if (fresh.isEmpty) return;

    final android = _plugin.resolvePlatformSpecificImplementation<
        AndroidFlutterLocalNotificationsPlugin>();
    if (!_asked) {
      _asked = true;
      await android?.requestNotificationsPermission();
    }
    if (!(await android?.canScheduleExactNotifications() ?? true)) {
      await android?.requestExactAlarmsPermission();
    }
    for (final r in fresh) {
      await _plugin.zonedSchedule(
        id: r.id,
        title: 'Jarvis reminder',
        body: r.text,
        scheduledDate: tz.TZDateTime.fromMillisecondsSinceEpoch(tz.UTC, r.dueMs),
        notificationDetails: _details,
        androidScheduleMode: AndroidScheduleMode.alarmClock,
        payload: '${r.dueMs}',
      );
    }
  }
}
