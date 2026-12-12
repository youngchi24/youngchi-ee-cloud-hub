# Cloud Hub upgrade: implementation status

## Added to the existing project

- A protected Device Center at `/control`.
- One-time pairing codes (8 characters, 15-minute expiry, single use), per-device random bearer tokens, server-side token hashing, IP-based pairing-attempt throttling, and device revocation.
- Device heartbeat, Android model/version, SIM slot labels and battery status.
- SMS inbox synchronization, deduplication, server outbox, selected SIM subscription, multipart send callback aggregation, and queued/submitted/failed status.
- Call-log metadata synchronization and deduplication.
- Authenticated WebSocket screen relay from a device to the dashboard.
- Optional normalized tap/swipe relay through a manually enabled Android Accessibility Service.
- Optional passive Android status overlay declared with `SYSTEM_ALERT_WINDOW`; it has no buttons, is not touchable, and requires the user to enable Display over other apps before showing.
- A native Android companion source project with encrypted local device credentials, visible foreground service, boot-resume attempt, SMS receiver/provider sync, call-log sync, screen-capture consent flow and stop-sharing notification.
- A GitHub Actions workflow to build a debug APK when Android companion files are pushed.
- No floating Assistive Touch control buttons, keylogging, notification scraping, microphone capture, call audio recording, arbitrary shell command API or hidden screen capture. A passive, non-interactive status overlay is included by explicit user request.

## Verification performed in this workspace

- Python compilation: passed.
- Automated backend tests: 24 passed.
- JavaScript syntax check: passed.
- Android manifest and resource XML parsing: passed (re-run after overlay permission/service changes).
- Android Kotlin/Gradle build: not run. Android SDK and Gradle are not installed in this workspace.
- Physical device, SIM carrier, dual-SIM, OEM background process, MediaProjection and Accessibility interaction tests: not run.

## Important deployment/runtime constraints

- Deploy the web service with WebSocket support (`uvicorn[standard]`) and durable persistent storage. The provided `render.yaml` is the durable profile; the free demo profile is not reliable for persistent devices or background services.
- The Android companion source must be compiled into an APK through Android Studio or the included GitHub Actions workflow before it can be installed. The ZIP does not contain a compiled APK.
- SMS and Call Log permissions are restricted by Android and app-store policies. A Play Store release may require the app to qualify under the policy or act as the relevant default handler. Check current policy before publishing.
- Android 14+ requires fresh user approval for every new MediaProjection capture session. Reconnecting the browser to an already-active projection can reuse the active session; a stopped session cannot silently restart.
- Remote taps are optional and require the phone owner to enable the Cloud Hub Accessibility Service. The service does not draw a floating UI or read window content.
- Device connectivity, SIM availability, SMS carrier delivery, battery-management behavior and screen projection vary by phone, Android version and carrier. Validate on the actual devices before relying on it operationally.


## Oracle Cloud deployment preparation (2026-12-12)

- Added ARM64-friendly Dockerfile based on the official Python 3.11 Bookworm image.
- Added Docker Compose deployment with Caddy reverse proxy and automatic HTTPS.
- Added Ubuntu 22.04/24.04 Docker Engine installer, secret/hostname configurator, deploy helper and offline backup helper under `oracle/`.
- Added a GitHub Actions workflow that builds the `linux/arm64` container image using QEMU/Buildx.
- Verified in this workspace: 24 backend tests pass; Oracle Compose and GitHub Actions YAML parse; shell scripts pass `bash -n`.
- Not verified here: a live ARM64 Docker image build, Oracle VM provisioning, DNS/TLS issuance, app deployment, or end-to-end Android device pairing. The included ARM64 GitHub workflow is the next validation gate after committing these files.
