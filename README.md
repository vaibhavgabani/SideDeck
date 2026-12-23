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

1. **[Download SideDeck.apk](https://github.com/vaibhavgabani/SideDeck/releases/latest/download/SideDeck.apk)** on
   the device and open it. If Play Protect asks, choose **More details**, **Install anyway**.
   If it stays on "Installing" for minutes, Play Protect is waiting for Google: turn on Airplane mode, install, then
   turn it off again.
2. Open SideDeck on the device and on the laptop, both on the same Wi-Fi.
3. The device appears in the laptop's list. Press **Connect**, check that both screens show the **same number**,
   and confirm on both.

That is all: no developer options. Next time just open SideDeck on the device; it connects by itself.

The link is encrypted, and after pairing only that laptop and that device can use it.

### 3. Video, cover, lyrics and Gemini

In SideDeck on the laptop press **Add** next to your browser, then close the browser completely and open it again.
This adds a small extension. Browsers do not let other apps see a tab's video or subtitles, so it is needed for those.
Play, pause and volume work without it.

## Optional: USB or wireless debugging

With debugging on, the laptop can also install and open the app for you, and your laptop's mouse and keyboard work
on Android devices without Bluetooth. Turn on **USB debugging** (Android: Developer options. FydeOS: Android
settings, ADB debugging), plug in by USB or use the same Wi-Fi, and press **Connect**. Tick **Always allow**.

**Without a cable (Android 11 and newer):** in Developer options open **Wireless debugging**, **Pair device with
pairing code**; SideDeck on the laptop shows **Phone ready to pair**, type the 6-digit code there.

## One mouse and keyboard

In SideDeck turn on **Use them on my devices too**.

- **Any device with Bluetooth (FydeOS, phones, tablets):** press **Pair**, then choose SideDeck in the device's
  Bluetooth settings.
- **Android with debugging on:** nothing else to do while connected.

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
