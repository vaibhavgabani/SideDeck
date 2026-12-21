package io.github.vaibhavgabani.sidedeck;

import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothProfile;
import android.content.Context;
import android.content.Intent;
import android.media.AudioManager;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import org.json.JSONArray;
import org.json.JSONObject;

/** This device's own volume, brightness and Bluetooth. FydeOS does not let apps change its volume,
 * so there the slider sets the level of the sound SideDeck itself plays. */
final class Device {
    private final Context c;
    private final BluetoothAdapter bt = BluetoothAdapter.getDefaultAdapter();
    private final AudioManager audio;
    private BluetoothProfile a2dp;
    final boolean fyde;
    final String name;

    Device(Context c) {
        this.c = c;
        audio = c.getSystemService(AudioManager.class);
        fyde = c.getPackageManager().hasSystemFeature("org.chromium.arc");
        String n = Settings.Global.getString(c.getContentResolver(), "device_name");
        name = fyde ? "FydeOS" : n == null || n.isEmpty() ? Build.MODEL : n;
        if (bt != null) try {
            bt.getProfileProxy(c, new BluetoothProfile.ServiceListener() {
                @Override
                public void onServiceConnected(int p, BluetoothProfile x) {
                    a2dp = x;
                }

                @Override
                public void onServiceDisconnected(int p) {
                    a2dp = null;
                }
            }, BluetoothProfile.A2DP);
        } catch (Exception ignored) {
        }
    }

    int volume() {
        if (fyde || audio.isVolumeFixed()) return Math.round(Sound.gain * 100);
        return Math.round(audio.getStreamVolume(AudioManager.STREAM_MUSIC) * 100f / audio.getStreamMaxVolume(AudioManager.STREAM_MUSIC));
    }

    void setVolume(int v) {
        if (fyde || audio.isVolumeFixed()) {
            Sound.gain = v / 100f;
            return;
        }
        try {
            audio.setStreamVolume(AudioManager.STREAM_MUSIC,
                    Math.round(v * audio.getStreamMaxVolume(AudioManager.STREAM_MUSIC) / 100f), 0);
        } catch (SecurityException ignored) {   // Do Not Disturb is on
        }
    }

    int brightness() {
        return Math.round(Settings.System.getInt(c.getContentResolver(), Settings.System.SCREEN_BRIGHTNESS, 255) / 2.55f);
    }

    void setBrightness(int v) {
        if (Settings.System.canWrite(c)) {
            Settings.System.putInt(c.getContentResolver(), Settings.System.SCREEN_BRIGHTNESS,
                    Math.round(Math.max(5, Math.min(100, v)) * 2.55f));
        } else {
            c.startActivity(new Intent(Settings.ACTION_MANAGE_WRITE_SETTINGS, Uri.parse("package:" + c.getPackageName())));
        }
    }

    JSONObject bluetooth() {
        if (bt == null) return null;
        try {
            JSONArray a = new JSONArray();
            for (BluetoothDevice d : bt.getBondedDevices())
                a.put(new JSONObject().put("id", d.getAddress()).put("name", d.getName() == null ? d.getAddress() : d.getName())
                        .put("connected", connected(d)));
            return new JSONObject().put("on", bt.isEnabled()).put("devices", a);
        } catch (Exception e) {
            return null;
        }
    }

    private static boolean connected(BluetoothDevice d) {
        try {
            return (Boolean) BluetoothDevice.class.getMethod("isConnected").invoke(d);
        } catch (Exception e) {
            return false;
        }
    }

    /** False when Android wants the user to do it in Settings. */
    boolean power(boolean on) {
        try {
            return bt != null && (on ? bt.enable() : bt.disable());
        } catch (SecurityException e) {
            return false;
        }
    }

    /** False when FydeOS refuses, so the caller can open its Bluetooth settings instead. */
    boolean connect(String address, boolean on) {
        try {
            BluetoothDevice d = bt.getRemoteDevice(address);
            return (Boolean) a2dp.getClass().getMethod(on ? "connect" : "disconnect", BluetoothDevice.class).invoke(a2dp, d);
        } catch (Exception e) {
            return false;
        }
    }

    void openBluetoothSettings() {
        try {
            c.startActivity(new Intent(Settings.ACTION_BLUETOOTH_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        } catch (Exception ignored) {
        }
    }
}
