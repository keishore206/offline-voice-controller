package com.crvoice.app;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Hand cards (template matching on the learned deck), elixir (pixel colour), arena points. Port of vision.py. */
public final class Vision {
    /** One captured screen: packed 0xRRGGBB pixels. */
    public static final class Frame {
        public final int w, h;
        public final int[] px;
        public final long t;

        public Frame(int w, int h, int[] px, long t) { this.w = w; this.h = h; this.px = px; this.t = t; }
    }

    static final int CW = 50, CH = 78;           // half of vision.py's 100 x 125*1.25 search crop
    static final float UP = 0.25f;               // extra room above: a selected card pops up
    static final double MATCH = 0.80;            // TM_CCOEFF_NORMED threshold (true matches 0.96-0.99, look-alikes < 0.77)

    static final class Tpl {
        final int w, h;
        final float[] zm;     // zero-mean pixels
        final double sumSq;

        Tpl(int w, int h, float[] g) {
            this.w = w; this.h = h;
            double m = 0;
            for (float v : g) m += v;
            m /= g.length;
            zm = new float[g.length];
            double s = 0;
            for (int i = 0; i < g.length; i++) { zm[i] = (float) (g[i] - m); s += zm[i] * zm[i]; }
            sumSq = s;
        }
    }

    public final float[][] slots = new float[4][2];
    public final float[][] elixir = new float[2][2];
    float[] lb, rb, king, lt, rt;
    public final LinkedHashMap<String, Tpl> templates = new LinkedHashMap<>();
    public final double[] lastConf = new double[4];

    public Vision(Context c) throws Exception {
        this(Cards.readAsset(c, "calibration.json"));
        String[] files = c.getAssets().list("cards");
        if (files != null) for (String f : files) {
            if (!f.endsWith(".png")) continue;
            try (InputStream in = c.getAssets().open("cards/" + f)) { addTemplate(f.substring(0, f.length() - 4).replace("_", " "), BitmapFactory.decodeStream(in)); }
        }
        File learned = new File(c.getFilesDir(), "cards");      // cards learned on the phone override the bundled ones
        File[] lf = learned.listFiles();
        if (lf != null) for (File f : lf) {
            String n = f.getName();
            if (n.endsWith(".png")) addTemplate(n.substring(0, n.length() - 4).replace("_", " "), BitmapFactory.decodeFile(f.getPath()));
        }
    }

    public Vision(String calJson) throws Exception {
        JSONObject cal = new JSONObject(calJson);
        JSONArray s = cal.getJSONArray("slots");
        for (int i = 0; i < 4; i++) slots[i] = pt(s.getJSONArray(i));
        JSONArray e = cal.getJSONArray("elixir");
        elixir[0] = pt(e.getJSONArray(0));
        elixir[1] = pt(e.getJSONArray(1));
        lb = pt(cal.getJSONArray("left_bridge"));
        rb = pt(cal.getJSONArray("right_bridge"));
        king = pt(cal.getJSONArray("king"));
        lt = pt(cal.getJSONArray("left_tower"));
        rt = pt(cal.getJSONArray("right_tower"));
    }

    static float[] pt(JSONArray a) throws Exception { return new float[]{(float) a.getDouble(0), (float) a.getDouble(1)}; }

    static float gray(int p) { return 0.299f * ((p >> 16) & 255) + 0.587f * ((p >> 8) & 255) + 0.114f * (p & 255); }

    /** Template png (70 x 95, the inner part of a 100 x 125 card crop) -> half size, like the search crop. */
    void addTemplate(String name, Bitmap b) {
        if (b == null) return;
        int[] px = new int[b.getWidth() * b.getHeight()];
        b.getPixels(px, 0, b.getWidth(), 0, 0, b.getWidth(), b.getHeight());
        addTemplateRgb(name, b.getWidth(), b.getHeight(), px);
    }

    /** Same, from packed RGB pixels (also used by the desktop test harness). */
    public void addTemplateRgb(String name, int fw, int fh, int[] px) {
        int w = fw / 2, h = fh / 2;
        float[] g = new float[w * h];
        for (int y = 0; y < h; y++)
            for (int x = 0; x < w; x++)
                g[y * w + x] = (gray(px[2 * y * fw + 2 * x]) + gray(px[2 * y * fw + 2 * x + 1])
                        + gray(px[(2 * y + 1) * fw + 2 * x]) + gray(px[(2 * y + 1) * fw + 2 * x + 1])) / 4f;
        templates.put(name, new Tpl(w, h, g));
    }

    public List<String> deck() { return new ArrayList<>(templates.keySet()); }

