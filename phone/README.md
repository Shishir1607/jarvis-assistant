# Jarvis for Android

A native Flutter client for the Jarvis server on the laptop. The phone shows
the HUD: tap it to talk, Jarvis answers aloud and in a caption, and the full
conversation and detail cards are in a pull-up sheet. "Open on laptop" raises
the Jarvis window there.

The brain, memory and tools all stay on the laptop. The phone holds only the
access token, from a one-time 6-digit pairing code, in the Android Keystore.
It finds the laptop by itself on any shared Wi-Fi, checks the laptop's
certificate, and uses Bluetooth when there is no shared Wi-Fi (`lib/link.dart`).

The animation is `lib/reactor.dart`. `lib/smooth.dart` lowers its detail only if
the phone really is slow, and reports the frame rate to the laptop
(`data/logs/phone_perf.log`). After a quiet minute he glides to a stop to save
battery; a touch wakes him.

Reminders: the app asks the laptop for the pending reminders (on connect, after
every turn, on resume) and schedules one exact Android alarm per reminder from
the phone's own clock (`lib/alarms.dart`). Android rings it at the due time with
the laptop off and the app closed; nothing runs in the background, and
reminders that are not set cost nothing. Open the app once after setting a
reminder from the laptop so it can sync. `USE_EXACT_ALARM`, notifications and
boot-completed permissions are declared in the manifest; Android 13+ asks once
for notification permission.

Build: run `phone\build.ps1`. It points Flutter, the SDK, the JDK, Gradle, the
Pub cache and the signing keystore at your Android tools folder
(`JARVIS_ANDROID_TOOLS`, or `D:\android-build` if that is not set) for that build only,
then copies the APK to `Jarvis.apk` in the project folder. Keep
`android-user-home\debug.keystore` in that folder: an APK signed with another
key will not install over the Jarvis already on the phone. The build runs:

    flutter build apk --release --split-per-abi --target-platform android-arm64

Before a build, raise the version in `pubspec.yaml` and `kVersion` in
`lib/smooth.dart` (a test checks that they match).

Tests: `flutter test test/unit_test.dart` checks the layout in every state, the
reminders, the speech and the pacing. `test/live_integration_test.dart` talks to
the real server.
