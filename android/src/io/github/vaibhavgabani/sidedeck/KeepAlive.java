package io.github.vaibhavgabani.sidedeck;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.os.IBinder;

/** Shows "Connected to your laptop" and keeps sound and the connection going while another app is in front. */
public final class KeepAlive extends Service {
    @Override
    public int onStartCommand(Intent i, int flags, int id) {
        getSystemService(NotificationManager.class).createNotificationChannel(
                new NotificationChannel("link", "Connection", NotificationManager.IMPORTANCE_LOW));
        String host = i == null ? null : i.getStringExtra("host");
        startForeground(1, new Notification.Builder(this, "link").setSmallIcon(R.drawable.ic_laptop)
                .setContentTitle("Connected to " + (host == null ? "your laptop" : host)).setContentText("Tap to open SideDeck")
                .setContentIntent(PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class), 0x04000000)).build());
        return START_NOT_STICKY;
    }

    @Override
    public IBinder onBind(Intent i) {
        return null;
    }
}
