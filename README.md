# SideDeck

Use a spare tablet, FydeOS device or Android phone as a second screen and touch control deck for your Linux laptop.

| Mode | What the device does |
|---|---|
| **Control** | Music and video from any browser tab, lyrics, volume, brightness, sound output, Bluetooth, touchpad, keyboard, shortcuts, Gemini |
| **Extend** | A real extra monitor, with touch |
| **Duplicate** | The same picture as the laptop, with touch |

Your laptop's mouse and keyboard can also cross over to the device: push the pointer past the screen edge, or press **Ctrl+Alt+S**.

Everything stays on your own network. There is no account and no cloud.

## 1. Laptop

Needs Ubuntu 24.04 or newer with GNOME on Wayland (the default).

```bash
git clone https://github.com/vaibhavgabani/SideDeck.git ~/SideDeck && ~/SideDeck/install.sh
```

Open **SideDeck** from your apps. To update later, run `git -C ~/SideDeck pull && ~/SideDeck/install.sh`.

## 2. Phone, tablet or FydeOS

1. Turn on **USB debugging** (Android: Settings, Developer options. FydeOS: Android settings, ADB debugging).
2. Plug it in by USB, or put FydeOS on the same Wi-Fi.
3. In SideDeck on the laptop, press **Connect**. On the device, tick **Always allow from this computer** and press Allow.

SideDeck installs its app on the device by itself. To install it by hand instead, open
[SideDeck.apk](SideDeck.apk) on the device; it still needs step 3 once, to pair.

**No cable? (Android 11 and newer)** On the phone open Developer options, **Wireless debugging**, **Pair device with
pairing code**. SideDeck on the laptop then shows **Phone ready to pair**: type the 6-digit code there. This is
needed once; after that keep Wireless debugging on and press Connect.

Google Play Protect does not know this app, so it may ask. Choose **More details**, **Install anyway** if you trust it.

For a phone on a cable, press **Use Wi-Fi** once and you can unplug it (repeat after the phone restarts).

## 3. Browser extension (any tab, video, lyrics, Gemini)

In Brave or Chrome open `brave://extensions` or `chrome://extensions`, turn on **Developer mode**, press
**Load unpacked** and choose the `browser-extension` folder. Gemini uses the browser where you are signed in to it.

Without the extension you still get play, pause and seek for the browser's current player.

## 4. One mouse and keyboard

In SideDeck turn on **Use them on my devices too**.

- **Android phones and tablets:** nothing else to do while connected.
- **FydeOS and anything else with Bluetooth:** press **Pair**, then choose SideDeck in the device's Bluetooth settings.

## Good to know

- FydeOS does not let apps change its system volume. SideDeck's slider there changes the sound SideDeck plays.
- Lyrics are the video's own subtitles, so a video without subtitles shows none.
- Gemini support types into the Gemini web page. If Google changes that page it may need an update.
- The extension can read pages you open, because it has to find the player in any tab. It only talks to `127.0.0.1`.
- Turn off USB debugging on devices you no longer use with SideDeck.

## Building the Android app

`SideDeck.apk` is included. To change it, edit `android/` and run `android/build.sh` (needs the Android SDK and a JDK, no Gradle).
