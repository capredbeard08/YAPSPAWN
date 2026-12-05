# YAPSPAWN Android app

Flutter-based Android control client. The app stores the app token using Android secure storage and communicates with the existing FastAPI service using the `X-App-Token` header.

## Build

The GitHub Actions workflow generates the Android Gradle project from the installed stable Flutter SDK, analyzes and tests the Dart app, then creates a release APK. No Android SDK or video processing is required on the user's phone.

- Workflow: `.github/workflows/android-apk.yml`
- Artifact: `yapspawn-android-apk`
- Default API: `https://yapspawn.vercel.app`
- Override the API with the `YAPSPAWN_API_BASE_URL` Dart define.

The first APK is an internal sideload build, not a Play Store release. It is built with Flutter's default local debug signing configuration for installation/testing; production distribution needs a dedicated signing key stored as GitHub Actions secrets. Never commit signing keys or app tokens.

The phone app currently includes secure token login, overview, service-readiness indicators, creator search/import, manual creator registration, monitoring controls, video queueing, job status and retry. Clip playback review and Postiz publishing are follow-up native app milestones; the existing web dashboard remains available for those operations.
