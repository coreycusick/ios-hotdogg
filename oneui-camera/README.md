# Hotdogg Camera

Clean-room Kotlin camera app for the One UI 8.5 GSI on hotdogg. It uses the
system font and locally drawn vector controls; it contains no Samsung camera
APK resources, icons, or code.

## Build

Requirements: JDK 17, Android SDK Platform 36, and the included Gradle 8.13
wrapper. Set `sdk.dir` in `local.properties` to the Android SDK root. The
release keystore and its password file are kept outside this repository at
`../../../private-signing/hotdogg-camera-release.{jks,env}`.

```sh
cd oneui-camera
set -a
source ../../../private-signing/hotdogg-camera-release.env
set +a
./gradlew --no-daemon assembleRelease
```

The signed release APK is `app/build/outputs/apk/release/app-release.apk`.
The build reads `CAMERA_KEYSTORE`, `CAMERA_KEY_ALIAS`,
`CAMERA_KEYSTORE_PASSWORD`, and `CAMERA_KEY_PASSWORD` from the environment.

## Included

- CameraX preview, photo capture, MP4 video, dynamic Camera2 camera/lens
  enumeration, lens switching by focal length, zoom, focus/exposure controls,
  flash, timer, aspect choices, grid, and a recent-capture gallery shortcut.
- BOKEH and NIGHT modes are shown only if CameraX reports those extensions.
- Optional offline ML Kit barcode scanning, opt-in location metadata, volume
  key actions, settings panel, and still/video capture intent handling.
- Camera IDs, facing, focal lengths, and sensor dimensions are written to
  `HotdoggCamera` logcat when CameraX enumerates cameras.

## Not yet verified / missing

- No Android device was connected during the build, so camera IDs, lens
  capabilities, pop-up motor behavior, photo/video capture, and extension
  availability have not been tested on hotdogg.
- HEIF output is not implemented; stills are JPEG. CameraX uses the selected
  quality and advertised AE frame-rate ranges; 4K/60 fps appear only when the
  selected camera reports support. UI animations and settings presentation
  are a first pass, not a pixel-matched Samsung reproduction.

