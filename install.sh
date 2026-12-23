#!/bin/bash
# Installs SideDeck on an Ubuntu (or Debian) laptop with GNOME. Run it again any time to update.
set -euo pipefail
REPO=https://github.com/vaibhavgabani/SideDeck.git
HERE="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)"

PACKAGES=(python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-soup-3.0 gir1.2-gstreamer-1.0 gstreamer1.0-pipewire
    gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-plugins-ugly gstreamer1.0-vaapi
    pulseaudio-utils wireplumber libei1 openssl git)
command -v adb >/dev/null || [ -x "$HOME/Android/Sdk/platform-tools/adb" ] || PACKAGES+=(adb)
MISSING=()
for p in "${PACKAGES[@]}"; do
    dpkg-query -W -f='${Status}' "$p" 2>/dev/null | grep -q 'ok installed' || MISSING+=("$p")
done
if [ ${#MISSING[@]} -gt 0 ]; then
    echo "Installing: ${MISSING[*]}"
    sudo apt-get update -qq
    sudo apt-get install -y "${MISSING[@]}"
fi

if [ -f "$HERE/laptop/app.py" ]; then
    DIR="$HERE"                            # run from a downloaded copy: use it where it is
else
    DIR="$HOME/.local/share/sidedeck"
    if [ -d "$DIR/.git" ]; then git -C "$DIR" pull --ff-only; else git clone --depth 1 "$REPO" "$DIR"; fi
fi

ID=io.github.vaibhavgabani.SideDeck
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications" "$HOME/.local/share/icons/hicolor/scalable/apps"
cp "$DIR/laptop/icon.svg" "$HOME/.local/share/icons/hicolor/scalable/apps/$ID.svg"
printf '#!/bin/sh\nexec /usr/bin/python3 "%s/laptop/app.py" "$@"\n' "$DIR" > "$HOME/.local/bin/sidedeck"
chmod +x "$HOME/.local/bin/sidedeck"
cat > "$HOME/.local/share/applications/$ID.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=SideDeck
Comment=Use a tablet or phone as a second screen and control deck
Exec=/usr/bin/python3 "$DIR/laptop/app.py"
Icon=$ID
Categories=Utility;
StartupWMClass=$ID
EOF
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true

[ "${XDG_SESSION_TYPE:-}" = wayland ] && [[ "${XDG_CURRENT_DESKTOP:-}" == *GNOME* ]] ||
    echo "Note: SideDeck needs GNOME on Wayland (the Ubuntu default) for Extend, Duplicate and touch."
echo
echo "SideDeck is installed. Open it from your apps, or run: sidedeck"
echo "Browser extension folder: $DIR/browser-extension"
