package io.github.vaibhavgabani.sidedeck;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.net.wifi.WifiManager;
import android.os.PowerManager;
import android.os.IBinder;

/**
 * Shows "Connected to your laptop" and keeps sound and the connection going while another app is in front or the
 * screen is off. Phones put Wi-Fi to sleep with the screen, so while connected it holds Wi-Fi and the processor
 * awake; both are released the moment the connection ends.
 */
public final class KeepAlive extends Service {
    private WifiManager.WifiLock wifi;
    private PowerManager.WakeLock cpu;

    @Override
    public int onStartCommand(Intent i, int flags, int id) {
        getSystemService(NotificationManager.class).createNotificationChannel(
                new NotificationChannel("link", "Connection", NotificationManager.IMPORTANCE_LOW));
        String host = i == null ? null : i.getStringExtra("host");
        startForeground(1, new Notification.Builder(this, "link").setSmallIcon(R.drawable.ic_laptop)
                .setContentTitle("Connected to " + (host == null ? "your laptop" : host)).setContentText("Tap to open SideDeck")
                .setContentIntent(PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class), 0x04000000)).build());
        if (wifi == null) {
            wifi = getApplicationContext().getSystemService(WifiManager.class)
                    .createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "SideDeck:link");
            wifi.setReferenceCounted(false);
            wifi.acquire();
            cpu = getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "SideDeck:link");
            cpu.setReferenceCounted(false);
            cpu.acquire();
        }
        return START_NOT_STICKY;
    }

    @Override
    public void onDestroy() {
        if (wifi != null) wifi.release();
        if (cpu != null) cpu.release();
        wifi = null;
        cpu = null;
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent i) {
        return null;
    }
}