    /** Card crop of slot i (with room above), resampled to CW x CH grey, like vision.slot_crop(..., UP). */
    float[] slotCrop(Frame f, int i) {
        double cx = slots[i][0] * f.w, cy = slots[i][1] * f.h;
        double d = Math.hypot((slots[3][0] - slots[0][0]) * f.w, (slots[3][1] - slots[0][1]) * f.h) / 3.0;
        double cw = 0.80 * d, ch = 1.25 * cw;
        double x0 = cx - cw / 2, y0 = cy - ch / 2 - UP * ch, w = cw, h = ch * (1 + UP);
        float[] out = new float[CW * CH];
        for (int y = 0; y < CH; y++) {
            for (int x = 0; x < CW; x++) {
                // average 2x2 sub-samples (the template went through the same 2x down-scaling)
                float s = 0;
                for (int k = 0; k < 4; k++) {
                    double sx = x0 + (x + 0.25 + 0.5 * (k & 1)) / CW * w, sy = y0 + (y + 0.25 + 0.5 * (k >> 1)) / CH * h;
                    int ix = (int) Math.max(0, Math.min(f.w - 1, sx)), iy = (int) Math.max(0, Math.min(f.h - 1, sy));
                    s += gray(f.px[iy * f.w + ix]);
                }
                out[y * CW + x] = s / 4f;
            }
        }
        return out;
    }

    /** Best normalised cross-correlation (cv2.TM_CCOEFF_NORMED) of the template anywhere in the crop. */
    static double match(float[] img, Tpl t) {
        int iw = CW, ih = CH, tw = Math.min(t.w, iw), th = Math.min(t.h, ih);
        double[] ii = new double[(iw + 1) * (ih + 1)], ii2 = new double[(iw + 1) * (ih + 1)];
        for (int y = 0; y < ih; y++) {
            double r = 0, r2 = 0;
            for (int x = 0; x < iw; x++) {
                double v = img[y * iw + x];
                r += v; r2 += v * v;
                ii[(y + 1) * (iw + 1) + x + 1] = ii[y * (iw + 1) + x + 1] + r;
                ii2[(y + 1) * (iw + 1) + x + 1] = ii2[y * (iw + 1) + x + 1] + r2;
            }
        }
        int n = tw * th;
        double best = -1;
        for (int y = 0; y + th <= ih; y++) {
            for (int x = 0; x + tw <= iw; x++) {
                double sum = rect(ii, iw, x, y, tw, th), sq = rect(ii2, iw, x, y, tw, th);
                double var = sq - sum * sum / n;
                if (var < 1e-3) continue;
                double s = 0;
                for (int ty = 0; ty < th; ty++) {
                    int ri = (y + ty) * iw + x, rt = ty * t.w;
                    for (int tx = 0; tx < tw; tx++) s += img[ri + tx] * t.zm[rt + tx];
                }
                double r = s / Math.sqrt(var * t.sumSq);
                if (r > best) best = r;
            }
        }
        return best;
    }

    static double rect(double[] ii, int iw, int x, int y, int w, int h) {
        int W = iw + 1;
        return ii[(y + h) * W + x + w] - ii[y * W + x + w] - ii[(y + h) * W + x] + ii[y * W + x];
    }

    /** Which deck card is in each of the 4 slots (null = unknown / not in a battle). Greedy unique assignment. */
    public String[] readHand(Frame f) {
        String[] hand = new String[4];
        if (templates.isEmpty()) return hand;
        List<Map.Entry<String, Tpl>> ts = new ArrayList<>(templates.entrySet());
        double[][] sc = new double[4][ts.size()];
        for (int i = 0; i < 4; i++) {
            float[] crop = slotCrop(f, i);
            for (int j = 0; j < ts.size(); j++) sc[i][j] = match(crop, ts.get(j).getValue());
        }
        for (int i = 0; i < 4; i++) lastConf[i] = 0;
        for (int k = 0; k < 4; k++) {
            int bi = -1, bj = -1;
            double b = -2;
            for (int i = 0; i < 4; i++) for (int j = 0; j < ts.size(); j++) if (sc[i][j] > b) { b = sc[i][j]; bi = i; bj = j; }
            if (bi < 0 || b < MATCH) break;
            hand[bi] = ts.get(bj).getKey();
            lastConf[bi] = b;
            for (int j = 0; j < ts.size(); j++) sc[bi][j] = -2;
            for (int i = 0; i < 4; i++) sc[i][bj] = -2;
        }
        return hand;
    }

