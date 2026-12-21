# SideDeck

Use a spare tablet, FydeOS device or Android phone as a second screen and touch control deck for your Linux laptop.

| Mode | What the device does |
|---|---|
| **Control** | Music and video from any browser tab, lyrics, volume, brightness, sound output, Bluetooth, touchpad, keyboard, shortcuts, Gemini |
| **Extend** | A real extra monitor, with touch |
| **Duplicate** | The same picture as the laptop, with touch |

Your laptop's mouse and keyboard can also cross over to the device: push the pointer past the screen edge, or press **Ctrl+Alt+S**.

Everything stays on your own network. There is no account and no cloud.

## Set up

### 1. Laptop (Ubuntu 24.04 or newer, standard desktop)

**[Download sidedeck.deb](https://github.com/vaibhavgabani/SideDeck/releases/latest/download/sidedeck.deb)**, double-click it
and press Install. Then open **SideDeck** from your apps.

Or in a terminal:

```bash
cd /tmp && wget https://github.com/vaibhavgabani/SideDeck/releases/latest/download/sidedeck.deb && sudo apt install -y ./sidedeck.deb
```

### 2. Phone, tablet or FydeOS

1. Turn on **USB debugging** (Android: Settings, Developer options. FydeOS: Android settings, ADB debugging).
2. Plug it in by USB, or put FydeOS on the same Wi-Fi.
3. In SideDeck on the laptop press **Connect**. On the device tick **Always allow from this computer** and press Allow.

SideDeck puts its app on the device for you. To install it yourself first:
**[Download SideDeck.apk](https://github.com/vaibhavgabani/SideDeck/releases/latest/download/SideDeck.apk)** on the device and open it.

### 3. Video, cover, lyrics and Gemini

In SideDeck on the laptop press **Add** next to your browser, then close the browser completely and open it again.
This adds a small extension. Browsers do not let other apps see a tab's video or subtitles, so it is needed for those.
Play, pause and volume work without it.

## More ways to connect

**No cable? (Android 11 and newer)** On the phone open Developer options, **Wireless debugging**, **Pair device with
pairing code**. SideDeck on the laptop then shows **Phone ready to pair**: type the 6-digit code there. This is
needed once; after that keep Wireless debugging on and press Connect.

Google Play Protect does not know this app, so it may ask. Choose **More details**, **Install anyway** if you trust it.

For a phone on a cable, press **Use Wi-Fi** once and you can unplug it (repeat after the phone restarts).

## One mouse and keyboard

In SideDeck turn on **Use them on my devices too**.

- **Android phones and tablets:** nothing else to do while connected.
- **FydeOS and anything else with Bluetooth:** press **Pair**, then choose SideDeck in the device's Bluetooth settings.

## Good to know

- FydeOS does not let apps change its system volume. SideDeck's slider there changes the sound SideDeck plays.
- Lyrics are the video's own subtitles, so a video without subtitles shows none.
- Gemini support types into the Gemini web page. If Google changes that page it may need an update.
- The extension can read pages you open, because it has to find the player in any tab. It only talks to `127.0.0.1`.
- Turn off USB debugging on devices you no longer use with SideDeck.

- If **Add** does not work in your browser, open its extensions page, turn on Developer mode, press **Load unpacked** and
  choose the `browser-extension` folder from this repository.
- Pairing a phone by code may not work with the ADB version that Ubuntu ships. Connect it by USB once instead.

## Building it yourself

| What | How |
|---|---|
| Run from source | `git clone` this repository, then `./install.sh` |
| `SideDeck.apk` | `android/build.sh` (Android SDK and a JDK, no Gradle) |
| `SideDeck.crx` | `browser-extension/pack.py` |
| `sidedeck.deb` | `./build-deb.sh` |

The signing keys are created in `~/.config/sidedeck` and are never part of the repository.
