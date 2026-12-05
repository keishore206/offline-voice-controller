package com.crvoice.app;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.PathMeasure;
import android.graphics.RectF;
import android.graphics.Shader;
import android.graphics.Typeface;
import android.os.Build;
import android.os.SystemClock;
import android.view.RoundedCorner;
import android.view.View;
import android.view.WindowInsets;

/**
 * Glowing border drawn over the whole phone screen (never touchable), "Clash of Commits" colours:
 *   listening  - gold glow that follows your voice, with a light running around the edge
 *   executed   - green flash + a gold ring that sweeps inward, and a ripple where the card landed
 *   waiting    - royal-blue pulse (elixir)        error - crimson flash
 * No colour here is magenta, so the border never looks like elixir to the screen reader.
 */
public final class GlowView extends View {
    public static final int LISTEN = 0, DONE = 1, WAIT = 2, ERR = 3;
    static final int INK = 0xff2b2119, PARCH = 0xfffff6dc, GOLD = 0xffffc23a;
    private static final int[][] PALETTE = {
            {0xffffd75e, 0xffffc23a, 0xffe8961c, 0xffffc23a},   // listen: gold
            {0xff7fd66a, 0xff4aa63f, 0xff4aa63f, 0xff7fd66a},   // done: green
            {0xff6aa4ff, 0xff2f6fd6, 0xff2f6fd6, 0xff6aa4ff},   // wait: royal blue
            {0xffff7a63, 0xffd23b2f, 0xffd23b2f, 0xffff7a63},   // error: crimson
    };
    private final Paint p = new Paint(Paint.ANTI_ALIAS_FLAG), tp = new Paint(Paint.ANTI_ALIAS_FLAG), bp = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Path border = new Path(), seg = new Path();
    private PathMeasure pm;
    private float len, radius, dp;
    private final Shader[] shaders = new Shader[4];
    private float level, levelT, flash, comet;
    private int flashKind = DONE, mode = LISTEN;
    private long modeUntil, pillUntil, ringT = -10000, lastT;
    private float ringX, ringY;
    private String pill = "";
    private int pillKind = LISTEN;
    private boolean running;

    public GlowView(Context c) {
        super(c);
        dp = c.getResources().getDisplayMetrics().density;
        radius = 38 * dp;
        p.setStyle(Paint.Style.STROKE);
        p.setStrokeCap(Paint.Cap.ROUND);
        tp.setColor(INK);
        tp.setTextSize(16 * dp);
        Typeface tf;
        try { tf = c.getResources().getFont(R.font.lilita_one); } catch (Exception e) { tf = Typeface.create("sans-serif-black", Typeface.NORMAL); }
        tp.setTypeface(tf);
        setLayerType(LAYER_TYPE_HARDWARE, null);
    }

    @Override protected void onAttachedToWindow() {
        super.onAttachedToWindow();
        if (Build.VERSION.SDK_INT >= 31) {
            WindowInsets in = getRootWindowInsets();
            if (in != null) {
                RoundedCorner rc = in.getRoundedCorner(RoundedCorner.POSITION_TOP_LEFT);
                if (rc != null && rc.getRadius() > 0) radius = rc.getRadius();
            }
        }
    }

    @Override protected void onSizeChanged(int w, int h, int ow, int oh) {
        border.reset();
        float i = 1.5f * dp;
        border.addRoundRect(new RectF(i, i, w - i, h - i), radius, radius, Path.Direction.CW);
        pm = new PathMeasure(border, true);
        len = pm.getLength();
        for (int k = 0; k < 4; k++)
            shaders[k] = new LinearGradient(0, 0, 0, h, PALETTE[k], new float[]{0f, .35f, .7f, 1f}, Shader.TileMode.CLAMP);
    }

    private void wake() { if (!running) { running = true; lastT = SystemClock.uptimeMillis(); postInvalidateOnAnimation(); } }

    /** Mic level 0..1 while the voice detector hears speech. */
    public void setLevel(float lvl, boolean voice) {
        levelT = voice ? Math.max(0.35f, lvl) : 0f;
        if (levelT > 0.01f) wake();
    }

    public void flash(int kind) { flash = 1f; flashKind = kind; wake(); }

    public void mode(int m, long ms) { mode = m; modeUntil = SystemClock.uptimeMillis() + ms; wake(); }

    public void pill(String text, int kind, long ms) { pill = text; pillKind = kind; pillUntil = SystemClock.uptimeMillis() + ms; wake(); }

    public void ring(float x, float y) { ringX = x; ringY = y; ringT = SystemClock.uptimeMillis(); wake(); }