    /** Elixir 0..10 from the purple fill of the elixir bar. */
    public float readElixir(Frame f) {
        int n = 120, filled = 0;
        for (int k = 0; k < n; k++) {
            float t = (k + 0.5f) / n;
            int x = (int) ((elixir[0][0] + (elixir[1][0] - elixir[0][0]) * t) * f.w);
            int y = (int) ((elixir[0][1] + (elixir[1][1] - elixir[0][1]) * t) * f.h);
            int p = f.px[Math.min(y, f.h - 1) * f.w + Math.min(x, f.w - 1)];
            int r = (p >> 16) & 255, g = (p >> 8) & 255, b = p & 255;
            if (r > 110 && b > 110 && g < 0.7 * Math.min(r, b)) filled++;
        }
        return Math.round(filled * 100f / n) / 10f;
    }

    /** Arena spot -> normalised screen point (same rules as vision.Vision.point). */
    public float[] point(String key, boolean spell) {
        float river = (lb[1] + rb[1]) / 2, tower = (lt[1] + rt[1]) / 2, span = tower - river;
        float cx = king[0], lx = (lt[0] + lb[0]) / 2, rx = (rt[0] + rb[0]) / 2;
        float x, y;
        switch (key) {
            case "left bridge": x = lb[0]; y = spell ? river : river + 0.27f * span; break;
            case "right bridge": x = rb[0]; y = spell ? river : river + 0.27f * span; break;
            case "left": x = lx; y = river + 0.55f * span; break;
            case "right": x = rx; y = river + 0.55f * span; break;
            case "left tower": x = lx; y = tower - 0.28f * span; break;
            case "right tower": x = rx; y = tower - 0.28f * span; break;
            case "behind left tower": x = lx; y = tower + 0.3f * span; break;
            case "behind right tower": x = rx; y = tower + 0.3f * span; break;
            case "back left": x = lx + 0.35f * (cx - lx); y = king[1]; break;
            case "back right": x = rx + 0.35f * (cx - rx); y = king[1]; break;
            case "behind king": x = cx; y = king[1] + 0.38f * span; break;
            case "front king": x = cx; y = king[1] - 0.35f * span; break;
            case "king": x = cx; y = king[1]; break;
            // the enemy half is drawn ~1.5x taller than yours (camera angle), see Units.Arena
            case "enemy left tower": x = lx; y = river - 1.57f * span; break;
            case "enemy right tower": x = rx; y = river - 1.57f * span; break;
            case "enemy king": x = cx; y = river - 1.385f * (king[1] - river); break;
            case "enemy left": x = lx; y = river - 0.4f * 1.57f * span; break;
            case "enemy right": x = rx; y = river - 0.4f * 1.57f * span; break;
            case "enemy middle": x = cx; y = river - 0.45f * 1.57f * span; break;
            default: x = cx; y = river + 0.45f * span;                      // middle
        }
        if (!spell && y < river + 0.25f * span) {          // troops can't go on the river / enemy side
            x = x < cx ? lb[0] : x > cx ? rb[0] : cx;
            y = river + 0.27f * span;
        }
        return new float[]{x, y};
    }

    /** Save the card in slot i as a new template (learning a deck on the phone). */
    public void learn(Context c, Frame f, int i, String name) throws Exception {
        double cx = slots[i][0] * f.w, cy = slots[i][1] * f.h;
        double d = Math.hypot((slots[3][0] - slots[0][0]) * f.w, (slots[3][1] - slots[0][1]) * f.h) / 3.0;
        double cw = 0.80 * d, ch = 1.25 * cw;
        // 100 x 125 card crop, keep the inner 70 x 95 part (vision.make_template)
        Bitmap out = Bitmap.createBitmap(70, 95, Bitmap.Config.ARGB_8888);
        for (int y = 0; y < 95; y++)
            for (int x = 0; x < 70; x++) {
                double sx = cx - cw / 2 + (x + 15 + 0.5) / 100.0 * cw, sy = cy - ch / 2 + (y + 15 + 0.5) / 125.0 * ch;
                int ix = (int) Math.max(0, Math.min(f.w - 1, sx)), iy = (int) Math.max(0, Math.min(f.h - 1, sy));
                int g = (int) gray(f.px[iy * f.w + ix]);
                out.setPixel(x, y, 0xff000000 | (g << 16) | (g << 8) | g);
            }
        File dir = new File(c.getFilesDir(), "cards");
        dir.mkdirs();
        try (java.io.FileOutputStream fo = new java.io.FileOutputStream(new File(dir, name.replace(" ", "_") + ".png"))) {
            out.compress(Bitmap.CompressFormat.PNG, 100, fo);
        }
        addTemplate(name, out);
    }
}
