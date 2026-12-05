package com.crvoice.app;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.GestureDescription;
import android.graphics.Path;
import android.graphics.PixelFormat;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.util.DisplayMetrics;
import android.view.Gravity;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityEvent;

import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * Accessibility service: (1) the glowing border overlay on top of every app, (2) the touch that plays a card
 * (drag from the hand slot to the arena spot, or tap card + tap spot). It only touches the screen when
 * ControlService asks it to after a voice / typed command.
 */
public final class CrAccessibility extends AccessibilityService {
    public static final String GAME = "com.supercell.clashroyale";
    static volatile CrAccessibility inst;
    private final Handler main = new Handler(Looper.getMainLooper());
    private WindowManager wm;
    private GlowView glow;
    volatile String fgPkg = "";

    public static CrAccessibility get() { return inst; }

    @Override protected void onServiceConnected() {
        inst = this;
        wm = (WindowManager) getSystemService(WINDOW_SERVICE);
        glow = new GlowView(this);
        WindowManager.LayoutParams lp = new WindowManager.LayoutParams(
                WindowManager.LayoutParams.MATCH_PARENT, WindowManager.LayoutParams.MATCH_PARENT,
                WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE | WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                        | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS
                        | WindowManager.LayoutParams.FLAG_HARDWARE_ACCELERATED,
                PixelFormat.TRANSLUCENT);
        lp.gravity = Gravity.TOP | Gravity.START;
        if (Build.VERSION.SDK_INT >= 28) lp.layoutInDisplayCutoutMode = Build.VERSION.SDK_INT >= 30
                ? WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS
                : WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
        if (Build.VERSION.SDK_INT >= 30) lp.setFitInsetsTypes(0);
        try { wm.addView(glow, lp); } catch (Exception e) { glow = null; }
        ControlService.uiLog("accessibility on: border glow + card control ready");
    }

    @Override public void onAccessibilityEvent(AccessibilityEvent e) {
        if (e.getEventType() != AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED || e.getPackageName() == null) return;
        String p = e.getPackageName().toString();
        if (p.equals(getPackageName()) || p.startsWith("com.android.systemui") || p.equals("android")) return;
        // only real app screens (activities) count - not toasts, keyboards, edge panels or popups
        CharSequence cls = e.getClassName();
        if (cls == null) return;
        try {
            getPackageManager().getActivityInfo(new android.content.ComponentName(p, cls.toString()), 0);
        } catch (Exception notAnActivity) {
            return;
        }
        if (!p.equals(fgPkg)) android.util.Log.d("CRVoice", "app in front: " + p);
        fgPkg = p;
    }

    @Override public void onInterrupt() { }

    @Override public void onDestroy() {
        inst = null;
        try { if (glow != null) wm.removeView(glow); } catch (Exception ignored) { }
        super.onDestroy();
    }

    public boolean gameInFront() { return fgPkg.isEmpty() || fgPkg.equals(GAME); }

    public int[] screenSize() {
        DisplayMetrics dm = new DisplayMetrics();
        wm.getDefaultDisplay().getRealMetrics(dm);
        return new int[]{Math.min(dm.widthPixels, dm.heightPixels), Math.max(dm.widthPixels, dm.heightPixels)};
    }

    // ---------- glow (any thread) ----------
    public void level(float l, boolean voice) { main.post(() -> { if (glow != null) glow.setLevel(l, voice); }); }

    public void flash(int kind) { main.post(() -> { if (glow != null) glow.flash(kind); }); }

    public void mode(int m, long ms) { main.post(() -> { if (glow != null) glow.mode(m, ms); }); }

    public void pill(String t, int kind, long ms) { main.post(() -> { if (glow != null) glow.pill(t, kind, ms); }); }

    public void ring(float x, float y) { main.post(() -> { if (glow != null) glow.ring(x, y); }); }

    // ---------- touch (call from a worker thread; blocks until the gesture finished) ----------
    /** Play a card: drag (hold the card 70 ms, then slide it to the spot) or tap card + tap spot. Pixel coordinates. */
    public boolean deploy(float sx, float sy, float tx, float ty, boolean drag) {
        CountDownLatch done = new CountDownLatch(1);
        AtomicBoolean ok = new AtomicBoolean(false);
        main.post(() -> {
            try {
                if (drag) dragGesture(sx, sy, tx, ty, done, ok);
                else tapThenTap(sx, sy, tx, ty, done, ok);
            } catch (Exception e) { done.countDown(); }
        });
        try { done.await(2, TimeUnit.SECONDS); } catch (InterruptedException ignored) { }
        return ok.get();
    }

    /** One tap (pixel coordinates); blocks until done. Used by AI mode to start a Training Camp match. */
    public boolean tapAt(float x, float y) {
        CountDownLatch done = new CountDownLatch(1);
        AtomicBoolean ok = new AtomicBoolean(false);
        main.post(() -> {
            try {
                boolean sent = dispatchGesture(tap(x, y), new GestureResultCallback() {
                    @Override public void onCompleted(GestureDescription g) { ok.set(true); done.countDown(); }

                    @Override public void onCancelled(GestureDescription g) { done.countDown(); }
                }, null);
                if (!sent) done.countDown();
            } catch (Exception e) { done.countDown(); }
        });
        try { done.await(2, TimeUnit.SECONDS); } catch (InterruptedException ignored) { }
        return ok.get();
    }

    private void dragGesture(float sx, float sy, float tx, float ty, CountDownLatch done, AtomicBoolean ok) {
        Path hold = new Path();
        hold.moveTo(sx, sy);
        hold.lineTo(sx, sy - 2);
        GestureDescription.StrokeDescription s1 = new GestureDescription.StrokeDescription(hold, 0, 70, true);
        boolean sent = dispatchGesture(new GestureDescription.Builder().addStroke(s1).build(), new GestureResultCallback() {
            @Override public void onCompleted(GestureDescription g) {
                Path move = new Path();
                move.moveTo(sx, sy - 2);
                move.lineTo(tx, ty);
                GestureDescription.StrokeDescription s2 = s1.continueStroke(move, 0, 230, false);
                boolean sent2 = dispatchGesture(new GestureDescription.Builder().addStroke(s2).build(), new GestureResultCallback() {
                    @Override public void onCompleted(GestureDescription g2) { ok.set(true); done.countDown(); }

                    @Override public void onCancelled(GestureDescription g2) { done.countDown(); }
                }, null);
                if (!sent2) done.countDown();
            }

            @Override public void onCancelled(GestureDescription g) { done.countDown(); }
        }, null);
        if (!sent) done.countDown();
    }

    private void tapThenTap(float sx, float sy, float tx, float ty, CountDownLatch done, AtomicBoolean ok) {
        boolean sent = dispatchGesture(tap(sx, sy), new GestureResultCallback() {
            @Override public void onCompleted(GestureDescription g) {
                main.postDelayed(() -> {
                    boolean s2 = dispatchGesture(tap(tx, ty), new GestureResultCallback() {
                        @Override public void onCompleted(GestureDescription g2) { ok.set(true); done.countDown(); }

                        @Override public void onCancelled(GestureDescription g2) { done.countDown(); }
                    }, null);
                    if (!s2) done.countDown();
                }, 60);
            }

            @Override public void onCancelled(GestureDescription g) { done.countDown(); }
        }, null);
        if (!sent) done.countDown();
    }

    private static GestureDescription tap(float x, float y) {
        Path p = new Path();
        p.moveTo(x, y);
        return new GestureDescription.Builder().addStroke(new GestureDescription.StrokeDescription(p, 0, 45)).build();
    }
}
