package io.github.vaibhavgabani.sidedeck;

import android.content.Context;
import android.view.MotionEvent;
import android.view.View;

/** Touchpad: 1 finger moves, tap clicks, 2 fingers scroll, 2-finger tap right-clicks, tap-and-hold drags. */
final class Pad extends View {
    private final Link link;
    private final float slop;
    private float x, y, sx, sy;
    private long downAt, tapAt;
    private int most;
    private boolean moved, drag;

    Pad(Context c, Link link) {
        super(c);
        this.link = link;
        slop = 8 * getResources().getDisplayMetrics().density;
    }

    private static float mid(MotionEvent e, boolean horizontal) {
        float t = 0;
        int n = 0;
        for (int i = 0; i < e.getPointerCount(); i++) {
            if (e.getActionMasked() == MotionEvent.ACTION_POINTER_UP && i == e.getActionIndex()) continue;
            t += horizontal ? e.getX(i) : e.getY(i);
            n++;
        }
        return t / Math.max(1, n);
    }

    private void click(int b) {
        link.send("btn", "b", b, "d", true);
        link.send("btn", "b", b, "d", false);
    }

    @Override
    public boolean onTouchEvent(MotionEvent e) {
        float mx = mid(e, true), my = mid(e, false);
        switch (e.getActionMasked()) {
            case MotionEvent.ACTION_DOWN:
                sx = mx;
                sy = my;
                downAt = e.getEventTime();
                most = 1;
                moved = false;
                drag = downAt - tapAt < 250;
                if (drag) link.send("btn", "b", 0x110, "d", true);
                break;
            case MotionEvent.ACTION_POINTER_DOWN:
                most = Math.max(most, e.getPointerCount());
                break;
            case MotionEvent.ACTION_MOVE:
                float dx = mx - x, dy = my - y;
                if (!moved && Math.hypot(mx - sx, my - sy) < slop) return true;
                if (!moved) {
                    moved = true;
                    dx = dy = 0;
                }
                if (e.getPointerCount() >= 2) link.send("scroll", "x", -dx, "y", -dy);
                else if (most == 1) {
                    double gain = 1.1 + Math.min(1.6, Math.hypot(dx, dy) / 18);
                    link.send("move", "x", dx * gain, "y", dy * gain);
                }
                break;
            case MotionEvent.ACTION_UP:
                boolean tap = !moved && e.getEventTime() - downAt < 250;
                if (drag) link.send("btn", "b", 0x110, "d", false);
                else if (tap) click(most >= 2 ? 0x111 : 0x110);
                tapAt = tap && most == 1 && !drag ? e.getEventTime() : 0;
                break;
            case MotionEvent.ACTION_CANCEL:
                if (drag) link.send("btn", "b", 0x110, "d", false);
                break;
        }
        x = mx;
        y = my;
        return true;
    }
}
