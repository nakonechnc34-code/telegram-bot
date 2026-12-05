#!/usr/bin/env bash
set -euo pipefail
export ANDROID_HOME="$RUNNER_TEMP/wokker-android-sdk"
export ANDROID_SDK_ROOT="$ANDROID_HOME"
mkdir -p "$ANDROID_HOME/cmdline-tools"
archive="$RUNNER_TEMP/wokker-android-cli.zip"
curl -fLsS --retry 2 --max-time 150 'https://dl.google.com/android/repository/commandlinetools-linux-13114758_latest.zip' -o "$archive"
printf '%s  %s\n' '5fdcc763663eefb86a5b8879697aa6088b041e70' "$archive" | sha1sum -c
unzip -qo "$archive" -d "$ANDROID_HOME/cmdline-tools"
sdk="$ANDROID_HOME/cmdline-tools/cmdline-tools/bin/sdkmanager"
( set +o pipefail; yes | "$sdk" --sdk_root="$ANDROID_HOME" --licenses > "$RUNNER_TEMP/sales-sdk-licenses.log" )
"$sdk" --sdk_root="$ANDROID_HOME" 'platforms;android-35' 'build-tools;35.0.0' "$@"
printf '%s\n' "$ANDROID_HOME/platform-tools" >> "$GITHUB_PATH"
printf 'ANDROID_HOME=%s\nANDROID_SDK_ROOT=%s\n' "$ANDROID_HOME" "$ANDROID_HOME" >> "$GITHUB_ENV"
