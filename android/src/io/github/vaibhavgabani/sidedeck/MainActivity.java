package io.github.vaibhavgabani.sidedeck;

import android.app.Activity;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.content.res.ColorStateList;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Color;
import android.graphics.SurfaceTexture;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.LayerDrawable;
import android.graphics.drawable.RippleDrawable;
import android.graphics.drawable.ScaleDrawable;
import android.os.Bundle;
import android.os.Handler;
import android.os.PowerManager;
import android.os.SystemClock;
import android.speech.RecognizerIntent;
import android.text.InputType;
import android.text.TextUtils;
import android.util.Base64;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.InputDevice;
import android.view.MotionEvent;
import android.view.Surface;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.view.TextureView;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.view.inputmethod.EditorInfo;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.SeekBar;
import android.widget.TextView;
import android.widget.Toast;
import org.json.JSONArray;
import org.json.JSONObject;

public final class MainActivity extends Activity implements Link.Listener, SurfaceHolder.Callback, Direct.Pairing {
    private static final int BG = 0xFF101418, CARD = 0xFF1B2127, RAISED = 0xFF2A323A,
            TEXT = 0xFFF1F4F7, DIM = 0xFFA3AEB9, ACCENT = 0xFF7AB8F5, INK = 0xFF0C1B2A;
    private static final String[][] MODES = {{"control", "Control"}, {"extend", "Extend"}, {"duplicate", "Duplicate"}};

    /** One set of music controls; the Control page and the screen-mode panel each have one. */
    private final class Player {
        TextView title, artist, now, total;
        ImageView play, prev, next, back, fwd;
        SeekBar seek;
        boolean held;
    }

    private Link link;
    private String token;
    private FrameLayout root;
    private View control, panel, handle;
    private SurfaceView screen;
    private Typer typer;
    private ImageView art, muteIcon, micIcon;
    private TextureView tabVideo;
    private Surface tabSurface;
    private FrameLayout stage;
    private String tabId = "";
    private int tvw, tvh;
    private Device device;
    private View devices;
    private TextView hostName, hostStatus, hostButton, answer, lineBefore, lineNow;
    private LinearLayout lyricsBox, viewPick;
    private ImageView[] viewButtons;
    private static final String[] VIEWS = {"video", "art", "lyrics"};
    private String view = "video";
    private EditText question;
    private LinearLayout btLaptop, btTablet;
    private View[] pages;
    private TextView[] pageTabs;
    private SeekBar myBright;
    private boolean myBrightHeld, myVolumeHeld;
    private int side = 1;
    private View[] sides;
    private TextView[] whichTabs;
    private LinearLayout outs;
    private String shownOuts = "";
    private SeekBar myVolume;
    private String host = "", sentTablet = "";
    private LinearLayout apps, sources;
    private SeekBar volume, bright;
    private boolean volumeHeld, brightHeld, surfaceReady, linked;
    private final Player big = new Player(), small = new Player();
    private final java.util.ArrayList<TextView[]> tabs = new java.util.ArrayList<>();
    private String mode = "off";
    private int vw = 1920, vh = 1080;
    private Video video;
    private long position, length, stamp;
    private boolean playing;
    private final Handler ui = new Handler();
    private final Runnable clock = new Runnable() {
        @Override
        public void run() {
            showTime();
            shareTablet();
            if (!linked) {
                if (Direct.get() == null) Direct.start(MainActivity.this, MainActivity.this);
                showDevices();
            }
            ui.postDelayed(this, 500);
        }
    };

