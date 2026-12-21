package io.github.vaibhavgabani.sidedeck;

import android.content.Context;
import android.text.InputType;
import android.view.KeyEvent;
import android.view.View;
import android.view.inputmethod.BaseInputConnection;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputConnection;
import android.view.inputmethod.InputMethodManager;

/** Invisible text target: whatever is typed on the on-screen keyboard goes to the laptop. */
final class Typer extends View {
    private final Link link;
    private String composing = "";

    Typer(Context c, Link link) {
        super(c);
        this.link = link;
        setFocusable(true);
        setFocusableInTouchMode(true);
    }

    void toggle() {
        InputMethodManager m = getContext().getSystemService(InputMethodManager.class);
        requestFocus();
        m.restartInput(this);
        if (!m.showSoftInput(this, InputMethodManager.SHOW_FORCED))
            m.toggleSoftInput(InputMethodManager.SHOW_FORCED, 0);
    }

    @Override
    public boolean onCheckIsTextEditor() {
        return true;
    }

    private void replace(String now) {
        int same = 0;
        while (same < Math.min(composing.length(), now.length()) && composing.charAt(same) == now.charAt(same)) same++;
        StringBuilder s = new StringBuilder();
        for (int i = same; i < composing.length(); i++) s.append('\b');
        s.append(now.substring(same));
        if (s.length() > 0) link.send("text", "s", s.toString());
        composing = now;
    }

    @Override
    public InputConnection onCreateInputConnection(EditorInfo a) {
        a.inputType = InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD
                | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS;
        a.imeOptions = EditorInfo.IME_FLAG_NO_EXTRACT_UI | EditorInfo.IME_FLAG_NO_FULLSCREEN | EditorInfo.IME_ACTION_NONE;
        composing = "";
        return new BaseInputConnection(this, false) {
            @Override
            public boolean commitText(CharSequence t, int p) {
                replace(t.toString());
                composing = "";
                return true;
            }

            @Override
            public boolean setComposingText(CharSequence t, int p) {
                replace(t.toString());
                return true;
            }

            @Override
            public boolean finishComposingText() {
                composing = "";
                return true;
            }

            @Override
            public boolean deleteSurroundingText(int before, int after) {
                for (int i = 0; i < before; i++) link.send("text", "s", "\b");
                return true;
            }

            @Override
            public boolean sendKeyEvent(KeyEvent e) {
                return key(e);
            }
        };
    }

    boolean key(KeyEvent e) {
        String s;
        switch (e.getKeyCode()) {
            case KeyEvent.KEYCODE_DEL: s = "\b"; break;
            case KeyEvent.KEYCODE_ENTER: s = "\n"; break;
            case KeyEvent.KEYCODE_TAB: s = "\t"; break;
            case KeyEvent.KEYCODE_ESCAPE: s = "\u001b"; break;
            default:
                int u = e.getUnicodeChar();
                if (u == 0) return false;
                s = new String(Character.toChars(u));
        }
        if (e.getAction() == KeyEvent.ACTION_DOWN) link.send("text", "s", s);
        return true;
    }

    @Override
    public boolean onKeyDown(int code, KeyEvent e) {
        return code != KeyEvent.KEYCODE_BACK && key(e) || super.onKeyDown(code, e);
    }
}
