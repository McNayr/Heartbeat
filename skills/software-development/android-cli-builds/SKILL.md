---
name: android-cli-builds
description: "Use when building a small Android/TV app by CLI. No Gradle."
version: 0.2.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [android, android-tv, google-tv, apk, adb, build, sideload, java]
    related_skills: [smart-tv-control, test-driven-development, verification-before-completion]
---

# Android CLI Builds

Build, sign, and verify a small Android or Android TV app (a service, a
receiver, a notification listener, little or no UI) on this laptop without
Android Studio or Gradle. Worked example: `build.sh` and `README.md` in
`~/Projects/watch-together/spikes/phase0-probe/`, plus
`~/Projects/watch-together/scripts/fetch-android-toolchain.sh`.

## When to Use

- A helper app with no third-party dependencies: plain Java against
  `android.jar`, compiled by the host `javac`.
- Not for apps that need AndroidX, Compose, Kotlin, or Maven libraries:
  this pipeline resolves no dependencies.
- Device steps (install, grants, playback) on a TV follow `smart-tv-control`.

## Standing Rules

- Pin SDK pieces by archive name and sha1 from Google's repository XML and
  install them under `~/Android/Sdk`, with no sdkmanager or Android Studio.
  One build-tools plus one platform (about 270 MB) is the whole toolchain.
- Keep signing keys, even throwaway debug keys, git-ignored in `.keys/` at
  mode 600, and git-ignore the outputs (`build/`, `*.apk`). The standard
  debug password (`android`) may sit in the build script for a throwaway
  key, behind an explicit opt-in variable so a release build can't fall
  back to it. A release key's password never goes in the repo or on argv:
  pass it by environment variable name (`keytool -storepass:env NAME`,
  `apksigner sign --ks-pass env:NAME --key-pass env:NAME`).
- Verify the APK with the SDK tools (step 3) before any install.
- Delegated builders never run `adb` or an emulator: a device can get
  paired while they run, and with a TV attached any adb call can reach it;
  only the main session can give heads-ups. Device steps stay in the main
  session.

## Procedure

1. Toolchain:
   - `python3 ~/.hermes/skills/software-development/android-cli-builds/scripts/list_sdk_archives.py 'build-tools;35' 'platforms;android-34'`
     lists the full linux archives (channel, file, bytes, sha1).
     `channel-0` is stable; skip rc and preview revisions for pinned
     builds. Sanity-check the output against a known pin:
     `build-tools;35.0.0` is `build-tools_r35_linux.zip`, 61958799 bytes,
     sha1 `2cfaa0bbb2336e9ec18ed3ecea84fa2e2af607bc`.
   - Download with `curl -fL -C - --limit-rate <rate> -o <cache>/<archive>
     https://dl.google.com/android/repository/<archive>` (200k while someone
     streams on the same link), then `sha1sum -c`.
   - Each zip holds one top-level directory whose name may not match the
     SDK path (a build-tools zip unpacks to `android-<NN>`). Unzip into a
     temp directory, move that single directory to `build-tools/<version>`
     or `platforms/android-<api>`, and confirm with its `source.properties`
     (`Pkg.Revision`).
2. Build in a `set -euo pipefail` script that names the failing step:
   1. `javac --release 17 -Xlint:all -cp <sdk>/platforms/android-<api>/android.jar -d build/classes <sources>`.
   2. `d8 --release --min-api <min> --lib <android.jar> --output build/dex <class files>`.
   3. `aapt2 link -o build/base.apk -I <android.jar> --manifest AndroidManifest.xml`,
      with min/target SDK and version in the manifest or passed as
      `--min-sdk-version`, `--target-sdk-version`, `--version-code`, and
      `--version-name`. A manifest-only link works: raw-string attributes
      such as `android:label="WT Probe"` need no resources. For a launcher
      tile (banner, icon) or bundled files, run `aapt2 compile` on the
      `res/` files first (its PNG crunching is deterministic), then link
      with `-A <assets dir>`. aapt2 stores `.png` assets uncompressed, keeps
      `resources.arsc` STORED, and writes fixed 1980 zip times, so the APK
      stays reproducible.
   4. Add `classes.dex` at the APK root with Python `zipfile` and a fixed
      timestamp, so identical sources give an identical APK. Keep
      `resources.arsc` STORED: targetSdk 30+ refuses to install an APK whose
      `resources.arsc` is compressed or unaligned.
   5. `zipalign -p -f 4` the unsigned APK, then sign. Aligning after
      signing breaks the signature.
   6. Make the key once with
      `keytool -genkeypair -keyalg RSA -storetype PKCS12 -keystore .keys/<key>.p12 ...`,
      then `apksigner sign --ks .keys/<key>.p12 --ks-type PKCS12 ... --out build/<name>.apk <aligned apk>`.
      Use RSA: ECDSA signatures are randomized, so an EC key changes the
      APK hash on every build and defeats the rebuild check below.
   7. Print the APK path and its `sha256sum`.
