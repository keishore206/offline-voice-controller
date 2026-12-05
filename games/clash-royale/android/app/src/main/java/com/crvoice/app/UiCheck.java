package com.crvoice.app;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;

import java.io.InputStream;

/**
 * Recognises the 3 game screens AI mode taps on to start a Training Camp match, by comparing small reference patches
 * (assets/ui/*.png, cut from real screenshots) with the live frame:
 *   MAIN_MENU        "☰" button AND the Battle button both match   -> tap ☰ (top right; far from the Battle button)
 *   MENU_OPEN        the "Training Camp" entry of the ☰ menu         -> tap it
 *   TRAINING_DIALOG  "Do you want to start a training match?" No/OK  -> tap OK
 * Anything else (battles, results, popups, other apps) is OTHER and is never tapped. On 32 real screenshots the
 * matching screens score 0 and every other screen 51+ (mean colour difference), so the thresholds below sit far from both.
 */
public final class UiCheck {
    public enum Screen { MAIN_MENU, MENU_OPEN, TRAINING_DIALOG, OTHER }

    static final class Patch {
        final float x0, y0, x1, y1;
        final int w, h;
        final int[] px;

        Patch(float x0, float y0, float x1, float y1, int w, int h, int[] px) { this.x0 = x0; this.y0 = y0; this.x1 = x1; this.y1 = y1; this.w = w; this.h = h; this.px = px; }
    }

    // where to tap (normalised screen coordinates)
    public static final float[] TAP_MENU = {0.908f, 0.1205f}, TAP_TRAINING = {0.60f, 0.30f}, TAP_OK = {0.6806f, 0.5795f};
    static final float MATCH = 20f, MATCH_LOOSE = 25f;

    final Patch menu, battle, item, dialog;

    public UiCheck(Context c) throws Exception {
        menu = load(c, "menu_button", 0.86f, 0.095f, 0.96f, 0.145f);
        battle = load(c, "battle_button", 0.36f, 0.79f, 0.66f, 0.845f);
        item = load(c, "training_item", 0.40f, 0.283f, 0.80f, 0.318f);
        dialog = load(c, "training_dialog", 0.18f, 0.553f, 0.82f, 0.607f);
    }

    /** For the laptop test harness: patches given as packed RGB. */
    public UiCheck(int[][] px, int[][] wh) {
        menu = new Patch(0.86f, 0.095f, 0.96f, 0.145f, wh[0][0], wh[0][1], px[0]);
        battle = new Patch(0.36f, 0.79f, 0.66f, 0.845f, wh[1][0], wh[1][1], px[1]);
        item = new Patch(0.40f, 0.283f, 0.80f, 0.318f, wh[2][0], wh[2][1], px[2]);
        dialog = new Patch(0.18f, 0.553f, 0.82f, 0.607f, wh[3][0], wh[3][1], px[3]);
    }

    static Patch load(Context c, String name, float x0, float y0, float x1, float y1) throws Exception {
        try (InputStream in = c.getAssets().open("ui/" + name + ".png")) {
            Bitmap b = BitmapFactory.decodeStream(in);
            int[] px = new int[b.getWidth() * b.getHeight()];
            b.getPixels(px, 0, b.getWidth(), 0, 0, b.getWidth(), b.getHeight());
            return new Patch(x0, y0, x1, y1, b.getWidth(), b.getHeight(), px);
        }
    }

    /** Mean absolute RGB difference between the patch and the same region of the frame (0 = identical). */
    static float diff(Vision.Frame f, Patch p) {
        float rx = p.x0 * f.w, ry = p.y0 * f.h, rw = (p.x1 - p.x0) * f.w, rh = (p.y1 - p.y0) * f.h;
        long sum = 0;
        int n = 0;
        for (int j = 0; j < p.h; j += 2)
            for (int i = 0; i < p.w; i += 2) {
                int fx = (int) (rx + (i + 0.5f) * rw / p.w), fy = (int) (ry + (j + 0.5f) * rh / p.h);
                if (fx < 0 || fy < 0 || fx >= f.w || fy >= f.h) return 999;
                int a = f.px[fy * f.w + fx], b = p.px[j * p.w + i];
                sum += Math.abs(((a >> 16) & 255) - ((b >> 16) & 255)) + Math.abs(((a >> 8) & 255) - ((b >> 8) & 255)) + Math.abs((a & 255) - (b & 255));
                n += 3;
            }
        return n == 0 ? 999 : sum / (float) n;
    }

    public float[] scores(Vision.Frame f) { return new float[]{diff(f, menu), diff(f, battle), diff(f, item), diff(f, dialog)}; }

    public Screen detect(Vision.Frame f) {
        float[] s = scores(f);
        if (s[0] < MATCH && s[1] < MATCH_LOOSE) return Screen.MAIN_MENU;
        if (s[2] < MATCH) return Screen.MENU_OPEN;
        if (s[3] < MATCH_LOOSE) return Screen.TRAINING_DIALOG;
        return Screen.OTHER;
    }
}
