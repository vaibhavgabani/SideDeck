package io.github.vaibhavgabani.sidedeck;

import android.os.Handler;
import android.os.Looper;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.util.concurrent.LinkedBlockingQueue;
import org.json.JSONObject;

/**
 * Connections to the laptop: through the ADB tunnel on localhost when there is one, otherwise the direct Wi-Fi
 * link (see Direct), where the laptop opens each connection. Reconnects by itself.
 */
final class Link {
    static final int PORT = 7391, VERSION = 4;
    static volatile Link current;
    static volatile boolean direct;

    interface Listener {
        void onLink(boolean up);
        void onMessage(JSONObject m);
    }

    private final Listener listener;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private final LinkedBlockingQueue<byte[]> out = new LinkedBlockingQueue<>(400);
    private volatile String token;
    static volatile String id = "", name = "";

    /** This device's id: the one the laptop gave it over ADB, or one it made up. */
    static String id() {
        return id;
    }
    private volatile boolean running;
    private volatile Socket socket;

    Link(String token, Listener l) {
        this.token = token;
        listener = l;
    }

    static Socket open(String token, String role) throws Exception {
        Socket s = null;
        if (!token.isEmpty()) try {
            s = new Socket();
            s.setTcpNoDelay(true);
            s.connect(new InetSocketAddress("127.0.0.1", PORT), 1500);
            direct = false;
        } catch (Exception e) {
            s = null;
        }
        Direct d = Direct.get();
        if (s == null && d != null) {
            Link l = current;
            if (!role.equals("control") && l != null) l.send("dial", "role", role);
            s = d.take(role, role.equals("control") ? 1500 : 6000);
            if (s != null && role.equals("control")) direct = true;
        }
        if (s == null) throw new java.io.IOException("no laptop");
        byte[] hello = new JSONObject().put("token", token).put("role", role).put("id", id).put("name", name)
                .put("v", VERSION).put("pin", d == null ? "" : d.mine).toString().getBytes("UTF-8");
        DataOutputStream o = new DataOutputStream(s.getOutputStream());
        byte[] all = new byte[hello.length + 4];
        all[2] = (byte) (hello.length >> 8);
        all[3] = (byte) hello.length;
        System.arraycopy(hello, 0, all, 4, hello.length);
        o.write(all);
        return s;
    }

    void start() {
        current = this;
        if (running) return;
        running = true;
        new Thread(this::loop, "link").start();
    }

    void stop() {
        running = false;
        close();
    }

    void setToken(String t) {
        if (!t.equals(token)) {
            token = t;
            close();
        }
    }

    private void close() {
        Socket s = socket;
        if (s != null) try { s.close(); } catch (Exception ignored) { }
    }

    private void loop() {
        while (running) {
            boolean up = false;
            Thread writer = null;
            try (Socket s = open(token, "control")) {
                socket = s;
                DataInputStream in = new DataInputStream(s.getInputStream());
                out.clear();
                writer = new Thread(() -> write(s), "link-write");
                writer.start();
                while (running) {
                    byte[] b = new byte[in.readInt()];
                    in.readFully(b);
                    JSONObject m = new JSONObject(new String(b, "UTF-8"));
                    if (m.optString("t").equals("pin") && Direct.get() != null)
                        Direct.get().trust(m.optString("pin"), m.optString("host"));
                    if (!up) {
                        up = true;
                        ui.post(() -> listener.onLink(true));
                    }
                    ui.post(() -> listener.onMessage(m));
                }
            } catch (Exception ignored) {
            }
            if (writer != null) writer.interrupt();
            if (up) ui.post(() -> listener.onLink(false));
            try { Thread.sleep(1500); } catch (InterruptedException e) { return; }
        }
    }

    private void write(Socket s) {
        try {
            DataOutputStream o = new DataOutputStream(s.getOutputStream());
            while (true) o.write(out.take());
        } catch (Exception e) {
            try { s.close(); } catch (Exception ignored) { }
        }
    }

    /** send("volume", "value", 40) */
    void send(String type, Object... kv) {
        try {
            JSONObject m = new JSONObject().put("t", type);
            for (int i = 0; i < kv.length; i += 2) m.put((String) kv[i], kv[i + 1]);
            byte[] b = m.toString().getBytes("UTF-8");
            byte[] all = new byte[b.length + 4];
            all[0] = (byte) (b.length >> 24);
            all[1] = (byte) (b.length >> 16);
            all[2] = (byte) (b.length >> 8);
            all[3] = (byte) b.length;
            System.arraycopy(b, 0, all, 4, b.length);
            out.offer(all);
        } catch (Exception ignored) {
        }
    }
}
