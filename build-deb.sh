#!/bin/bash
# Builds sidedeck.deb, the double-click installer for Ubuntu. Needs only dpkg-deb.
set -euo pipefail
cd "$(dirname "$0")"
VERSION="${1:-$(sed -n 's/.*versionName="\([^"]*\)".*/\1/p' android/AndroidManifest.xml)}"
ID=io.github.vaibhavgabani.SideDeck
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT; chmod 755 "$T"
install -d "$T"/{DEBIAN,usr/bin,usr/lib/sidedeck/laptop,usr/share/applications,usr/share/icons/hicolor/scalable/apps}
install -m644 laptop/*.py laptop/extension.json laptop/icon.svg "$T/usr/lib/sidedeck/laptop/"
install -m644 SideDeck.apk SideDeck.crx "$T/usr/lib/sidedeck/"
install -m644 laptop/icon.svg "$T/usr/share/icons/hicolor/scalable/apps/$ID.svg"
printf '#!/bin/sh\nexec /usr/bin/python3 /usr/lib/sidedeck/laptop/app.py "$@"\n' > "$T/usr/bin/sidedeck"
chmod 755 "$T/usr/bin/sidedeck"
cat > "$T/usr/share/applications/$ID.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=SideDeck
Comment=Use a tablet or phone as a second screen and control deck
Exec=sidedeck
Icon=$ID
Categories=Utility;
StartupWMClass=$ID
EOF
chmod 644 "$T/usr/share/applications/$ID.desktop"
cat > "$T/DEBIAN/control" <<EOF
Package: sidedeck
Version: $VERSION
Architecture: all
Maintainer: Vaibhav Gabani <vaibhavgabani@users.noreply.github.com>
Section: utils
Priority: optional
Homepage: https://github.com/vaibhavgabani/SideDeck
Depends: python3 (>= 3.10), python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1, gir1.2-soup-3.0, gir1.2-gstreamer-1.0, gstreamer1.0-pipewire, gstreamer1.0-plugins-base, gstreamer1.0-plugins-good, gstreamer1.0-plugins-ugly, pulseaudio-utils, wireplumber, libei1, openssl, adb, avahi-utils, pkexec, iproute2
Recommends: gstreamer1.0-vaapi
Description: Second screen and touch control deck for your laptop
 Use a spare tablet, FydeOS device or Android phone as an extra monitor,
 a mirror, or a control deck for music, video, sound and more.
EOF
dpkg-deb --root-owner-group -Zxz --build "$T" sidedeck.deb >/dev/null
ls -lh sidedeck.deb