    @Override protected void onDraw(Canvas c) {
        long now = SystemClock.uptimeMillis();
        float dt = Math.min(0.1f, (now - lastT) / 1000f);
        lastT = now;
        level += (levelT - level) * Math.min(1f, dt * (levelT > level ? 14 : 4));
        flash *= (float) Math.pow(0.08, dt);
        boolean held = now < modeUntil;
        float pulse = 0.5f + 0.5f * (float) Math.sin(now / 180.0);
        float a = Math.max(level * 0.9f, flash);
        int kind = flash > level ? flashKind : LISTEN;
        if (held && (mode == WAIT || mode == ERR)) { a = Math.max(a, 0.45f + 0.35f * pulse); if (flash < 0.3f) kind = mode; }
        boolean ringOn = now - ringT < 700, pillOn = now < pillUntil;
        if (a < 0.01f && !ringOn && !pillOn && !held) { running = false; return; }

        if (a >= 0.01f && pm != null) {
            p.setShader(shaders[kind]);
            float[][] layers = {{28, .07f}, {16, .16f}, {8, .38f}, {3, 1f}};
            for (float[] L : layers) {
                p.setStrokeWidth(L[0] * dp);
                p.setAlpha((int) (255 * Math.min(1f, L[1] * a)));
                c.drawPath(border, p);
            }
            p.setShader(null);
            // a light running around the edge
            comet = (comet + dt * (0.35f + 0.6f * a)) % 1f;
            float s0 = comet * len, s1 = s0 + 0.14f * len;
            seg.reset();
            pm.getSegment(s0, Math.min(s1, len), seg, true);
            if (s1 > len) pm.getSegment(0, s1 - len, seg, true);
            p.setColor(kind == LISTEN ? 0xfffff3c9 : PALETTE[kind][0]);
            p.setStrokeWidth(12 * dp); p.setAlpha((int) (80 * a)); c.drawPath(seg, p);
            p.setStrokeWidth(3.5f * dp); p.setAlpha((int) (255 * a)); c.drawPath(seg, p);
            // inward sweep on execute
            if (flash > 0.05f && flashKind == DONE) {
                float k = 1 - flash, in = k * 90 * dp;
                p.setColor(GOLD);
                p.setStrokeWidth(3.5f * dp);
                p.setAlpha((int) (220 * flash));
                c.drawRoundRect(in, in, getWidth() - in, getHeight() - in, radius, radius, p);
            }
        }
        if (ringOn) {
            float k = (now - ringT) / 700f;
            p.setShader(null);
            p.setColor(INK);
            p.setStrokeWidth(4 * dp);
            p.setAlpha((int) (230 * (1 - k)));
            c.drawCircle(ringX, ringY, (10 + 46 * k) * dp, p);
            p.setColor(GOLD);
            p.setStrokeWidth(3 * dp);
            p.setAlpha((int) (255 * (1 - k)));
            c.drawCircle(ringX, ringY, (6 + 24 * k) * dp, p);
        }
        if (pillOn && !pill.isEmpty()) {
            // parchment banner with an ink outline and a state-coloured gem on the left
            float fade = Math.min(1f, (pillUntil - now) / 300f);
            String t = pill;
            float maxW = getWidth() - 48 * dp;
            while (tp.measureText(t) > maxW - 50 * dp && t.length() > 4) t = t.substring(0, t.length() - 2);
            if (!t.equals(pill)) t = t + "…";
            float tw = tp.measureText(t), h = 40 * dp, w = tw + 54 * dp, x = (getWidth() - w) / 2, y = 34 * dp, r = 12 * dp;
            bp.setStyle(Paint.Style.FILL);
            bp.setColor(INK);
            bp.setAlpha((int) (255 * fade));
            c.drawRoundRect(x, y + 4 * dp, x + w, y + h + 4 * dp, r, r, bp);           // chunky bottom edge
            bp.setColor(PARCH);
            bp.setAlpha((int) (245 * fade));
            c.drawRoundRect(x, y, x + w, y + h, r, r, bp);
            bp.setStyle(Paint.Style.STROKE);
            bp.setStrokeWidth(2.6f * dp);
            bp.setColor(INK);
            bp.setAlpha((int) (255 * fade));
            c.drawRoundRect(x, y, x + w, y + h, r, r, bp);
            float gx = x + 19 * dp, gy = y + h / 2;
            bp.setStyle(Paint.Style.FILL);
            bp.setColor(PALETTE[pillKind][1]);
            bp.setAlpha((int) (255 * fade));
            c.drawCircle(gx, gy, 7 * dp, bp);
            bp.setStyle(Paint.Style.STROKE);
            bp.setStrokeWidth(2 * dp);
            bp.setColor(INK);
            bp.setAlpha((int) (255 * fade));
            c.drawCircle(gx, gy, 7 * dp, bp);
            tp.setAlpha((int) (255 * fade));
            c.drawText(t, x + 34 * dp, y + h / 2 + tp.getTextSize() * 0.36f, tp);
        }
        postInvalidateOnAnimation();
    }
}
