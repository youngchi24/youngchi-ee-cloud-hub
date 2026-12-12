# Android Companion: implementation and validation notes

## Included in this source package

- Pairing with one-time enrollment codes and a Keystore-backed token store.
- A persistent foreground service for remote messaging sync, periodic heartbeat, SMS history sync, physical-SIM outbox sending and call-log sync.
- Incoming SMS broadcast receiver with message deduplication.
- Boot receiver to resume the user-enabled connection when Android permits it.
- MediaProjection screen capture with a visible foreground notification, JPEG frame streaming and WebSocket reconnect.
- Optional user-enabled Accessibility Service for normalized taps/swipes during a live viewer session.
- Optional Android status overlay using SYSTEM_ALERT_WINDOW. It is a passive text banner only: no floating Assistive Touch buttons, no touch interception and no controls. The user must explicitly grant Display over other apps and manually show/hide it from the companion app.
- No hidden recording, microphone access, call recording, notification scraping or arbitrary command execution.

## Manual checks required on a real phone

1. Pair one Android phone and confirm its row becomes online in `/control`.
2. Grant SMS access, send an ordinary SMS to that SIM, and check that the message appears in the SMS table.
3. Queue an SMS to a test number, choose the correct subscription ID, and verify the Android SMS sent result. Confirm the recipient receives it separately; the server's `submitted` state is not a carrier delivery receipt.
4. Grant call-log access, make/receive/miss a test call, and confirm metadata appears in the call table.
5. Start screen sharing from the companion and approve Android's system prompt. Open the dashboard viewer and confirm frames arrive.
6. Enable optional remote taps manually in Android Accessibility settings and test only on a device/account you control. Confirm disabling the service stops remote touch interaction.
7. Grant overlay access in Android Settings, show the passive status banner, verify that touches pass through to the underlying app, then hide it from the companion app.
8. Stop screen sharing from its persistent notification, lock the phone, switch networks, reboot, revoke the device, and verify each status/reconnect path.

## Known constraints to validate per device and carrier

SIM subscription metadata availability, SMS permission grants, SMS provider visibility, call-log access policy, dual-SIM selection, OEM background limits, Android 14+ projection consent, accessibility gesture behavior, and WebSocket performance vary by Android version/manufacturer/carrier. The Android source has not been compiled or device-tested in this build environment because the Android SDK/Gradle toolchain is not installed here. The Python backend is covered by automated tests.
