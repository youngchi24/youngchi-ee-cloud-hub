# Android debug APK build fix

The Android compilation error `Unresolved reference: Build` in
`CloudHubOverlayService.kt` was caused by a missing Android SDK import.

The fix adds:

```kotlin
import android.os.Build
```

No runtime behavior was changed.

## Apply just this fix to an existing GitHub repository

Replace the contents of:

`android-companion/app/src/main/java/com/cloudhub/companion/overlay/CloudHubOverlayService.kt`

with the corresponding file from this project, then commit and push to the branch used by GitHub Actions. The workflow is configured to run when files under `android-companion/**` change.

## Build locally or in GitHub Actions

From `android-companion/` run:

```bash
gradle :app:assembleDebug --no-daemon --stacktrace
```

The expected debug APK path is:

`android-companion/app/build/outputs/apk/debug/app-debug.apk`

A successful Python test run or source inspection is not a substitute for a successful Android Gradle build. Re-run the GitHub Actions workflow and inspect the complete compiler output if another error appears.
