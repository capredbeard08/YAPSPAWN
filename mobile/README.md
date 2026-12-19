# YAPSPAWN Android app

Flutter-based Android control client. The app stores the app token using Android secure storage and communicates with the existing FastAPI service using the `X-App-Token` header.

## Build

The GitHub Actions workflow generates the Android Gradle project from the installed stable Flutter SDK, analyzes and tests the Dart app, then creates a release APK.

- Workflow: `.github/workflows/android-apk.yml`
- Artifact: `yapspawn-android-apk`
- Default API: `https://yapspawn.vercel.app`
- Override the API with the `YAPSPAWN_API_BASE_URL` Dart define.
- Android launcher label: `YAPSPAWN`

The first APK is an internal sideload build, not a Play Store release. It is built with Flutter's default local debug signing configuration for installation/testing; production distribution needs a dedicated signing key stored as GitHub Actions secrets. Never commit signing keys or app tokens.

## Mobile features

- Secure app-token login.
- Operations overview and cloud worker/capability indicators.
- Creator search/import, manual registration and monitoring pause/resume.
- Queue source videos and track processing jobs; retry failed jobs.
- Play completed clips in-app using a short-lived signed object-storage URL.
- Load connected Postiz channels, select destinations, edit the caption, save a draft or publish immediately.

Postiz publishing requires `POSTIZ_API_KEY`, connected channels and valid platform-specific settings. The publishing screen exposes a settings JSON field because each social network has its own Postiz requirements. Do not assume that a configured API key alone proves a live publish works.

All video acquisition, analysis and rendering run on the cloud worker. The phone is for control and review, not media processing.

## Release status

The APK workflow produces an internal test artifact. Dedicated release signing, a real device test, a real video end-to-end test and a real Postiz draft/publish test are still required before calling this production-ready.

## Engine 2

The Syncral studio includes an Engine 2 launch handoff and recent-build monitor. Paste a valid `film_spec_json` object in the app, copy it, then submit it through the Engine 2 GitHub Actions workflow controls. Rendering runs in GitHub Actions; the phone remains a control and review client.
