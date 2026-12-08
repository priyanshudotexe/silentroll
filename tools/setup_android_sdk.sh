#!/usr/bin/env bash
# Installs the Android SDK command-line tools + Gradle into $HOME (no sudo) and builds the app.
set -euo pipefail
SDK="$HOME/android-sdk"
mkdir -p "$SDK/cmdline-tools" "$HOME/.local/opt"
cd /tmp
if [ ! -x "$SDK/cmdline-tools/latest/bin/sdkmanager" ]; then
  curl -fsSLo cmdtools.zip https://dl.google.com/android/repository/commandlinetools-linux-11076708_latest.zip
  rm -rf "$SDK/cmdline-tools/latest" cmdline-tools && unzip -q cmdtools.zip && mv cmdline-tools "$SDK/cmdline-tools/latest"
fi
if [ ! -x "$HOME/.local/opt/gradle-8.10.2/bin/gradle" ]; then
  curl -fsSLo gradle.zip https://services.gradle.org/distributions/gradle-8.10.2-bin.zip
  unzip -q -o gradle.zip -d "$HOME/.local/opt"
fi
export ANDROID_HOME="$SDK"
(yes || true) | "$SDK/cmdline-tools/latest/bin/sdkmanager" --licenses > /dev/null || true
"$SDK/cmdline-tools/latest/bin/sdkmanager" "platform-tools" "platforms;android-35" "build-tools;34.0.0" > /dev/null
echo "sdk.dir=$SDK" > "$HOME/silentroll/android/local.properties"
cd "$HOME/silentroll/android"
"$HOME/.local/opt/gradle-8.10.2/bin/gradle" wrapper --gradle-version 8.10.2 -q
echo SDK_READY
