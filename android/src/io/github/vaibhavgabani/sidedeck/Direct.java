package io.github.vaibhavgabani.sidedeck;

import android.content.Context;
import android.content.SharedPreferences;
import android.os.Handler;
import android.os.Looper;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.net.Socket;
import java.security.KeyPairGenerator;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.security.Principal;
import java.security.PrivateKey;
import java.security.SecureRandom;
import java.security.cert.X509Certificate;
import java.security.spec.ECGenParameterSpec;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import javax.net.ssl.KeyManager;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLEngine;
import javax.net.ssl.SSLServerSocket;
import javax.net.ssl.SSLSocket;
import javax.net.ssl.TrustManager;
import javax.net.ssl.X509ExtendedKeyManager;
import javax.net.ssl.X509TrustManager;
import org.json.JSONObject;

/**
 * Direct Wi-Fi link: this app listens on port 7390 and the laptop connects to it (so no debugging is needed, and
 * the laptop's firewall can stay shut). Both sides use TLS with their own certificate. Only laptops whose
 * certificate was saved during pairing may use the connection, and pairing means the user saw the same 6-digit
 * number on both screens.
 */
final class Direct {
    static final int PORT = 7390;
    private static final String ALIAS = "sidedeck";

    interface Pairing {
        /** Called on the main thread. Answer with p.answer(true or false). */
        void onPairing(String laptop, String code, Direct.Ask p);

        void onPaired(String laptop);
    }

    /** One pairing question waiting for the user here. */
    static final class Ask {
        final BlockingQueue<Boolean> here = new ArrayBlockingQueue<>(1);
        volatile boolean over;

        void answer(boolean yes) {
            here.offer(yes);
        }
    }

    private static Direct running;
    static volatile boolean canPair;
    /** Why the Wi-Fi link is not running, shown on the first screen; empty when it is fine. */
    static volatile String problem = "";
    private final Context c;
    private final SharedPreferences pins;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private final BlockingQueue<Socket> control = new ArrayBlockingQueue<>(2), video = new ArrayBlockingQueue<>(2),
            speaker = new ArrayBlockingQueue<>(2), mic = new ArrayBlockingQueue<>(2);
    private final AtomicInteger open = new AtomicInteger();
    private volatile SSLServerSocket server;
    final String mine;
    private final SSLContext tls;
    private Pairing listener;

    static synchronized Direct start(Context c, Pairing p) {
        if (running == null) {
            try {
                running = new Direct(c.getApplicationContext());
                new Thread(running::serve, "direct").start();
            } catch (Throwable e) {
                problem = "Wi-Fi link could not start: " + e;
                android.util.Log.w("SideDeck", problem, e);
                return null;
            }
        }
        running.listener = p;
        return running;
    }

    static synchronized void stop() {
        if (running != null) {
            try { running.server.close(); } catch (Exception ignored) { }
            running = null;
        }
    }

    static Direct get() {
        return running;
    }

