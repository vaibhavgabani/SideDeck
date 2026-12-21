package io.github.vaibhavgabani.sidedeck;

import android.media.MediaCodec;
import android.media.MediaFormat;
import android.util.Log;
import android.view.Surface;
import java.io.DataInputStream;
import java.io.OutputStream;
import java.net.Socket;
import java.nio.ByteBuffer;

/** Receives H.264 frames and shows them with the hardware decoder as soon as they are ready. */
final class Video {
    private final Surface surface;
    private final String token;
    private final int w, h;
    private volatile boolean running = true;
    private volatile Socket socket;

    Video(Surface surface, String token, int w, int h) {
        this.surface = surface;
        this.token = token;
        this.w = w;
        this.h = h;
        new Thread(this::loop, "video").start();
    }

    void stop() {
        running = false;
        Socket s = socket;
        if (s != null) try { s.close(); } catch (Exception ignored) { }
    }

    private void loop() {
        while (running) {
            MediaCodec codec = null;
            Thread shower = null;
            try (Socket s = Link.open(token, "video")) {
                socket = s;
                s.setReceiveBufferSize(1 << 20);
                DataInputStream in = new DataInputStream(s.getInputStream());
                OutputStream ack = s.getOutputStream();
                MediaFormat f = MediaFormat.createVideoFormat("video/avc", w, h);
                f.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, 4 << 20);
                f.setInteger(MediaFormat.KEY_PRIORITY, 0);
                f.setInteger("low-latency", 1);
                codec = MediaCodec.createDecoderByType("video/avc");
                codec.configure(f, surface, null, 0);
                codec.start();
                Log.i("SideDeck", "decoder " + codec.getName());
                final MediaCodec c = codec;
                shower = new Thread(() -> show(c, ack), "video-show");
                shower.start();
                byte[] buf = new byte[1 << 20];
                while (running) {
                    int n = in.readInt(), seq = in.readInt();
                    if (n < 0 || n > 4 << 20) throw new Exception("bad frame");
                    if (n > buf.length) buf = new byte[n];
                    in.readFully(buf, 0, n);
                    reply(ack, 'r', seq);
                    int i = codec.dequeueInputBuffer(1000000);
                    if (i < 0) throw new Exception("decoder stalled");
                    ByteBuffer b = codec.getInputBuffer(i);
                    b.put(buf, 0, n);
                    codec.queueInputBuffer(i, 0, n, seq, 0);
                }
            } catch (Exception e) {
                if (running) Log.w("SideDeck", "video: " + e);
            }
            if (shower != null) {
                shower.interrupt();
                try { shower.join(500); } catch (InterruptedException ignored) { }
            }
            if (codec != null) try { codec.release(); } catch (Exception ignored) { }
            if (running) try { Thread.sleep(700); } catch (InterruptedException e) { return; }
        }
    }

    private void show(MediaCodec c, OutputStream ack) {
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        try {
            while (running && !Thread.interrupted()) {
                int i = c.dequeueOutputBuffer(info, 20000);
                if (i >= 0) {
                    c.releaseOutputBuffer(i, true);
                    reply(ack, 'o', (int) info.presentationTimeUs);
                }
            }
        } catch (Exception ignored) {
        }
    }

    private static void reply(OutputStream o, char kind, int seq) throws Exception {
        byte[] b = {(byte) kind, (byte) (seq >> 24), (byte) (seq >> 16), (byte) (seq >> 8), (byte) seq};
        synchronized (o) { o.write(b); }
    }
}
