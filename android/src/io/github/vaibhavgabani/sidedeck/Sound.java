package io.github.vaibhavgabani.sidedeck;

import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.AudioTrack;
import android.media.MediaRecorder;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.Socket;

/** Plays the laptop's sound on this device ("speaker"), or sends this device's microphone to it ("mic"). */
final class Sound {
    private static final int RATE = 48000;
    static volatile float gain = 1;        // SideDeck's own level, for devices that do not let apps set the volume
    private final String token;
    private final boolean speaker;
    private volatile boolean running = true;
    private volatile Socket socket;

    Sound(String token, boolean speaker) {
        this.token = token;
        this.speaker = speaker;
        Thread t = new Thread(this::loop, speaker ? "speaker" : "mic");
        t.setPriority(Thread.MAX_PRIORITY);
        t.start();
    }

    void stop() {
        running = false;
        Socket s = socket;
        if (s != null) try { s.close(); } catch (Exception ignored) { }
    }

    private void loop() {
        while (running) {
            try (Socket s = Link.open(token, speaker ? "speaker" : "mic")) {
                socket = s;
                if (speaker) play(s.getInputStream());
                else record(s.getOutputStream());
            } catch (Exception e) {
                if (running) android.util.Log.w("SideDeck", "sound: " + e);
            }
            if (running) try { Thread.sleep(700); } catch (InterruptedException e) { return; }
        }
    }

    private void play(InputStream in) throws Exception {
        int min = AudioTrack.getMinBufferSize(RATE, AudioFormat.CHANNEL_OUT_STEREO, AudioFormat.ENCODING_PCM_16BIT);
        AudioTrack t = new AudioTrack.Builder()
                .setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA)
                        .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC).build())
                .setAudioFormat(new AudioFormat.Builder().setSampleRate(RATE).setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                        .setChannelMask(AudioFormat.CHANNEL_OUT_STEREO).build())
                .setBufferSizeInBytes(Math.max(min, RATE * 4 * 140 / 1000)).setTransferMode(AudioTrack.MODE_STREAM).build();
        try {
            float g = -1;
            byte[] b = new byte[7680];
            t.play();
            int have = 0;
            while (running) {
                int n = in.read(b, have, b.length - have);
                if (n < 0) return;
                have += n;
                int whole = have & ~3;
                if (g != gain) t.setVolume(g = gain);
                // Non-blocking: when Wi-Fi delivers a late burst the excess is dropped, so sound never lags behind.
                if (whole > 0) t.write(b, 0, whole, AudioTrack.WRITE_NON_BLOCKING);
                System.arraycopy(b, whole, b, 0, have - whole);
                have -= whole;
            }
        } finally {
            t.release();
        }
    }

    private void record(OutputStream out) throws Exception {
        int min = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT);
        AudioRecord r = new AudioRecord(MediaRecorder.AudioSource.VOICE_COMMUNICATION, RATE, AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT, Math.max(min, RATE * 2 / 10));
        try {
            r.startRecording();
            byte[] b = new byte[1920];
            while (running) {
                int n = r.read(b, 0, b.length);
                if (n < 0) throw new Exception("microphone " + n);
                out.write(b, 0, n);
            }
        } finally {
            r.release();
        }
    }
}