    private Direct(Context c) throws Exception {
        this.c = c;
        pins = c.getSharedPreferences("laptops", 0);
        KeyStore ks = KeyStore.getInstance("AndroidKeyStore");
        ks.load(null);
        if (!ks.containsAlias(ALIAS)) {
            KeyPairGenerator g = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, "AndroidKeyStore");
            g.initialize(new KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_SIGN | KeyProperties.PURPOSE_VERIFY)
                    .setAlgorithmParameterSpec(new ECGenParameterSpec("secp256r1"))
                    .setDigests(KeyProperties.DIGEST_NONE, KeyProperties.DIGEST_SHA256, KeyProperties.DIGEST_SHA384,
                            KeyProperties.DIGEST_SHA512)
                    .setCertificateSubject(new javax.security.auth.x500.X500Principal("CN=SideDeck")).build());
            g.generateKeyPair();
        }
        X509Certificate cert = (X509Certificate) ks.getCertificate(ALIAS);
        PrivateKey key = (PrivateKey) ks.getKey(ALIAS, null);
        mine = hex(MessageDigest.getInstance("SHA-256").digest(cert.getEncoded()));
        tls = SSLContext.getInstance("TLS");
        tls.init(new KeyManager[]{new X509ExtendedKeyManager() {
            @Override public String chooseEngineServerAlias(String t, Principal[] i, SSLEngine e) { return ALIAS; }
            @Override public String chooseServerAlias(String t, Principal[] i, Socket s) { return ALIAS; }
            @Override public String[] getServerAliases(String t, Principal[] i) { return new String[]{ALIAS}; }
            @Override public String chooseClientAlias(String[] t, Principal[] i, Socket s) { return null; }
            @Override public String[] getClientAliases(String t, Principal[] i) { return null; }
            @Override public X509Certificate[] getCertificateChain(String a) { return new X509Certificate[]{cert}; }
            @Override public PrivateKey getPrivateKey(String a) { return key; }
        }}, new TrustManager[]{new X509TrustManager() {
            // Any certificate may connect; handle() then checks it against the saved ones.
            @Override public void checkClientTrusted(X509Certificate[] ch, String a) { }
            @Override public void checkServerTrusted(X509Certificate[] ch, String a) { }
            @Override public X509Certificate[] getAcceptedIssuers() { return new X509Certificate[0]; }
        }}, new SecureRandom());
    }

    boolean paired() {
        return !pins.getAll().isEmpty();
    }

    void trust(String laptop, String host) {
        if (laptop.matches("[0-9a-f]{64}")) pins.edit().putString(laptop, host).apply();
    }

    private void serve() {
        try {
            // Bound in one step: Android's TLS library does not offer unbound server sockets.
            server = (SSLServerSocket) tls.getServerSocketFactory().createServerSocket(PORT, 8);
            server.setNeedClientAuth(true);
            problem = "";
            while (running == this) {
                Socket s = server.accept();
                if (open.incrementAndGet() > 12) {
                    open.decrementAndGet();
                    s.close();
                    continue;
                }
                new Thread(() -> {
                    try { handle((SSLSocket) s); } finally { open.decrementAndGet(); }
                }, "direct-in").start();
            }
        } catch (Throwable e) {
            if (running == this) {
                problem = "Wi-Fi link stopped: " + e;
                android.util.Log.w("SideDeck", problem, e);
                synchronized (Direct.class) { if (running == this) running = null; }
            }
        }
    }

    private void handle(SSLSocket s) {
        boolean keep = false;
        try {
            s.setSoTimeout(8000);
            s.setTcpNoDelay(true);
            s.startHandshake();
            String laptop = hex(MessageDigest.getInstance("SHA-256").digest(
                    s.getSession().getPeerCertificates()[0].getEncoded()));
            DataInputStream in = new DataInputStream(s.getInputStream());
            DataOutputStream out = new DataOutputStream(s.getOutputStream());
            JSONObject m = read(in);
            String role = m.optString("role");
            if (role.equals("probe")) {
                write(out, new JSONObject().put("name", Link.name).put("id", Link.id()).put("v", Link.VERSION));
            } else if (role.equals("pair")) {
                pair(s, in, out, laptop, m);
            } else if (pins.contains(laptop)) {
                BlockingQueue<Socket> q = role.equals("control") ? control : role.equals("video") ? video
                        : role.equals("speaker") ? speaker : role.equals("mic") ? mic : null;
                if (q != null) {
                    s.setSoTimeout(role.equals("control") ? 30000 : 0);
                    keep = true;
                    while (!q.offer(s)) {          // a newer connection replaces one nobody picked up
                        Socket old = q.poll();
                        if (old != null) old.close();
                    }
                }
            }
        } catch (Exception e) {
            android.util.Log.i("SideDeck", "direct connection ended: " + e);
        } finally {
            if (!keep) try { s.close(); } catch (Exception ignored) { }
        }
    }

    /** Wait for the laptop to open a connection for this role. */
    Socket take(String role, long ms) throws InterruptedException {
        BlockingQueue<Socket> q = role.equals("control") ? control : role.equals("video") ? video
                : role.equals("speaker") ? speaker : mic;
        return q.poll(ms, TimeUnit.MILLISECONDS);
    }

    private void pair(SSLSocket s, DataInputStream in, DataOutputStream out, String laptop, JSONObject m) throws Exception {
        if (!canPair) {
            write(out, new JSONObject().put("error", "Open SideDeck on the device and stay on its first screen"));
            return;
        }
        String host = m.optString("host", "Laptop"), commit = m.optString("commit");
        byte[] r = new byte[16];
        new SecureRandom().nextBytes(r);
        String mineNonce = hex(r);
        write(out, new JSONObject().put("name", Link.name).put("id", Link.id()).put("nonce", mineNonce));
        String theirs = read(in).optString("nonce");
        if (theirs.length() != 32 || !digest("commit", mine, laptop, theirs).equals(commit)) return;
        long n = Long.parseLong(digest("code", mine, laptop, mineNonce, theirs).substring(0, 15), 16) % 1000000;
        String code = String.format("%06d", n);
        Ask ask = new Ask();
        ui.post(() -> { if (listener != null) listener.onPairing(host, code.substring(0, 3) + " " + code.substring(3), ask); });
        s.setSoTimeout(130000);
        Thread wait = new Thread(() -> {               // the laptop may say "different" first
            try {
                if (!read(in).optBoolean("ok")) ask.answer(false);
                else theirOk = true;
            } catch (Exception e) {
                ask.answer(false);
            }
            synchronized (ask) { ask.notifyAll(); }
        });
        theirOk = false;
        wait.start();
        Boolean yes = ask.here.poll(125, TimeUnit.SECONDS);
        ask.over = true;
        write(out, new JSONObject().put("ok", yes != null && yes));
        wait.join(125000);
        if (yes != null && yes && theirOk) {
            trust(laptop, host);
            ui.post(() -> { if (listener != null) listener.onPaired(host); });
        } else {
            ui.post(() -> { if (listener != null) listener.onPaired(null); });
        }
    }

    private volatile boolean theirOk;

    private static String digest(String label, String... parts) throws Exception {
        StringBuilder b = new StringBuilder("SideDeck ").append(label);
        for (String p : parts) b.append('|').append(p);
        return hex(MessageDigest.getInstance("SHA-256").digest(b.toString().getBytes("UTF-8")));
    }

    private static JSONObject read(DataInputStream in) throws Exception {
        int n = in.readInt();
        if (n < 0 || n > 4096) throw new Exception("too long");
        byte[] b = new byte[n];
        in.readFully(b);
        return new JSONObject(new String(b, "UTF-8"));
    }

    private static void write(DataOutputStream out, JSONObject m) throws Exception {
        byte[] b = m.toString().getBytes("UTF-8");
        out.writeInt(b.length);
        out.write(b);
        out.flush();
    }

    private static String hex(byte[] b) {
        StringBuilder s = new StringBuilder();
        for (byte x : b) s.append(String.format("%02x", x));
        return s.toString();
    }
}