3. Verify:
   - `apksigner verify --verbose` prints `Verifies`. With minSdk 28+ it
     checks the v3 scheme and may report v2 as false even when present;
     `--min-sdk-version 24` checks v2.
   - `aapt2 dump badging`: package, versions, permissions,
     `provides-component`, and no `launchable-activity` line for a headless
     app. aapt2 35.0.0 prints `minSdkVersion:'28'` and
     `application: label='...'` for an app with no resources, with no
     `sdkVersion:` or `application-label:` lines, so match on those. With
     resources it adds `application-label:` and `application-icon-<dpi>:`
     lines, and it indents `uses-feature-not-required` under
     `feature-group:`, so match that with `^\s*`.
   - `aapt2 dump xmltree --file AndroidManifest.xml <apk>`: exported flags,
     permissions, intent filters.
   - For a helper going onto a TV someone watches, grep the sources for
     `startActivity`, wake locks, and non-loopback socket binds before the
     install.
   - For a delegated build, rerun the build script and compare the sha256
     with the child's report: a match proves the tree on disk is the one it
     built and tested.
   - A code change can leave the APK the same size to the byte (zip and
     signing-block padding absorb it), so size proves nothing: check that a
     new string literal made it into the dex,
     `unzip -p <apk> classes.dex | grep -a -c '<new literal>'`, before an
     install.
4. Install and grant, from the main session under the device's gates:
   `adb install -r <apk>`, the app's grants over `adb shell`, then
   `adb logcat -s <TAG>` to confirm it came up. Before pushing a settings
   file that holds a secret, parse it with the app's own core on the host:
   a single-file launch, `java -cp <host-test classes> Check.java <file>`,
   that prints only the redacted form. A typo shows up before the device
   step, and the secret never reaches the output.

## Pitfalls

- `android:screenOrientation="landscape"` makes `android.hardware.screen.landscape`
  a required feature. A TV app doesn't need it (TVs are landscape anyway), so
  leave it out and keep the badging free of required features.
- `aapt2 dump badging` prints `provides-component:'launcher'` for a HOME
  activity and `provides-component:'accessibility'` for an accessibility
  service; a check script can assert both lines exist.
- A home-screen app (launcher) is the exception to "no activity": it is the
  screen. Keep its override (an accessibility service reacting to the stock
  home's window) as a pure, unit-tested decision on package plus exact class
  name, so it can never fire on another screen of the same package, such as
  Google TV's purchase confirmation (`ReauthActivity`). Add a crash-loop
  guard: after a few unanswered starts, let the stock home through, so a
  broken build can't trap the TV.
- targetSdk 31+: every component with an intent filter needs an explicit
  `android:exported`, or the install fails.
- A TV-only launcher entry (MAIN + LEANBACK_LAUNCHER) shows in `aapt2 dump
  badging` as `leanback-launchable-activity: name='<full class>' ... banner=''`
  and adds no `launchable-activity:` line. A "no launchable activity" check
  that greps the bare substring also matches the leanback line, so anchor it
  (`^launchable-activity`) and assert the leanback entry by full class name.
- `aapt2 dump xmltree` keeps component names as written (`.MyActivity`);
  expand a leading `.` with the package before comparing names.
- A resource-free APK can still give an activity a framework theme in the
  manifest (`@android:style/Theme.DeviceDefault.NoActionBar` resolves against
  `android.jar`). Without a banner or icon, launchers draw a default tile
  with the label: check that on the device before calling the entry done.
- An activity a person opens from the launcher is not a screen takeover: keep
  it thin (texts and decisions in the pure core, host-tested), never call
  `startActivity` from the app, and keep the build's grep for activity
  starts.
- A helper for a TV someone watches has no activity at all, because
  starting one takes over the screen. Reach it through an exported receiver,
  or through a loopback-only socket (`127.0.0.1`) plus `adb forward`.
  Loopback sockets still need the `INTERNET` permission.
- A never-launched app is in the stopped state, and broadcasts skip stopped
  packages unless sent with `am broadcast --include-stopped-packages`.
- Guard every call into another app's objects (media controllers,
  sessions) and report failures as data, so one misbehaving app can't crash
  the helper.
- `android.jar` classes, `org.json` included, are stubs that throw `Stub!`
  on the host JVM. Keep testable logic in a core with no `android.*` or
  `org.json` imports (write a small JSON codec) and run its tests with a
  tiny `javac` + `java` runner on the host. For the thin `android.*` glue,
  compile the real class against small framework-shaped stubs of only the
  APIs it calls. Make that a separate test target in its own JVM, so the
  stubs never reach the core's classpath. A review caught a MediaController
  callback leak that way.
- `MediaSessionManager.getActiveSessions()` builds new `MediaController`
  objects on every call, and a callback belongs to the object it was
  registered on. When a refresh returns the same session token, keep the
  old controller, and unregister from the exact object you registered on.
  Otherwise the callback leaks and a stale session keeps writing state.
- Secrets for an activity-less app: use a shell-only ContentProvider. Every
  data entry point (query, insert, update, delete, openFile, call) checks
  that `Binder.getCallingUid()` is 0, 2000, or the app's own uid. Push with
  `adb shell content write --uri <uri> < file`, which keeps the secret out
  of argv on the host and the TV. `content call` doubles as the kick for a
  never-launched app. On Android 14 this is not yet device-verified: check
  it on the first install.
- Overlays from a service on Android 11+ need a visual context:
  `createDisplayContext(display).createWindowContext(TYPE_APPLICATION_OVERLAY, null)`.
  The application context is not one. Make the overlay not focusable and
  not touchable, grant it with `appops set <pkg> SYSTEM_ALERT_WINDOW allow`,
  and fall back to toasts. Not yet device-verified on Google TV.
