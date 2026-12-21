#!/bin/bash
# Builds ../SideDeck.apk with the Android SDK tools only (no Gradle). Only needed if you change the app.
set -euo pipefail
cd "$(dirname "$0")"
SDK="${ANDROID_HOME:-$HOME/Android/Sdk}"
BT="$(ls -d "$SDK"/build-tools/* | sort -V | tail -1)"
JAR="$(ls -d "$SDK"/platforms/* | sort -V | tail -1)/android.jar"
KEY="${XDG_CONFIG_HOME:-$HOME/.config}/sidedeck/release.keystore"   # keep a backup: updates must use the same key
if [ ! -f "$KEY" ]; then
    mkdir -p "$(dirname "$KEY")"
    keytool -genkeypair -keystore "$KEY" -storepass sidedeck -alias sidedeck -keyalg RSA -keysize 3072 \
        -validity 20000 -dname "CN=SideDeck" 2>/dev/null
    chmod 600 "$KEY"
fi
rm -rf build && mkdir -p build/gen build/classes build/dex
"$BT/aapt2" compile --dir res -o build/res.zip
"$BT/aapt2" link -I "$JAR" --manifest AndroidManifest.xml --java build/gen -o build/base.apk build/res.zip
javac -nowarn -source 11 -target 11 -classpath "$JAR" -d build/classes \
    $(find src build/gen -name '*.java') 2>&1 | grep -v -E 'warning|^Note' || true
"$BT/d8" --release --min-api 26 --lib "$JAR" --output build/dex $(find build/classes -name '*.class')
(cd build/dex && zip -q ../base.apk classes.dex)
"$BT/zipalign" -f 4 build/base.apk build/aligned.apk
"$BT/apksigner" sign --ks "$KEY" --ks-pass pass:sidedeck --out ../SideDeck.apk build/aligned.apk
rm -rf build ../SideDeck.apk.idsig
ls -lh ../SideDeck.apk
