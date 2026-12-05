package com.crvoice.app;

import java.util.ArrayList;
import java.util.List;

/**
 * Finds troops on the arena from their health bars and level badges: red/pink = enemy, blue = yours.
 * Works on the captured frame at half resolution (~4 ms on a phone). Tower HP bars, tower roofs / trim, the river,
 * the HUD, the "x2" elixir badge and the card bar are masked out. Positions are normalised (0..1) screen coordinates
 * of the unit's body (a little below its bar).
 */
public final class Units {
    public static final class Unit {
        public final float x, y;
        public final boolean enemy;

        public Unit(float x, float y, boolean enemy) { this.x = x; this.y = y; this.enemy = enemy; }

        @Override public String toString() { return String.format(java.util.Locale.US, "%s(%.2f,%.2f)", enemy ? "E" : "M", x, y); }
    }

    public final List<Unit> enemy = new ArrayList<>(), mine = new ArrayList<>();
    public final long t;

    public Units(long t) { this.t = t; }

    /**
     * Arena geometry from the calibration (your towers). The camera looks at the arena at an angle, so the enemy half
     * is drawn taller than yours: the enemy towers are about 1.5x as far from the river as yours on screen
     * (measured on a real match: river 0.437, your princess towers 0.585 / king 0.655, theirs 0.205 / 0.135).
     */
    public static final class Arena {
        public final float river, lx, rx, cx, towerY, kingY, enemyTowerY, enemyKingY;

        public Arena(float[] lb, float[] rb, float[] king, float[] lt, float[] rt) {
            river = (lb[1] + rb[1]) / 2;
            lx = (lt[0] + lb[0]) / 2; rx = (rt[0] + rb[0]) / 2; cx = king[0];
            towerY = (lt[1] + rt[1]) / 2; kingY = king[1];
            enemyTowerY = river - 1.57f * (towerY - river);
            enemyKingY = river - 1.385f * (kingY - river);
        }

        /** An enemy-side point "d" of the way from the river to the enemy princess towers (0 = river, 1 = towers). */
        public float enemySide(float d) { return river - d * (river - enemyTowerY); }
    }

    static boolean isRed(int r, int g, int b) {
        int mx = Math.max(r, Math.max(g, b)), mn = Math.min(r, Math.min(g, b));
        if (mx < 110 || mx == 0) return false;
        int d = mx - mn;
        if (d * 255 < 120 * mx) return false;                         // saturation > 120/255
        float h;
        if (mx == r) h = 60f * (((g - b) / (float) d) % 6f);
        else if (mx == g) h = 60f * (((b - r) / (float) d) + 2f);
        else h = 60f * (((r - g) / (float) d) + 4f);
        if (h < 0) h += 360f;
        return h >= 322f || h <= 6f;
    }

    static boolean isBlue(int r, int g, int b) {
        int mx = Math.max(r, Math.max(g, b)), mn = Math.min(r, Math.min(g, b));
        if (mx < 150 || mx != b) return false;
        int d = mx - mn;
        if (d * 255 < 80 * mx || d * 255 > 235 * mx) return false;   // saturation 80..235: not the (fully saturated) river
        float h = 60f * (((r - g) / (float) d) + 4f);
        return h >= 196f && h <= 214f;
    }

    public static Units detect(Vision.Frame f, Arena a) {
        Units out = new Units(f.t);
        final int W = f.w / 2, H = f.h / 2;
        boolean[] red = new boolean[W * H], blue = new boolean[W * H];
        // x: the crown counter / tower-fall banners sit on the screen edges, troops never do
        int y0 = (int) (0.085f * H), y1 = (int) (0.835f * H), x0 = (int) (0.05f * W), x1 = (int) (0.93f * W);
        float rLo = a.river - 0.02f, rHi = a.river + 0.02f;
        for (int y = y0; y < y1; y++) {
            float ny = y / (float) H;
            boolean riverRow = ny > rLo && ny < rHi;
            for (int x = x0; x < x1; x++) {
                float nx = x / (float) W;
                if (ny < 0.165f && nx > 0.86f) continue;                   // "x2" elixir badge
                int p = f.px[(2 * y) * f.w + 2 * x];
                int r = (p >> 16) & 255, g = (p >> 8) & 255, b = p & 255;
                if (isRed(r, g, b) && !enemyTower(a, nx, ny)) red[y * W + x] = true;
                else if (!riverRow && isBlue(r, g, b) && !myTower(a, nx, ny)) blue[y * W + x] = true;
            }
        }
        components(close(red, W, H), W, H, true, out.enemy);
        components(close(blue, W, H), W, H, false, out.mine);
        return out;
    }