    // ---- lifecycle ---------------------------------------------------------
    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        token = getPreferences(0).getString("token", "");
        takeToken(getIntent());
        host = getPreferences(0).getString("host", "");
        view = getPreferences(0).getString("view", "video");
        device = new Device(this);
        Link.name = device.name;
        link = new Link(token, this);
        layout();
    }

    private void takeToken(Intent i) {
        String d = i.getStringExtra("id");
        if (d != null && d.matches("[0-9A-Za-z._-]{1,64}")) getPreferences(0).edit().putString("id", d).apply();
        if (getPreferences(0).getString("id", "").isEmpty())
            getPreferences(0).edit().putString("id", "d" + java.util.UUID.randomUUID().toString().replace("-", "").substring(0, 16)).apply();
        Link.id = getPreferences(0).getString("id", "");
        String t = i.getStringExtra("token");
        if (t != null && t.matches("[0-9a-f]{48}")) {
            token = t;
            getPreferences(0).edit().putString("token", t).apply();
        }
    }

    @Override
    protected void onNewIntent(Intent i) {
        super.onNewIntent(i);
        takeToken(i);
        link.setToken(token);
    }

    @Override
    protected void onStart() {
        super.onStart();
        Direct.start(this, this);
        link.start();
        ui.removeCallbacks(clock);
        clock.run();
        syncVideo();
    }

    @Override
    protected void onStop() {
        super.onStop();
        ui.removeCallbacks(clock);
        stopVideo();                       // sound and the connection carry on in the background
    }

    @Override
    protected void onDestroy() {
        Direct.stop();
        setSpeaker(false);
        setMicrophone(false);
        link.stop();
        stopService(new Intent(this, KeepAlive.class));
        super.onDestroy();
    }

    private boolean kept;

    /** Asked once: Samsung and others otherwise pause background apps even while they hold Wi-Fi. */
    private void askToRunFreely() {
        PowerManager pm = getSystemService(PowerManager.class);
        if (device.fyde || getPreferences(0).getBoolean("askedPower", false)
                || pm.isIgnoringBatteryOptimizations(getPackageName())) return;
        getPreferences(0).edit().putBoolean("askedPower", true).apply();
        try {
            startActivity(new Intent(android.provider.Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                    android.net.Uri.parse("package:" + getPackageName())));
        } catch (Exception ignored) {
        }
    }

    private void keepAlive(boolean on) {
        if (on == kept) return;
        kept = on;
        Intent i = new Intent(this, KeepAlive.class).putExtra("host", host);
        try {
            if (on) startForegroundService(i);
            else stopService(i);
        } catch (IllegalStateException e) {    // newer Android: not while in the background; retried when opened
            kept = false;
        }
    }

    @Override
    public void onWindowFocusChanged(boolean f) {
        super.onWindowFocusChanged(f);
        Direct.canPair = f && !(linked && !mode.equals("off"));
        if (f) root.setSystemUiVisibility(View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY | View.SYSTEM_UI_FLAG_FULLSCREEN
                | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
    }

    @Override
    public void onBackPressed() {
        if (panel.getVisibility() == View.VISIBLE) panel.setVisibility(View.GONE);
        else if (handle.getVisibility() == View.VISIBLE) panel.setVisibility(View.VISIBLE);
        else super.onBackPressed();
    }

    // ---- layout that follows the screen ----------------------------------------
    private JSONObject lastState, lastApps;
    private Bitmap lastArt;
    private String shape = "";
    private int page;
    private boolean large, portrait;

    @Override
    public void onConfigurationChanged(android.content.res.Configuration c) {
        super.onConfigurationChanged(c);
        layout();
    }

    /** Builds the views for the current screen: one full page when large, tabbed pages when small. */
    private void layout() {
        android.content.res.Configuration c = getResources().getConfiguration();
        large = c.screenWidthDp >= 1100 && c.screenHeightDp >= 640;
        portrait = c.screenHeightDp > c.screenWidthDp;
        String now = large + "/" + portrait + "/" + c.screenWidthDp + "/" + c.screenHeightDp + "/" + c.densityDpi;
        if (now.equals(shape)) return;
        shape = now;
        stopVideo();
        surfaceReady = false;
        tabSurface = null;
        tabs.clear();
        shownPlayers = shownBt = shownOuts = sentTablet = "";
        CharSequence asked = question == null ? "" : question.getText(), said = answer == null ? null : answer.getText();
        build();
        question.setText(asked);
        if (said != null) answer.setText(said);
        showDevices();
        if (lastApps != null) showApps(lastApps.optJSONArray("apps"));
        art.setImageBitmap(lastArt);
        if (lastState != null && linked) state(lastState);
        root.post(() -> onWindowFocusChanged(hasWindowFocus()));
    }

    // ---- small view helpers ------------------------------------------------
    private int dp(float v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    private GradientDrawable round(int color, float r) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(color);
        d.setCornerRadius(dp(r));
        return d;
    }

    private TextView text(String s, float size, int color) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(size);
        t.setTextColor(color);
        t.setSingleLine(true);
        t.setEllipsize(TextUtils.TruncateAt.END);
        return t;
    }

    private void pressable(View v, int color, float r, Runnable go) {
        v.setBackground(new RippleDrawable(ColorStateList.valueOf(0x40FFFFFF), round(color, r), round(Color.WHITE, r)));
        v.setClickable(true);
        v.setOnClickListener(x -> go.run());
    }

    private ImageView icon(int res, String label, int size, int pad, int color, Runnable go) {
        ImageView v = new ImageView(this);
        v.setImageResource(res);
        v.setContentDescription(label);
        v.setPadding(dp(pad), dp(pad), dp(pad), dp(pad));
        pressable(v, color, size / 2f, go);
        v.setLayoutParams(new LinearLayout.LayoutParams(dp(size), dp(size)));
        return v;
    }

    private LinearLayout box(boolean vertical) {
        LinearLayout l = new LinearLayout(this);
        l.setOrientation(vertical ? LinearLayout.VERTICAL : LinearLayout.HORIZONTAL);
        l.setGravity(vertical ? Gravity.START : Gravity.CENTER_VERTICAL);
        return l;
    }

    private LinearLayout card() {
        LinearLayout l = box(true);
        l.setBackground(round(CARD, 24));
        int p = large ? 26 : 16;
        l.setPadding(dp(p), dp(p), dp(p), dp(p));
        return l;
    }

    private LinearLayout.LayoutParams lp(int w, int h, float weight, int left, int top) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(w > 0 ? dp(w) : w, h > 0 ? dp(h) : h, weight);
        p.setMargins(dp(left), dp(top), 0, 0);
        return p;
    }

    private static final int FILL = ViewGroup.LayoutParams.MATCH_PARENT, WRAP = ViewGroup.LayoutParams.WRAP_CONTENT;

    private interface Slide {
        void to(int v, boolean done);
    }

    private SeekBar slider(String label, int max, boolean big, Slide s) {
        SeekBar b = new SeekBar(this);
        b.setMax(max);
        b.setContentDescription(label);
        b.setPadding(dp(16), dp(large ? 14 : 8), dp(16), dp(large ? 14 : 8));
        GradientDrawable track = round(RAISED, 12), fill = round(ACCENT, 12), knob = round(TEXT, 16);
        knob.setSize(dp(big ? 32 : 24), dp(big ? 32 : 24));
        LayerDrawable bar = new LayerDrawable(new Drawable[]{track, new ScaleDrawable(fill, Gravity.START, 1, -1)});
        bar.setId(0, android.R.id.background);
        bar.setId(1, android.R.id.progress);
        for (int i = 0; i < 2; i++) {
            bar.setLayerHeight(i, dp(big ? 16 : 10));
            bar.setLayerGravity(i, Gravity.CENTER_VERTICAL | Gravity.FILL_HORIZONTAL);
        }
        b.setProgressDrawable(bar);
        b.setThumb(knob);
        b.setSplitTrack(false);
        b.setMinimumHeight(dp(large ? 48 : 40));
        b.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override
            public void onProgressChanged(SeekBar x, int v, boolean user) {
                if (user) s.to(v, false);
            }

            @Override
            public void onStartTrackingTouch(SeekBar x) {
                s.to(x.getProgress(), false);
            }

            @Override
            public void onStopTrackingTouch(SeekBar x) {
                s.to(x.getProgress(), true);
            }
        });
        return b;
    }

    // ---- layout ------------------------------------------------------------
    private void build() {
        root = new FrameLayout(this);
        root.setBackgroundColor(Color.BLACK);
        typer = new Typer(this, link);
        root.addView(typer, new FrameLayout.LayoutParams(1, 1));
        screen = new SurfaceView(this);
        screen.getHolder().addCallback(this);
        screen.setOnTouchListener((v, e) -> touchScreen(e));
        screen.setOnHoverListener((v, e) -> {
            link.send("ptr", "x", clamp(e.getX() / v.getWidth()), "y", clamp(e.getY() / v.getHeight()));
            return true;
        });
        screen.setOnGenericMotionListener((v, e) -> {
            if (e.getActionMasked() != MotionEvent.ACTION_SCROLL) return false;
            link.send("scroll", "x", e.getAxisValue(MotionEvent.AXIS_HSCROLL) * 15,
                    "y", -e.getAxisValue(MotionEvent.AXIS_VSCROLL) * 15);
            return true;
        });
        root.addView(screen, new FrameLayout.LayoutParams(FILL, FILL, Gravity.CENTER));
        root.addView(control = buildControl(), new FrameLayout.LayoutParams(FILL, FILL));

        ImageView h = icon(R.drawable.ic_menu, "Show controls", 56, 16, 0xB01B2127, () ->
                panel.setVisibility(panel.getVisibility() == View.VISIBLE ? View.GONE : View.VISIBLE));
        handle = h;
        dragVertically(h);
        FrameLayout.LayoutParams hp = new FrameLayout.LayoutParams(dp(56), dp(56), Gravity.END | Gravity.CENTER_VERTICAL);
        hp.rightMargin = dp(6);
        root.addView(h, hp);
        FrameLayout.LayoutParams pp = new FrameLayout.LayoutParams(dp(large ? 440 : 330), WRAP, Gravity.END | Gravity.CENTER_VERTICAL);
        pp.rightMargin = dp(72);
        root.addView(panel = buildPanel(), pp);
        panel.setVisibility(View.GONE);

        root.addView(devices = buildDevices(), new FrameLayout.LayoutParams(FILL, FILL));
        root.addOnLayoutChangeListener((v, l, t, r, b, ol, ot, or, ob) -> {
            if (r - l != or - ol || b - t != ob - ot) root.post(this::fitScreen);
        });
        setContentView(root);
    }

    private View modeTabs() {
        LinearLayout l = box(false);
        l.setBackground(round(RAISED, 28));
        l.setPadding(dp(4), dp(4), dp(4), dp(4));
        TextView[] t = new TextView[MODES.length];
        for (int i = 0; i < MODES.length; i++) {
            String m = MODES[i][0];
            t[i] = text(MODES[i][1], large ? 17 : 15, TEXT);
            t[i].setGravity(Gravity.CENTER);
            t[i].setOnClickListener(v -> {
                panel.setVisibility(View.GONE);
                link.send("mode", "mode", m);
            });
            l.addView(t[i], lp(0, large ? 48 : 42, 1, 0, 0));
        }
        tabs.add(t);
        return l;
    }

    private void addPlayer(LinearLayout to, Player p, int size, int playSize) {
        p.title = text("Nothing playing", size, TEXT);
        p.artist = text("", size * 0.68f, DIM);
        to.addView(p.title, lp(FILL, WRAP, 0, 0, 0));
        to.addView(p.artist, lp(FILL, WRAP, 0, 0, 4));
        p.seek = slider("Song position", 1000, large && playSize > 70, (v, done) -> {
            p.held = !done;
            p.now.setText(time(length * v / 1000));
            if (done) {
                position = length * v / 1000;
                stamp = SystemClock.elapsedRealtime();
                link.send("media", "cmd", "seek", "value", position);
            }
        });
        to.addView(p.seek, lp(FILL, WRAP, 0, 0, large ? 6 : 2));
        LinearLayout times = box(false);
        float ts = large && playSize > 70 ? 17 : 14;
        p.now = text("0:00", ts, DIM);
        p.total = text("0:00", ts, DIM);
        times.addView(p.now, lp(0, WRAP, 1, 16, 0));
        times.addView(p.total);
        times.setPadding(0, 0, dp(16), 0);
        to.addView(times, lp(FILL, WRAP, 0, 0, 0));
        LinearLayout row = box(false);
        row.setGravity(Gravity.CENTER);
        int s = Math.round(playSize * 0.76f), pad = Math.round(s * 0.26f);
        p.back = icon(R.drawable.ic_back10, "Back 10 seconds", s, pad, CARD, () -> media("skip", -10000));
        p.prev = icon(R.drawable.ic_prev, "Previous", s, pad, RAISED, () -> media("prev", 0));
        p.play = icon(R.drawable.ic_play, "Play or pause", playSize, playSize / 4, ACCENT, () -> media("toggle", 0));
        p.play.setImageTintList(ColorStateList.valueOf(INK));
        p.next = icon(R.drawable.ic_next, "Next", s, pad, RAISED, () -> media("next", 0));
        p.fwd = icon(R.drawable.ic_fwd10, "Forward 10 seconds", s, pad, CARD, () -> media("skip", 10000));
        int gap = playSize / 4;
        for (ImageView v : new ImageView[]{p.back, p.prev, p.play, p.next, p.fwd}) {
            LinearLayout.LayoutParams q = (LinearLayout.LayoutParams) v.getLayoutParams();
            q.leftMargin = v == p.back ? 0 : dp(large ? gap : 8);
            row.addView(v);
        }
        to.addView(row, lp(FILL, WRAP, 0, 0, large ? 6 : 4));
    }

    private void media(String cmd, int value) {
        link.send("media", "cmd", cmd, "value", value);
    }

    private View buildPanel() {
        LinearLayout l = card();
        l.setElevation(dp(12));
        l.setClickable(true);
        l.addView(modeTabs(), lp(FILL, WRAP, 0, 0, 0));
        LinearLayout p = box(true);
        addPlayer(p, small, large ? 20 : 17, large ? 68 : 56);
        l.addView(p, lp(FILL, WRAP, 0, 0, large ? 24 : 12));
        LinearLayout row = box(false);
        row.addView(action("Keyboard", () -> {
            panel.setVisibility(View.GONE);
            typer.toggle();
        }), lp(0, 52, 1, 0, 0));
        row.addView(action("Vol −", () -> step(-5)), lp(0, 52, 1, 10, 0));
        row.addView(action("Vol +", () -> step(5)), lp(0, 52, 1, 10, 0));
        l.addView(row, lp(FILL, WRAP, 0, 0, 20));
        ScrollView sc = new ScrollView(this);
        sc.addView(l);
        return sc;
    }

    private void step(int d) {
        int v = Math.max(0, Math.min(100, volume.getProgress() + d));
        volume.setProgress(v);
        link.send("volume", "value", v);
    }

    private TextView action(String label, Runnable go) {
        TextView t = text(label, 16, TEXT);
        t.setGravity(Gravity.CENTER);
        t.setPadding(dp(8), 0, dp(8), 0);
        pressable(t, RAISED, 14, go);
        return t;
    }

    private View buildControl() {
        LinearLayout page = box(true);
        page.setBackgroundColor(BG);
        page.setClickable(true);
        int edge = large ? 28 : 12, gap = large ? 20 : 10;
        page.setPadding(dp(edge), dp(large ? 20 : 10), dp(edge), dp(large ? 24 : 10));

        LinearLayout top = box(false);
        int round = large ? 56 : 48;
        top.addView(modeTabs(), lp(large ? 480 : 0, WRAP, large ? 0 : 1, 0, 0));
        if (large) {
            top.addView(new View(this), lp(0, 1, 1, 0, 0));
            top.addView(action("Disconnect", this::disconnect), lp(140, 52, 0, 0, 0));
        } else {
            top.addView(icon(R.drawable.ic_close, "Disconnect", round, 14, RAISED, this::disconnect), lp(round, round, 0, 8, 0));
        }
        top.addView(icon(R.drawable.ic_lock, "Lock laptop", round, large ? 16 : 14, RAISED, () -> act("lock")),
                lp(round, round, 0, large ? 16 : 8, 0));
        page.addView(top, lp(FILL, WRAP, 0, 0, 0));

        View pad = buildPad(), keys = buildKeys(), blue = buildBluetooth(), gemini = buildGemini();
        FrameLayout area = new FrameLayout(this);
        if (large) {
            LinearLayout body = box(false), left = buildMusic(true), right = box(true);
            page.addView(body, lp(FILL, 0, 1, 0, gap));
            body.addView(left, lp(0, FILL, 1.5f, 0, 0));
            body.addView(right, lp(0, FILL, 1, gap, 0));
            right.addView(buildSound(), lp(FILL, WRAP, 0, 0, 0));
            pages = new View[]{pad, keys, blue, gemini};
            right.addView(pageBar("Touchpad", "Shortcuts", "Bluetooth", "Gemini"), lp(FILL, WRAP, 0, 0, 16));
            right.addView(area, lp(FILL, 0, 1, 0, 16));
        } else {
            LinearLayout music = buildMusic(portrait);
            View sound = buildSound();
            page.addView(area, lp(FILL, 0, 1, 0, gap));
            if (portrait) {
                music.addView(sound, lp(FILL, WRAP, 0, 0, gap));
                pages = new View[]{music, pad, keys, blue, gemini};
                page.addView(pageBar("Music", "Touch", "Keys", "Bluetooth", "Gemini"), lp(FILL, WRAP, 0, 0, gap));
            } else {
                ScrollView sc = new ScrollView(this);
                sc.addView(sound);
                pages = new View[]{music, sc, pad, keys, blue, gemini};
                page.addView(pageBar("Music", "Sound", "Touchpad", "Shortcuts", "Bluetooth", "Gemini"), lp(FILL, WRAP, 0, 0, gap));
            }
        }
        for (View x : pages) area.addView(x, new FrameLayout.LayoutParams(FILL, FILL));
        openPage(Math.min(this.page, pages.length - 1));
        return page;
    }

    private void disconnect() {
        link.send("mode", "mode", "off");
    }

    private View pageBar(String... titles) {
        LinearLayout bar = box(false);
        bar.setBackground(round(RAISED, 28));
        bar.setPadding(dp(4), dp(4), dp(4), dp(4));
        pageTabs = new TextView[titles.length];
        for (int i = 0; i < titles.length; i++) {
            int n = i;
            pageTabs[i] = text(titles[i], large ? 16 : 14, TEXT);
            pageTabs[i].setGravity(Gravity.CENTER);
            pageTabs[i].setOnClickListener(x -> openPage(n));
            bar.addView(pageTabs[i], lp(0, 46, large ? 1 : titles[i].length() + 3, 0, 0));
        }
        return bar;
    }

    /** Video or cover, title, seek bar and buttons; the open tabs sit underneath. */
    private LinearLayout buildMusic(boolean vertical) {
        LinearLayout col = box(true), music = card();
        music.setOrientation(vertical ? LinearLayout.VERTICAL : LinearLayout.HORIZONTAL);
        music.setGravity(Gravity.CENTER_VERTICAL);
        stage = new FrameLayout(this);
        stage.setBackground(round(0xFF0A0D10, 18));
        stage.setClipToOutline(true);
        art = new ImageView(this);
        art.setScaleType(ImageView.ScaleType.CENTER_CROP);
        stage.addView(art, new FrameLayout.LayoutParams(FILL, FILL));
        tabVideo = new TextureView(this);
        tabVideo.setSurfaceTextureListener(new TextureView.SurfaceTextureListener() {
            @Override
            public void onSurfaceTextureAvailable(SurfaceTexture t, int w, int h) {
                tabSurface = new Surface(t);
                syncVideo();
            }

            @Override
            public void onSurfaceTextureSizeChanged(SurfaceTexture t, int w, int h) {
            }

            @Override
            public boolean onSurfaceTextureDestroyed(SurfaceTexture t) {
                tabSurface = null;
                stopVideo();
                return true;
            }

            @Override
            public void onSurfaceTextureUpdated(SurfaceTexture t) {
            }
        });
        stage.addView(tabVideo, new FrameLayout.LayoutParams(FILL, FILL, Gravity.CENTER));
        lyricsBox = box(true);
        lyricsBox.setGravity(Gravity.CENTER);
        lyricsBox.setBackgroundColor(0xB80A0D10);
        int side = large ? 48 : 20;
        lyricsBox.setPadding(dp(side), dp(12), dp(side), dp(large ? 56 : 48));
        lineBefore = text("", large ? 22 : 15, 0xFFB4BEC8);
        lineNow = text("", large ? 36 : 21, TEXT);
        for (TextView t : new TextView[]{lineBefore, lineNow}) {
            t.setSingleLine(false);
            t.setMaxLines(t == lineNow ? 4 : 2);
            t.setGravity(Gravity.CENTER);
            lyricsBox.addView(t, lp(FILL, WRAP, 0, 0, t == lineNow ? 14 : 0));
        }
        lineNow.setTypeface(android.graphics.Typeface.DEFAULT_BOLD);
        stage.addView(lyricsBox, new FrameLayout.LayoutParams(FILL, FILL));

        viewPick = box(false);
        viewPick.setBackground(round(0xD0101418, 24));
        viewPick.setPadding(dp(4), dp(4), dp(4), dp(4));
        int[] icons = {R.drawable.ic_video, R.drawable.ic_image, R.drawable.ic_lyrics};
        String[] labels = {"Show video", "Show thumbnail", "Show lyrics"};
        viewButtons = new ImageView[3];
        int d = large ? 42 : 38;
        for (int i = 0; i < 3; i++) {
            String v = VIEWS[i];
            viewButtons[i] = icon(icons[i], labels[i], d, large ? 10 : 9, Color.TRANSPARENT, () -> pickView(v));
            viewPick.addView(viewButtons[i]);
        }
        FrameLayout.LayoutParams vp = new FrameLayout.LayoutParams(WRAP, WRAP, Gravity.END | Gravity.BOTTOM);
        vp.setMargins(0, 0, dp(10), dp(10));
        stage.addView(viewPick, vp);
        // Keep the stage at 16:9, as large as the free space allows.
        FrameLayout space = new FrameLayout(this);
        space.addView(stage, new FrameLayout.LayoutParams(FILL, FILL, Gravity.CENTER));
        space.addOnLayoutChangeListener((x, l, t, rr, bb, ol, ot, or, ob) -> {
            int w = Math.min(rr - l, (bb - t) * 16 / 9), h = w * 9 / 16;
            ViewGroup.LayoutParams q = stage.getLayoutParams();
            if (q.width != w || q.height != h) {
                q.width = w;
                q.height = h;
                stage.post(() -> stage.setLayoutParams(q));
            }
        });
        LinearLayout inner = box(true);
        addPlayer(inner, big, large ? 26 : 19, large ? 80 : 60);
        if (vertical) {
            music.addView(space, lp(FILL, 0, 1, 0, 0));
            music.addView(inner, lp(FILL, WRAP, 0, 0, large ? 18 : 12));
        } else {
            music.addView(space, lp(0, FILL, 1, 0, 0));
            music.addView(inner, lp(0, WRAP, 1, 16, 0));
        }
        col.addView(music, lp(FILL, 0, 1, 0, 0));
        sources = box(false);
        strip = new android.widget.HorizontalScrollView(this);
        strip.setHorizontalScrollBarEnabled(false);
        strip.addView(sources);
        strip.setVisibility(View.GONE);
        col.addView(strip, lp(FILL, WRAP, 0, 0, large ? 16 : 8));
        return col;
    }

    /** Volume and brightness of the laptop and of this device. */
    private View buildSound() {
        LinearLayout sound = card();
        sound.setPadding(dp(large ? 20 : 10), dp(large ? 12 : 4), dp(large ? 20 : 10), dp(large ? 12 : 4));
        muteIcon = icon(R.drawable.ic_vol, "Mute", 56, 15, RAISED, () -> act("mute"));
        micIcon = icon(R.drawable.ic_mic, "Choose or mute the microphone", 46, 12, RAISED, this::chooseMic);
        volume = slider("Laptop volume", 100, large, (x, done) -> {
            volumeHeld = !done;
            slide("volume", x, done);
        });
        bright = slider("Laptop brightness", 100, large, (x, done) -> {
            brightHeld = !done;
            slide("brightness", x, done);
        });
        myBright = slider(device.name + " brightness", 100, large, (x, done) -> {
            myBrightHeld = !done;
            device.setBrightness(x);
        });
        myVolume = slider(device.name + " volume", 100, large, (x, done) -> {
            myVolumeHeld = !done;
            device.setVolume(x);
        });
        LinearLayout play = box(false);
        outs = box(false);
        outs.setBackground(round(RAISED, 28));
        outs.setPadding(dp(4), dp(4), dp(4), dp(4));
        play.addView(text("Sound on", large ? 15 : 13, DIM), lp(large ? 84 : 66, WRAP, 0, 6, 0));
        play.addView(outs, lp(0, WRAP, 1, 0, 0));
        play.addView(micIcon, lp(46, 46, 0, 10, 0));
        sound.addView(play, lp(FILL, WRAP, 0, 0, large ? 4 : 6));

        // Left: this device. Right: the laptop. The same two sliders for whichever is chosen.
        LinearLayout adjust = box(false), which = box(false);
        which.setBackground(round(RAISED, 28));
        which.setPadding(dp(4), dp(4), dp(4), dp(4));
        whichTabs = new TextView[]{segment(device.name), segment("Laptop")};
        for (int i = 0; i < 2; i++) {
            int n = i;
            whichTabs[i].setOnClickListener(x -> chooseSide(n));
            which.addView(whichTabs[i], lp(0, large ? 40 : 36, 1, 0, 0));
        }
        adjust.addView(text("Adjust", large ? 15 : 13, DIM), lp(large ? 84 : 66, WRAP, 0, 6, 0));
        adjust.addView(which, lp(0, WRAP, 1, 0, 0));
        sound.addView(adjust, lp(FILL, WRAP, 0, 0, large ? 12 : 8));
        LinearLayout mine = box(true), theirs = box(true);
        ImageView v = sun();
        v.setImageResource(R.drawable.ic_vol);
        mine.addView(level(v, device.fyde ? "Volume of sound played here" : "Volume", myVolume, null), lp(FILL, WRAP, 0, 0, 0));
        mine.addView(level(sun(), "Brightness", myBright, null), lp(FILL, WRAP, 0, 0, 0));
        theirs.addView(level(muteIcon, "Volume", volume, null), lp(FILL, WRAP, 0, 0, 0));
        theirs.addView(level(sun(), "Brightness", bright, null), lp(FILL, WRAP, 0, 0, 0));
        sides = new View[]{mine, theirs};
        sound.addView(mine, lp(FILL, WRAP, 0, 0, 4));
        sound.addView(theirs, lp(FILL, WRAP, 0, 0, 4));
        chooseSide(side);

        return sound;
    }

    private void chooseSide(int n) {
        side = n;
        for (int i = 0; i < 2; i++) {
            sides[i].setVisibility(i == n ? View.VISIBLE : View.GONE);
            whichTabs[i].setBackground(i == n ? round(ACCENT, 24) : null);
            whichTabs[i].setTextColor(i == n ? INK : TEXT);
        }
    }

    private TextView segment(String label) {
        TextView t = text(label, large ? 15 : 13, TEXT);
        t.setGravity(Gravity.CENTER);
        t.setPadding(dp(6), 0, dp(6), 0);
        return t;
    }

    private void chooseMic() {
        JSONObject a = lastState == null ? null : lastState.optJSONObject("audio");
        JSONArray items = a == null ? null : a.optJSONArray("mics");
        if (items == null) return;
        android.widget.PopupMenu m = new android.widget.PopupMenu(this, micIcon);
        boolean muted = lastState.optJSONObject("system").optBoolean("micMuted");
        m.getMenu().add(1, 999, 0, muted ? "Unmute microphone" : "Mute microphone");
        for (int i = 0; i < items.length(); i++)
            m.getMenu().add(0, i, i + 1, items.optJSONObject(i).optString("name")).setChecked(items.optJSONObject(i).optBoolean("on"));
        m.getMenu().setGroupCheckable(0, true, true);
        m.setOnMenuItemClickListener(x -> {
            if (x.getItemId() == 999) act("mic");
            else link.send("mic", "id", items.optJSONObject(x.getItemId()).optString("id"));
            return true;
        });
        m.show();
    }

    /** One tap per place the sound can play: the laptop, each connected device, headphones, or all. */
    private void showAudio(JSONObject a) {
        JSONArray items = a == null ? null : a.optJSONArray("outs");
        if (items == null || items.toString().equals(shownOuts)) return;
        boolean first = shownOuts.isEmpty();
        shownOuts = items.toString();
        outs.removeAllViews();
        for (int i = 0; i < items.length(); i++) {
            JSONObject x = items.optJSONObject(i);
            String id = x.optString("id"), name = x.optString("name");
            boolean on = x.optBoolean("on");
            TextView t = segment(name);
            t.setBackground(on ? round(ACCENT, 24) : null);
            t.setTextColor(on ? INK : TEXT);
            t.setOnClickListener(v -> link.send("out", "id", id));
            outs.addView(t, lp(0, large ? 40 : 36, 1, 0, 0));
            if (on && !first) chooseSide(name.equals(device.name) ? 0 : 1);   // sliders follow the sound
        }
    }

    private Sound speaker, microphone;

    private void setSpeaker(boolean on) {
        if (speaker != null) speaker.stop();
        speaker = on ? new Sound(token, true) : null;
    }

    private void setMicrophone(boolean on) {
        if (microphone != null) microphone.stop();
        microphone = null;
        if (!on) return;
        if (checkSelfPermission(android.Manifest.permission.RECORD_AUDIO) == android.content.pm.PackageManager.PERMISSION_GRANTED)
            microphone = new Sound(token, false);
        else requestPermissions(new String[]{android.Manifest.permission.RECORD_AUDIO}, 2);
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] p, int[] r) {
        if (r.length > 0 && r[0] == android.content.pm.PackageManager.PERMISSION_GRANTED) setMicrophone(true);
        else toast("Microphone access is off for SideDeck on this device");
    }

    private View buildPad() {
        FrameLayout padBox = new FrameLayout(this);
        padBox.setBackground(round(CARD, 24));
        TextView hint = text("Slide to move, tap to click, two fingers to scroll", large ? 16 : 14, 0xFF7D8994);
        padBox.addView(hint, new FrameLayout.LayoutParams(WRAP, WRAP, Gravity.CENTER));
        padBox.addView(new Pad(this, link), new FrameLayout.LayoutParams(FILL, FILL));
        ImageView kb = icon(R.drawable.ic_keyboard, "Keyboard", 60, 16, RAISED, () -> typer.toggle());
        FrameLayout.LayoutParams kp = new FrameLayout.LayoutParams(dp(60), dp(60), Gravity.END | Gravity.BOTTOM);
        kp.setMargins(0, 0, dp(16), dp(16));
        padBox.addView(kb, kp);
        return padBox;
    }

    private View buildKeys() {
        LinearLayout keys = box(true);
        String[][] acts = {{"All windows", "overview"}, {"Switch window", "switch"}, {"Workspace ←", "ws_prev"},
                {"Workspace →", "ws_next"}, {"Copy", "copy"}, {"Paste", "paste"}, {"Undo", "undo"},
                {"Screenshot", "screenshot"}, {"Full screen", "full"}};
        for (int r = 0; r < 3; r++) {
            LinearLayout row = box(false);
            for (int i = 0; i < 3; i++) {
                String[] a = acts[r * 3 + i];
                row.addView(action(a[0], () -> act(a[1])), lp(0, FILL, 1, i == 0 ? 0 : 8, 0));
            }
            keys.addView(row, lp(FILL, 0, 1, 0, r == 0 ? 0 : 8));
        }
        apps = box(false);
        keys.addView(apps, lp(FILL, WRAP, 0, 0, 12));
        return keys;
    }

    private View buildBluetooth() {
        LinearLayout blue = box(false);
        btLaptop = box(true);
        btTablet = box(true);
        for (LinearLayout x : new LinearLayout[]{btLaptop, btTablet}) {
            ScrollView sc = new ScrollView(this);
            sc.addView(x);
            blue.addView(sc, lp(0, FILL, 1, x == btLaptop ? 0 : 20, 0));
        }
        fillBluetooth(btLaptop, null, true);
        fillBluetooth(btTablet, device.bluetooth(), false);
        return blue;
    }

    private ImageView sun() {
        ImageView v = new ImageView(this);
        v.setImageResource(R.drawable.ic_bright);
        v.setPadding(dp(16), dp(16), dp(16), dp(16));
        v.setLayoutParams(new LinearLayout.LayoutParams(dp(56), dp(56)));
        return v;
    }

    private View level(ImageView icon, String label, SeekBar bar, ImageView end) {
        LinearLayout row = box(false), mid = box(true);
        mid.setGravity(Gravity.CENTER_VERTICAL);
        TextView t = text(label, 14, DIM);
        t.setPadding(dp(16), dp(6), 0, 0);
        mid.addView(t);
        mid.addView(bar, lp(FILL, large ? 48 : 40, 0, 0, 0));
        row.addView(icon);
        row.addView(mid, lp(0, WRAP, 1, 6, 0));
        if (end != null) row.addView(end, lp(56, 56, 0, 6, 0));
        return row;
    }

    private void openPage(int n) {
        page = n;
        for (int i = 0; i < pages.length; i++) {
            pages[i].setVisibility(i == n ? View.VISIBLE : View.GONE);
            pageTabs[i].setBackground(i == n ? round(0xFF46525E, 24) : null);
        }
    }

    private void act(String name) {
        link.send("action", "name", name);
    }

    private long lastSlide;

    private void slide(String type, int v, boolean done) {
        long t = SystemClock.elapsedRealtime();
        if (done || t - lastSlide > 60) {
            lastSlide = t;
            link.send(type, "value", v);
        }
    }

    /** Lets the floating button be moved out of the way. */
    private void dragVertically(View v) {
        final float[] s = new float[3];
        v.setOnTouchListener((x, e) -> {
            if (e.getActionMasked() == MotionEvent.ACTION_DOWN) {
                s[0] = e.getRawY();
                s[1] = v.getTranslationY();
                s[2] = 0;
            } else if (e.getActionMasked() == MotionEvent.ACTION_MOVE) {
                float d = e.getRawY() - s[0], lim = root.getHeight() / 2f - v.getHeight() / 2f;
                if (Math.abs(d) > dp(10)) s[2] = 1;
                if (s[2] == 1) v.setTranslationY(Math.max(-lim, Math.min(lim, s[1] + d)));
            } else if (e.getActionMasked() == MotionEvent.ACTION_UP && s[2] == 1) {
                v.setPressed(false);
                return true;
            }
            return false;
        });
    }

    // ---- touching the picture ----------------------------------------------
    private static double clamp(float v) {
        return Math.max(0, Math.min(0.9999, v));
    }

    private int mouse;

    private boolean touchScreen(MotionEvent e) {
        if (panel.getVisibility() == View.VISIBLE) {
            panel.setVisibility(View.GONE);
            return false;
        }
        float w = screen.getWidth(), h = screen.getHeight();
        if (e.isFromSource(InputDevice.SOURCE_MOUSE) && e.getToolType(0) == MotionEvent.TOOL_TYPE_MOUSE) {
            link.send("ptr", "x", clamp(e.getX() / w), "y", clamp(e.getY() / h));
            int s = e.getButtonState(), a = e.getActionMasked();
            if (a == MotionEvent.ACTION_UP || a == MotionEvent.ACTION_CANCEL) s = 0;
            int[][] map = {{MotionEvent.BUTTON_PRIMARY, 0x110}, {MotionEvent.BUTTON_SECONDARY, 0x111}, {MotionEvent.BUTTON_TERTIARY, 0x112}};
            for (int[] m : map) if (((s ^ mouse) & m[0]) != 0) link.send("btn", "b", m[1], "d", (s & m[0]) != 0);
            mouse = s;
            return true;
        }
        int i = e.getActionIndex();
        switch (e.getActionMasked()) {
            case MotionEvent.ACTION_DOWN:
            case MotionEvent.ACTION_POINTER_DOWN: finger("down", e, i, w, h); break;
            case MotionEvent.ACTION_MOVE:
                for (int k = 0; k < e.getPointerCount(); k++) finger("move", e, k, w, h);
                break;
            case MotionEvent.ACTION_UP:
            case MotionEvent.ACTION_POINTER_UP: finger("up", e, i, w, h); break;
            case MotionEvent.ACTION_CANCEL:
                for (int k = 0; k < e.getPointerCount(); k++) finger("up", e, k, w, h);
                break;
        }
        return true;
    }

    private void finger(String a, MotionEvent e, int i, float w, float h) {
        link.send("touch", "a", a, "s", e.getPointerId(i), "x", clamp(e.getX(i) / w), "y", clamp(e.getY(i) / h));
    }

    // ---- video -------------------------------------------------------------
    private void fitScreen() {
        float w = root.getWidth(), h = root.getHeight();
        if (w == 0 || h == 0) return;
        float s = Math.min(w / vw, h / vh);
        FrameLayout.LayoutParams p = (FrameLayout.LayoutParams) screen.getLayoutParams();
        int nw = Math.round(vw * s), nh = Math.round(vh * s);
        if (p.width != nw || p.height != nh) {
            p.width = nw;
            p.height = nh;
            screen.setLayoutParams(p);
        }
    }

    private void stopVideo() {
        if (video != null) video.stop();
        video = null;
    }

    private void syncVideo() {
        boolean pic = mode.equals("extend") || mode.equals("duplicate");
        boolean tab = mode.equals("control") && tvw > 0, showTabVideo = view.equals("video");
        tabVideo.setAlpha(tab && showTabVideo ? 1 : 0);
        boolean plain = !tabId.isEmpty() && !tabId.startsWith("tab:") && lastArt == null;
        if (plain) {
            lineBefore.setText("");
            lineNow.setText("For video, cover and lyrics: in SideDeck on the laptop, press Add next to your browser");
        }
        lyricsBox.setVisibility(plain || view.equals("lyrics") ? View.VISIBLE : View.GONE);
        for (int i = 0; i < 3; i++) {
            boolean on = VIEWS[i].equals(view);
            viewButtons[i].setBackground(on ? round(ACCENT, 24) : null);
            viewButtons[i].setImageTintList(ColorStateList.valueOf(on ? INK : TEXT));
        }
        Surface to = pic && surfaceReady ? screen.getHolder().getSurface() : tab && showTabVideo ? tabSurface : null;
        if (!linked || to == null) stopVideo();
        else if (video == null) video = new Video(to, token, pic ? vw : tvw, pic ? vh : tvh);
        art.setAlpha(tab && showTabVideo && video != null ? 0f : 1f);
    }

    private void pickView(String v) {
        view = v;
        getPreferences(0).edit().putString("view", v).apply();
        lineBefore.setText("");
        lineNow.setText(tabId.startsWith("tab:") ? "Waiting for the next line…" : "In SideDeck on the laptop, press Add next to your browser");
        link.send("view", "view", v);
        stopVideo();
        syncVideo();
    }

    private void showLine(String t, boolean ok) {
        if (!ok) {
            lineBefore.setText("");
            lineNow.setText("This one has no subtitles");
        } else if (!t.isEmpty() && !t.contentEquals(lineNow.getText())) {
            String old = lineNow.getText().toString();
            // Automatic captions grow word by word: only a new line moves the old one up.
            if (!t.startsWith(old) && !old.endsWith("…")) lineBefore.setText(t.startsWith(lastLine(old)) ? lineBefore.getText() : old);
            lineNow.setText(t);
        }
    }

    private static String lastLine(String s) {
        return s.substring(s.lastIndexOf('\n') + 1);
    }

    private void fitTab() {
        float w = stage.getLayoutParams().width, h = stage.getLayoutParams().height;
        if (tvw == 0 || w <= 0 || h <= 0) return;
        float k = Math.min(w / tvw, h / tvh);
        FrameLayout.LayoutParams p = (FrameLayout.LayoutParams) tabVideo.getLayoutParams();
        int nw = Math.round(tvw * k), nh = Math.round(tvh * k);
        if (p.width != nw || p.height != nh) {
            p.width = nw;
            p.height = nh;
            tabVideo.setLayoutParams(p);
        }
    }

    @Override
    public void surfaceCreated(SurfaceHolder h) {
        surfaceReady = true;
        syncVideo();
    }

    @Override
    public void surfaceChanged(SurfaceHolder h, int f, int w, int hh) {
    }

    @Override
    public void surfaceDestroyed(SurfaceHolder h) {
        surfaceReady = false;
        stopVideo();
    }

    // ---- laptop messages ---------------------------------------------------
    @Override
    public void onLink(boolean up) {
        linked = up;
        sentTablet = "";
        if (up) {
            link.send("view", "view", view);
            if (Link.direct) askToRunFreely();
        }
        else {
            stopVideo();
            setSpeaker(false);
            setMicrophone(false);
            answerDone = true;
        }
        showDevices();
    }

    /** The list of laptops running SideDeck; shown whenever nothing is connected. */
    private void showDevices() {
        boolean active = linked && !mode.equals("off");
        devices.setVisibility(active ? View.GONE : View.VISIBLE);
        keepAlive(linked);                 // also on this first screen: still connected, so stay awake
        Direct.canPair = !active && hasWindowFocus();
        Direct d = Direct.get();
        boolean known = !host.isEmpty() || (d != null && d.paired());
        hostName.setText(!host.isEmpty() ? host : known ? "Your laptop" : "No laptop yet");
        hostStatus.setText(linked ? "Available" : !known
                ? "Open SideDeck on your laptop, on the same Wi-Fi. This " + (device.fyde ? "device" : "phone")
                  + " appears there as \u201c" + device.name + "\u201d: press Connect next to it"
                : "Waiting for your laptop. Is SideDeck open there, on the same Wi-Fi?");
        if (!linked && !Direct.problem.isEmpty()) hostStatus.setText(Direct.problem);
        hostStatus.setTextColor(linked ? ACCENT : DIM);
        hostButton.setVisibility(host.isEmpty() ? View.GONE : View.VISIBLE);
        enable(hostButton, linked);
    }

    private View buildDevices() {
        LinearLayout page = box(true);
        page.setBackgroundColor(BG);
        page.setClickable(true);
        page.setGravity(Gravity.CENTER);
        LinearLayout col = box(true);
        col.addView(text("SideDeck", large ? 36 : 28, TEXT));
        col.addView(text("Choose a device to connect to", large ? 20 : 16, DIM), lp(WRAP, WRAP, 0, 0, 8));
        LinearLayout row = box(false);
        row.setBackground(round(CARD, 24));
        int pad = large ? 28 : 16;
        row.setPadding(dp(pad), dp(pad), dp(pad), dp(pad));
        ImageView i = new ImageView(this);
        i.setImageResource(R.drawable.ic_laptop);
        row.addView(i, lp(large ? 56 : 36, 56, 0, 0, 0));
        LinearLayout names = box(true);
        names.addView(hostName = text("", large ? 24 : 18, TEXT));
        names.addView(hostStatus = text("", large ? 17 : 14, DIM), lp(WRAP, WRAP, 0, 0, 4));
        hostStatus.setSingleLine(false);
        row.addView(names, lp(0, WRAP, 1, large ? 24 : 14, 0));
        hostButton = text("Connect", large ? 19 : 16, INK);
        hostButton.setGravity(Gravity.CENTER);
        pressable(hostButton, ACCENT, 28, () -> link.send("mode", "mode", "control"));
        row.addView(hostButton, lp(large ? 150 : 104, 52, 0, 14, 0));
        col.addView(row, lp(FILL, WRAP, 0, 0, 32));
        if (!large) page.setPadding(dp(16), 0, dp(16), 0);
        page.addView(col, lp(large ? 820 : FILL, WRAP, 0, 0, 0));
        return page;
    }

    // ---- pairing over Wi-Fi ---------------------------------------------------------
    private android.app.AlertDialog asking;

    @Override
    public void onPairing(String laptop, String code, Direct.Ask p) {
        if (asking != null) asking.dismiss();
        TextView number = text(code, 44, TEXT);
        number.setGravity(Gravity.CENTER);
        number.setPadding(0, dp(24), 0, dp(8));
        number.setTypeface(android.graphics.Typeface.MONOSPACE, android.graphics.Typeface.BOLD);
        asking = new android.app.AlertDialog.Builder(this, android.R.style.Theme_DeviceDefault_Dialog_Alert)
                .setTitle("Pair with " + laptop + "?")
                .setMessage("Does your laptop show the same number? Confirm on both screens.")
                .setView(number)
                .setPositiveButton("Same number", (x, w) -> p.answer(true))
                .setNegativeButton("Different", (x, w) -> p.answer(false))
                .setOnCancelListener(x -> p.answer(false))
                .create();
        asking.show();
    }

    @Override
    public void onPaired(String laptop) {
        if (asking != null) asking.dismiss();
        asking = null;
        toast(laptop == null ? "Not paired" : "Paired with " + laptop + ". Connecting\u2026");
        showDevices();
    }

    // ---- this tablet's own state, shared with the laptop -----------------------
    private void shareTablet() {
        if (!linked) return;
        if (!myBrightHeld) myBright.setProgress(device.brightness());
        if (!myVolumeHeld) myVolume.setProgress(device.volume());
        try {
            JSONObject b = device.bluetooth();
            String now = device.brightness() + "/" + device.volume() + b;
            if (now.equals(sentTablet)) return;
            sentTablet = now;
            link.send("tablet", "brightness", device.brightness(), "bt", b == null ? JSONObject.NULL : b, "volume", device.volume());
            fillBluetooth(btTablet, b, false);
        } catch (Exception ignored) {
        }
    }

    private void fillBluetooth(LinearLayout to, JSONObject b, boolean laptop) {
        to.removeAllViews();
        LinearLayout head = box(false);
        head.addView(text(laptop ? "Laptop" : device.name, large ? 18 : 16, TEXT), lp(0, WRAP, 1, 4, 0));
        to.addView(head, lp(FILL, 48, 0, 0, 0));
        if (b == null) {
            to.addView(text("No Bluetooth", 16, DIM), lp(WRAP, WRAP, 0, 4, 8));
            return;
        }
        boolean on = b.optBoolean("on");
        head.addView(action(on ? "Turn off" : "Turn on", () -> {
            if (laptop) link.send("bt_power", "on", !on);
            else if (!device.power(!on)) device.openBluetoothSettings();
        }), lp(large ? 110 : 84, 44, 0, 0, 0));
        JSONArray a = b.optJSONArray("devices");
        for (int i = 0; on && a != null && i < a.length(); i++) {
            JSONObject d = a.optJSONObject(i);
            boolean c = d.optBoolean("connected");
            String id = d.optString("id"), name = d.optString("name");
            TextView t = action(name + (c ? "\nConnected" : "\nTap to connect"), () -> {
                if (laptop) {
                    toast((c ? "Disconnecting " : "Connecting ") + name);
                    link.send("bt", "id", id, "on", !c);
                } else tabletBluetooth(id, !c);
            });
            t.setSingleLine(false);
            t.setMaxLines(2);
            t.setGravity(Gravity.CENTER_VERTICAL);
            t.setPadding(dp(18), 0, dp(18), 0);
            if (c) t.setTextColor(ACCENT);
            to.addView(t, lp(FILL, 64, 0, 0, 10));
        }
        if (!laptop) to.addView(action("Bluetooth settings", device::openBluetoothSettings), lp(FILL, 52, 0, 0, 10));
    }

    private void tabletBluetooth(String id, boolean on) {
        if (!device.connect(id, on)) {
            toast("This device only allows that in its Bluetooth settings");
            if (on) device.openBluetoothSettings();
        }
    }

    private void toast(String s) {
        Toast.makeText(this, s, Toast.LENGTH_LONG).show();
    }

    // ---- Gemini ------------------------------------------------------------
    private boolean answerDone = true;

    private void askGemini() {
        String q = question.getText().toString().trim();
        if (q.isEmpty() || !answerDone) return;
        answerDone = false;
        answer.setText("Asking Gemini…");
        answer.setTextColor(DIM);
        question.setText("");
        getSystemService(android.view.inputmethod.InputMethodManager.class).hideSoftInputFromWindow(question.getWindowToken(), 0);
        link.send("ask", "text", q);
    }

    private Intent speech() {
        return new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
                .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM);
    }

    @Override
    protected void onActivityResult(int code, int result, Intent data) {
        java.util.ArrayList<String> r = data == null ? null : data.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS);
        if (r != null && !r.isEmpty()) {
            question.setText(r.get(0));
            askGemini();
        }
    }

    private View buildGemini() {
        LinearLayout l = box(true);
        LinearLayout row = box(false);
        question = new EditText(this);
        question.setHint("Ask Gemini");
        question.setTextSize(18);
        question.setTextColor(TEXT);
        question.setHintTextColor(DIM);
        question.setBackground(round(RAISED, 18));
        question.setPadding(dp(20), 0, dp(20), 0);
        question.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
        question.setImeOptions(EditorInfo.IME_ACTION_SEND | EditorInfo.IME_FLAG_NO_EXTRACT_UI | EditorInfo.IME_FLAG_NO_FULLSCREEN);
        question.setOnEditorActionListener((v, a, e) -> {
            if (e == null || e.getAction() == KeyEvent.ACTION_DOWN) askGemini();
            return true;
        });
        row.addView(question, lp(0, 60, 1, 0, 0));
        if (speech().resolveActivity(getPackageManager()) != null)
            row.addView(icon(R.drawable.ic_mic, "Speak a question", 60, 16, RAISED, () -> {
                try { startActivityForResult(speech(), 1); } catch (Exception e) { toast("Speech input is not available"); }
            }), lp(60, 60, 0, 10, 0));
        TextView go = text("Ask", 18, INK);
        go.setGravity(Gravity.CENTER);
        pressable(go, ACCENT, 18, this::askGemini);
        row.addView(go, lp(84, 60, 0, 10, 0));
        l.addView(row, lp(FILL, WRAP, 0, 0, 0));
        answer = text("Answers come from Gemini in Chrome on your laptop.", 18, DIM);
        answer.setSingleLine(false);
        answer.setEllipsize(null);
        answer.setLineSpacing(dp(4), 1);
        answer.setTextIsSelectable(true);
        ScrollView sc = new ScrollView(this);
        sc.addView(answer);
        l.addView(sc, lp(FILL, 0, 1, 0, 18));
        return l;
    }

    private void setTablet(JSONObject m) {
        String w = m.optString("what");
        if (w.equals("volume")) device.setVolume(m.optInt("value"));
        else if (w.equals("brightness")) device.setBrightness(m.optInt("value", 100));
        else if (w.equals("bt_disconnect")) device.connect(m.optString("value"), false);
    }

    @Override
    public void onMessage(JSONObject m) {
        switch (m.optString("t")) {
            case "state":
                lastState = m;
                state(m);
                break;
            case "apps":
                lastApps = m;
                showApps(m.optJSONArray("apps"));
                break;
            case "art":
                Bitmap b = bitmap(m.optString("data"));
                lastArt = b;
                art.setImageBitmap(b);
                syncVideo();
                break;
            case "set": setTablet(m); break;
            case "caption": showLine(m.optString("text"), m.optBoolean("ok")); break;
            case "speaker": setSpeaker(m.optBoolean("on")); break;
            case "mic": setMicrophone(m.optBoolean("on")); break;
            case "notice": toast(m.optString("text")); break;
            case "answer":
                String t = m.optString("text");
                answerDone = m.optBoolean("done");
                answer.setTextColor(m.optBoolean("error") ? 0xFFFF9A8F : TEXT);
                answer.setText(t.isEmpty() && !answerDone ? "Gemini is thinking…" : t);
                break;
        }
    }

    private static Bitmap bitmap(String b64) {
        if (b64.isEmpty()) return null;
        byte[] d = Base64.decode(b64, Base64.DEFAULT);
        return BitmapFactory.decodeByteArray(d, 0, d.length);
    }

    private void state(JSONObject m) {
        String was = mode;
        mode = m.optString("mode", "off");
        int w = m.optInt("w", 1920), h = m.optInt("h", 1080);
        if (!was.equals(mode) || w != vw || h != vh) {
            stopVideo();
            vw = w;
            vh = h;
            fitScreen();
        }
        boolean pic = mode.equals("extend") || mode.equals("duplicate");
        host = m.optString("host");
        if (!host.equals(getPreferences(0).getString("host", ""))) getPreferences(0).edit().putString("host", host).apply();
        showDevices();
        JSONObject p = m.optJSONObject("media");
        String id = p == null ? "" : p.optString("id");
        int nw = p == null ? 0 : p.optInt("vw"), nh = p == null ? 0 : p.optInt("vh");
        if (!id.equals(tabId) || nw != tvw || nh != tvh) {
            if (mode.equals("control")) stopVideo();
            if (!id.startsWith("tab:")) lastArt = null;
            else if (!tabId.startsWith("tab:")) lineNow.setText("Waiting for the next line…");
            tabId = id;
            tvw = nw;
            tvh = nh;
        }
        fitTab();
        String bts = String.valueOf(m.optJSONObject("bt"));
        if (!bts.equals(shownBt)) {
            shownBt = bts;
            fillBluetooth(btLaptop, m.optJSONObject("bt"), true);
        }
        control.setVisibility(pic ? View.GONE : View.VISIBLE);
        if (!device.fyde) setRequestedOrientation(pic ? ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
                : ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED);
        handle.setVisibility(pic ? View.VISIBLE : View.GONE);
        if (!pic) panel.setVisibility(View.GONE);
        for (TextView[] t : tabs)
            for (int i = 0; i < t.length; i++) {
                boolean on = MODES[i][0].equals(mode);
                t[i].setBackground(on ? round(ACCENT, 24) : null);
                t[i].setTextColor(on ? INK : TEXT);
            }
        syncVideo();

        JSONObject s = m.optJSONObject("system");
        if (s != null) {
            if (!volumeHeld) volume.setProgress(s.optInt("volume"));
            muteIcon.setImageResource(s.optBoolean("muted") ? R.drawable.ic_mute : R.drawable.ic_vol);
            muteIcon.setImageTintList(ColorStateList.valueOf(s.optBoolean("muted") ? 0xFFFF9A8F : TEXT));
            micIcon.setImageTintList(ColorStateList.valueOf(s.optBoolean("micMuted") ? 0xFFFF9A8F : TEXT));
            micIcon.setVisibility(s.optBoolean("mic") ? View.VISIBLE : View.GONE);
            int br = s.optInt("brightness", -1);
            ((View) bright.getParent().getParent()).setVisibility(br < 0 ? View.GONE : View.VISIBLE);
            if (!brightHeld) bright.setProgress(br);
        }
        showAudio(m.optJSONObject("audio"));
        if (p != null) showMedia(p);
    }

    private void showMedia(JSONObject p) {
        boolean any = p.has("id"), seek = p.optBoolean("seek");
        playing = p.optBoolean("playing");
        position = p.optLong("position");
        length = p.optLong("length");
        stamp = SystemClock.elapsedRealtime();
        for (Player q : new Player[]{big, small}) {
            String title = p.optString("title");
            q.title.setText(!any ? "Nothing playing" : title.isEmpty() ? p.optString("player") : title);
            q.artist.setText(any ? p.optString("artist") : "Play something in Brave to control it here");
            q.play.setImageResource(playing ? R.drawable.ic_pause : R.drawable.ic_play);
            enable(q.play, any);
            enable(q.next, p.optBoolean("next") || seek);
            enable(q.prev, p.optBoolean("prev") || seek);
            enable(q.back, seek);
            enable(q.fwd, seek);
            q.seek.setEnabled(seek);
        }
        showTime();
        JSONArray a = p.optJSONArray("players");
        String key = String.valueOf(a) + p.optString("id");
        if (key.equals(shownPlayers)) return;
        shownPlayers = key;
        sources.removeAllViews();
        strip.setVisibility(a != null && a.length() > 1 ? View.VISIBLE : View.GONE);
        for (int i = 0; a != null && a.length() > 1 && i < a.length(); i++) {
            JSONObject x = a.optJSONObject(i);
            String id = x.optString("id");
            boolean on = x.optBoolean("playing");
            LinearLayout l = box(false);
            l.setPadding(dp(16), 0, dp(20), 0);
            pressable(l, id.equals(p.optString("id")) ? RAISED : CARD, 18, () -> link.send("media", "cmd", "pick", "value", id));
            l.setContentDescription((on ? "Pause " : "Play ") + x.optString("title"));
            ImageView v = new ImageView(this);
            v.setImageResource(on ? R.drawable.ic_pause : R.drawable.ic_play);
            v.setImageTintList(ColorStateList.valueOf(ACCENT));
            l.addView(v, lp(36, 36, 0, 0, 0));
            LinearLayout t = box(true);
            t.addView(text(x.optString("title"), 16, TEXT));
            t.addView(text(x.optString("artist"), 14, DIM));
            l.addView(t, lp(0, WRAP, 1, 12, 0));
            sources.addView(l, lp(large ? 300 : 230, large ? 76 : 60, 0, i == 0 ? 0 : 12, 0));
        }
    }

    private android.widget.HorizontalScrollView strip;
    private String shownPlayers = "", shownBt = "";

    private static void enable(View v, boolean on) {
        v.setEnabled(on);
        v.setAlpha(on ? 1f : 0.35f);
    }

    private void showTime() {
        long t = position + (playing ? SystemClock.elapsedRealtime() - stamp : 0);
        if (length > 0) t = Math.min(t, length);
        for (Player q : new Player[]{big, small}) {
            q.total.setText(time(length));
            if (q.held) continue;
            q.now.setText(time(t));
            q.seek.setProgress(length > 0 ? (int) (t * 1000 / length) : 0);
        }
    }

    private static String time(long ms) {
        long s = ms / 1000;
        return s >= 3600 ? String.format("%d:%02d:%02d", s / 3600, s / 60 % 60, s % 60) : String.format("%d:%02d", s / 60, s % 60);
    }

    private void showApps(JSONArray a) {
        apps.removeAllViews();
        for (int i = 0; a != null && i < Math.min(6, a.length()); i++) {
            JSONObject x = a.optJSONObject(i);
            String id = x.optString("id");
            LinearLayout l = box(true);
            l.setGravity(Gravity.CENTER);
            l.setPadding(dp(6), dp(12), dp(6), dp(10));
            pressable(l, CARD, 18, () -> link.send("app", "id", id));
            ImageView v = new ImageView(this);
            v.setImageBitmap(bitmap(x.optString("icon")));
            l.addView(v, lp(48, 48, 0, 0, 0));
            TextView t = text(x.optString("name"), 14, DIM);
            t.setGravity(Gravity.CENTER);
            l.addView(t, lp(FILL, WRAP, 0, 0, 6));
            apps.addView(l, lp(0, WRAP, 1, i == 0 ? 0 : 12, 0));
        }
    }
}