    static boolean inBox(float nx, float ny, float cx, float cy, float hw, float top, float bot) {
        return nx > cx - hw && nx < cx + hw && ny > cy - top && ny < cy + bot;
    }

    /** Enemy towers: red roofs + red HP bar above them. */
    static boolean enemyTower(Arena a, float nx, float ny) {
        float ty = a.enemyTowerY, ky = a.enemyKingY;
        return inBox(nx, ny, a.lx, ty, 0.11f, 0.045f, 0.045f) || inBox(nx, ny, a.rx, ty, 0.11f, 0.045f, 0.045f)
                || inBox(nx, ny, a.cx, ky, 0.15f, 0.07f, 0.05f);
    }

    /** Your towers: blue trim + blue HP bar below them. */
    static boolean myTower(Arena a, float nx, float ny) {
        return inBox(nx, ny, a.lx, a.towerY, 0.11f, 0.03f, 0.045f) || inBox(nx, ny, a.rx, a.towerY, 0.11f, 0.03f, 0.045f)
                || inBox(nx, ny, a.cx, a.kingY, 0.15f, 0.05f, 0.1f);
    }

    /** Morphological closing (3 x 4 at half resolution): joins a badge cut in two by its white level digit. */
    static boolean[] close(boolean[] m, int W, int H) {
        boolean[] d = new boolean[W * H], e = new boolean[W * H];
        int rx = 2, ry = 1;
        for (int y = ry; y < H - ry; y++)
            for (int x = rx; x < W - rx; x++) {
                if (!m[y * W + x]) continue;
                for (int dy = -ry; dy <= ry; dy++) for (int dx = -rx; dx <= rx; dx++) d[(y + dy) * W + x + dx] = true;
            }
        for (int y = ry; y < H - ry; y++)
            for (int x = rx; x < W - rx; x++) {
                boolean all = true;
                for (int dy = -ry; dy <= ry && all; dy++) for (int dx = -rx; dx <= rx; dx++) if (!d[(y + dy) * W + x + dx]) { all = false; break; }
                e[y * W + x] = all;
            }
        return e;
    }

    /** Bars / badges = small, wide-ish blobs; a badge and its bar merge into one unit. */
    static void components(boolean[] m, int W, int H, boolean enemy, List<Unit> out) {
        int[] stack = new int[W * H];
        boolean[] seen = new boolean[W * H];
        List<int[]> parts = new ArrayList<>();
        for (int i = 0; i < W * H; i++) {
            if (!m[i] || seen[i]) continue;
            int sp = 0, minX = W, minY = H, maxX = 0, maxY = 0, area = 0;
            stack[sp++] = i; seen[i] = true;
            while (sp > 0) {
                int k = stack[--sp], x = k % W, y = k / W;
                area++;
                if (x < minX) minX = x; if (x > maxX) maxX = x; if (y < minY) minY = y; if (y > maxY) maxY = y;
                for (int dy = -1; dy <= 1; dy++) for (int dx = -1; dx <= 1; dx++) {
                    int nx = x + dx, ny = y + dy;
                    if (nx < 0 || ny < 0 || nx >= W || ny >= H) continue;
                    int n = ny * W + nx;
                    if (m[n] && !seen[n]) { seen[n] = true; stack[sp++] = n; }
                }
            }
            int w = maxX - minX + 1, h = maxY - minY + 1;
            if (w < 0.016f * W || w > 0.17f * W || h > 0.025f * H || h < Math.max(1, 0.004f * H)) continue;
            if (area < 0.4f * 0.016f * W * 0.006f * H || w < 0.9f * h) continue;
            parts.add(new int[]{minX, minY, maxX, maxY});
        }
        parts.sort((p, q) -> p[0] - q[0]);
        List<int[]> units = new ArrayList<>();
        outer:
        for (int[] p : parts) {
            for (int[] u : units)
                if (p[0] - u[2] < 0.03f * W && Math.abs((p[1] + p[3]) / 2f - (u[1] + u[3]) / 2f) < 0.012f * H) {
                    u[0] = Math.min(u[0], p[0]); u[1] = Math.min(u[1], p[1]); u[2] = Math.max(u[2], p[2]); u[3] = Math.max(u[3], p[3]);
                    continue outer;
                }
            units.add(p.clone());
        }
        for (int[] u : units) out.add(new Unit((u[0] + u[2]) / 2f / W, u[3] / (float) H + 0.025f, enemy));
    }

    @Override public String toString() { return "enemy " + enemy + " mine " + mine; }
}
