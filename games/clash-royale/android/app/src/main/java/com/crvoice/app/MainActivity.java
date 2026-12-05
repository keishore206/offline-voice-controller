package com.crvoice.app;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.res.ColorStateList;
import android.graphics.Canvas;
import android.graphics.ColorFilter;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.graphics.Shader;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.LayerDrawable;
import android.graphics.drawable.StateListDrawable;
import android.media.projection.MediaProjectionManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.SystemClock;
import android.provider.Settings;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;

import java.util.ArrayDeque;
import java.util.Locale;

/** Setup + control screen, "Clash of Commits" theme: sand + parchment, ink outlines, chunky gold / crimson buttons. */
public final class MainActivity extends Activity implements ControlService.Ui {
    static final int REQ_CAPTURE = 7, REQ_PERM = 8;
    static final String EXTRA_RECAPTURE = "recapture";
    private boolean pendingMatch;          // after screen sharing is allowed: AI starts a Training Camp match
    static final int INK = 0xff2b2119, INK2 = 0xff5a4632, HINT = 0xffb49b78, PARCH = 0xfffff6dc, PARCH2 = 0xfff8e6b8,
            CREAM = 0xfffff3c9, SAND = 0xfffff8df, CRIMSON = 0xffd23b2f, LEAF = 0xff2c6e25, ROYAL = 0xff1d4596, GOLD3 = 0xffa8620c;
    // chunky button colour sets: light, mid, dark
    static final int[] GOLD = {0xffffd75e, 0xffffc23a, 0xffe8961c}, BLUE = {0xff6aa4ff, 0xff2f6fd6, 0xff1d4596},
            RED = {0xffff7a63, 0xffd23b2f, 0xff8e1d16}, GREEN = {0xff7fd66a, 0xff4aa63f, 0xff2c6e25},
            STONE = {0xffc9c1b4, 0xff9a9184, 0xff6b6257};
    private float dp;
    private Typeface display, body;
    private TextView accBtn, micBtn, startBtn, statusTv, handTv, logTv;
    private final ArrayDeque<String> log = new ArrayDeque<>();
    private SharedPreferences prefs;

    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        dp = getResources().getDisplayMetrics().density;
        prefs = getSharedPreferences("crvoice", MODE_PRIVATE);
        try { display = getResources().getFont(R.font.lilita_one); } catch (Exception e) { display = Typeface.create("sans-serif-black", Typeface.NORMAL); }
        body = Typeface.create("sans-serif", Typeface.BOLD);
        getWindow().setStatusBarColor(SAND);
        getWindow().setNavigationBarColor(0xffe5b768);
        int ui = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR;
        if (Build.VERSION.SDK_INT >= 26) ui |= View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
        getWindow().getDecorView().setSystemUiVisibility(ui);

        ScrollView sv = new ScrollView(this);
        sv.setBackground(new SandBackdrop());
        LinearLayout col = new LinearLayout(this);
        col.setOrientation(LinearLayout.VERTICAL);
        int pad = (int) (16 * dp);
        col.setPadding(pad, (int) (22 * dp), pad, (int) (120 * dp));
        sv.addView(col);
        setContentView(sv);

        // ---- header: crest, ribbon, title ----
        LinearLayout head = new LinearLayout(this);
        head.setOrientation(LinearLayout.VERTICAL);
        head.setGravity(Gravity.CENTER_HORIZONTAL);
        ImageView crest = new ImageView(this);
        crest.setImageResource(R.drawable.ic_crest);
        head.addView(crest, new LinearLayout.LayoutParams((int) (78 * dp), (int) (78 * dp)));
        TextView rib = ribbon("CLASH OF COMMITS · PS-AI-01");
        LinearLayout.LayoutParams rlp = new LinearLayout.LayoutParams(-2, -2);
        rlp.topMargin = (int) (6 * dp);
        head.addView(rib, rlp);
        TextView title = display("CR VOICE", 46, INK);
        title.setShadowLayer(0.01f, 0, 3.5f * dp, CREAM);
        title.setGravity(Gravity.CENTER);
        head.addView(title);
        TextView tag = display("Speak. Deploy. Win.", 21, CRIMSON);
        tag.setShadowLayer(0.01f, 0, 2.5f * dp, CREAM);
        tag.setGravity(Gravity.CENTER);
        head.addView(tag);
        TextView sub = text("Say a card + a place - the card moves, the screen glows. Offline speech.", 13.5f, INK2);
        sub.setGravity(Gravity.CENTER);
        sub.setPadding(0, (int) (6 * dp), 0, 0);
        head.addView(sub);
        statusTv = display("", 18, INK);
        statusTv.setGravity(Gravity.CENTER);
        statusTv.setPadding((int) (14 * dp), (int) (7 * dp), (int) (14 * dp), (int) (9 * dp));
        LinearLayout.LayoutParams slp = new LinearLayout.LayoutParams(-2, -2);
        slp.topMargin = (int) (12 * dp);
        head.addView(statusTv, slp);
        col.addView(head);

        // ---- 1 accessibility ----
        LinearLayout p1 = panel(col, "1 · CARD CONTROL + GLOW");
        accBtn = button("", GOLD);
        accBtn.setOnClickListener(v -> startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)));
        p1.addView(accBtn);
        p1.addView(hint("Settings → Accessibility → Installed apps → CR Voice controller → ON.\n"
                + "Android 13+: if it is greyed out (\"restricted setting\"), open App info for CR Voice → ⋮ → "
                + "\"Allow restricted settings\", then try again."));
        TextView appInfo = button("OPEN APP INFO", STONE);
        appInfo.setOnClickListener(v -> startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                Uri.parse("package:" + getPackageName()))));
        p1.addView(appInfo);

        // ---- 2 microphone ----
        LinearLayout p2 = panel(col, "2 · MICROPHONE");
        micBtn = button("", GOLD);
        micBtn.setOnClickListener(v -> askPerms());
        p2.addView(micBtn);

        // ---- 3 start ----
        LinearLayout p3 = panel(col, "3 · BATTLE");
        startBtn = button("", GREEN);
        startBtn.setTextSize(23);
        startBtn.setOnClickListener(v -> toggle());
        p3.addView(startBtn);
        p3.addView(hint("START asks to record the screen (choose \"Entire screen\"): the app reads which cards are in "
                + "your hand and your elixir. Nothing is saved or sent anywhere. Then it opens Clash Royale."));

        // ---- AI mode ----
        LinearLayout pai = panel(col, "🤖 AI MODE");
        pai.addView(aiSwitch());
        pai.addView(hint("Switch it on and it plays by itself: it opens Clash Royale, starts a Training Camp match "
                + "(☰ → Training Camp → OK, only on screens it recognises exactly) and plays it - watching enemy troops "
                + "by their red health bars, defending the lane they attack, spelling swarms and building Giant pushes. "
                + "It never touches the ranked Battle button. If the phone locks, Android ends screen sharing: CR Voice "
                + "pops up, tap \"Share screen\" and it carries on. Training Camp and friendly battles only."));

        // ---- options ----
        LinearLayout p4 = panel(col, "OPTIONS");
        p4.addView(toggleRow("Drag the card to the spot (off: tap card, then tap spot)", "drag"));
        p4.addView(toggleRow("Wait for elixir before playing", "wait"));
        TextView test = button("TEST THE GLOW", BLUE);
        test.setOnClickListener(v -> testGlow());
        p4.addView(test);

        // ---- hand ----
        LinearLayout p5 = panel(col, "YOUR HAND");
        handTv = display("—", 18, INK);
        p5.addView(handTv);

        // ---- typed command ----
        LinearLayout p6 = panel(col, "TYPE A COMMAND");
        EditText et = input("giant right bridge then musketeer behind the king");
        et.setImeOptions(EditorInfo.IME_ACTION_SEND);
        et.setOnEditorActionListener((v, id, ev) -> {
            String s = et.getText().toString().trim();
            et.setText("");
            ControlService cs = ControlService.inst;
            if (s.isEmpty()) return true;
            if (cs == null) onLog("press START first");
            else {
                startGame();
                new Thread(() -> { SystemClock.sleep(1500); cs.submit(s, SystemClock.uptimeMillis()); }).start();
            }
            return true;
        });
        p6.addView(et);

        // ---- learn deck ----
        LinearLayout p7 = panel(col, "LEARN YOUR DECK");
        p7.addView(hint("Start a Training Camp battle, type the 4 cards in your hand (left → right), press LEARN, "
                + "then switch to the game within 4 seconds."));
        LinearLayout row = new LinearLayout(this);
        EditText[] names = new EditText[4];
        for (int i = 0; i < 4; i++) {
            names[i] = input("card " + (i + 1));
            names[i].setTextSize(13);
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, -2, 1);
            if (i > 0) lp.leftMargin = (int) (6 * dp);
            row.addView(names[i], lp);
        }
        LinearLayout.LayoutParams rowLp = new LinearLayout.LayoutParams(-1, -2);
        rowLp.topMargin = (int) (8 * dp);
        p7.addView(row, rowLp);
        TextView learn = button("LEARN (4 S)", GOLD);
        learn.setOnClickListener(v -> {
            ControlService cs = ControlService.inst;
            if (cs == null) { onLog("press START first"); return; }
            String[] n = new String[4];
            for (int i = 0; i < 4; i++) n[i] = names[i].getText().toString();
            onLog("switch to the game now…");
            startGame();
            new Thread(() -> {
                SystemClock.sleep(4000);
                String r = cs.learn(n);
                ControlService.uiLog(r);
            }).start();
        });
        p7.addView(learn);

        // ---- log ----
        LinearLayout p8 = panel(col, "BATTLE LOG");
        logTv = new TextView(this);
        logTv.setTextSize(12);
        logTv.setTextColor(0xffffe9b8);
        logTv.setTypeface(Typeface.MONOSPACE);
        logTv.setLineSpacing(2 * dp, 1f);
        logTv.setMinHeight((int) (60 * dp));
        int lp8 = (int) (10 * dp);
        logTv.setPadding(lp8, lp8, lp8, lp8);
        logTv.setBackground(round(INK, INK, 12, 0));
        p8.addView(logTv);

        TextView foot = text("Use it in Training Camp or friendly battles only, never in ranked play. "
                + "Fan project, not affiliated with or endorsed by Supercell.", 11.5f, INK2);
        foot.setGravity(Gravity.CENTER);
        foot.setPadding(0, (int) (18 * dp), 0, 0);
        col.addView(foot);
    }

    @Override protected void onResume() {
        super.onResume();
        ControlService.ui = this;
        refresh();
        handleRecapture(getIntent());
    }

    @Override protected void onNewIntent(Intent i) {
        super.onNewIntent(i);
        setIntent(i);
        handleRecapture(i);
    }

    /** The service asks for screen sharing again (Android stopped it, e.g. the phone was locked). */
    private void handleRecapture(Intent i) {
        if (i == null || !i.getBooleanExtra(EXTRA_RECAPTURE, false)) return;
        i.removeExtra(EXTRA_RECAPTURE);
        onLog("🤖 screen sharing ended - allow it again and the AI goes back to the game");
        startAi();
    }

    /**
     * AI mode "play now": make sure the controller runs with a live screen capture (asks for sharing only if needed),
     * open Clash Royale and let the AI start a Training Camp match and play it.
     */
    private void startAi() {
        ControlService cs = ControlService.inst;
        if (cs != null && cs.captureAlive()) {
            cs.wantMatch = true;
            startGame();
            return;
        }
        if (!micOn()) { askPerms(); return; }
        if (cs != null) startService(new Intent(this, ControlService.class).setAction(ControlService.ACTION_STOP));
        pendingMatch = true;
        MediaProjectionManager mpm = (MediaProjectionManager) getSystemService(MEDIA_PROJECTION_SERVICE);
        startActivityForResult(mpm.createScreenCaptureIntent(), REQ_CAPTURE);
    }

    @Override protected void onPause() {
        super.onPause();
        if (ControlService.ui == this) ControlService.ui = null;
    }

    // ---------- actions ----------
    private boolean accOn() {
        String s = Settings.Secure.getString(getContentResolver(), Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES);
        return s != null && s.contains(getPackageName() + "/");
    }

    private boolean micOn() { return checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED; }

    private void askPerms() {
        if (Build.VERSION.SDK_INT >= 33)
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO, Manifest.permission.POST_NOTIFICATIONS}, REQ_PERM);
        else requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, REQ_PERM);
    }

    @Override public void onRequestPermissionsResult(int rc, String[] p, int[] r) { refresh(); }

    private void toggle() {
        if (ControlService.inst != null) {
            startService(new Intent(this, ControlService.class).setAction(ControlService.ACTION_STOP));
            startBtn.postDelayed(this::refresh, 400);
            return;
        }
        if (!micOn()) { askPerms(); return; }
        if (!accOn()) onLog("tip: turn on step 1 so the app can move the cards and show the glow");
        MediaProjectionManager mpm = (MediaProjectionManager) getSystemService(MEDIA_PROJECTION_SERVICE);
        startActivityForResult(mpm.createScreenCaptureIntent(), REQ_CAPTURE);
    }

    @Override protected void onActivityResult(int req, int res, Intent data) {
        super.onActivityResult(req, res, data);
        if (req != REQ_CAPTURE) return;
        if (res != RESULT_OK || data == null) { pendingMatch = false; onLog("screen capture was not allowed - the app needs it to see your hand"); return; }
        boolean match = pendingMatch || prefs.getBoolean("ai", false);
        pendingMatch = false;
        // a stopped service may still be shutting down: start the new one a moment later
        startBtn.postDelayed(() -> ControlService.start(this, res, data, match), ControlService.inst != null ? 700 : 0);
        startBtn.postDelayed(() -> { refresh(); startGame(); }, 900);
    }

    private void startGame() {
        Intent i = getPackageManager().getLaunchIntentForPackage(CrAccessibility.GAME);
        if (i != null) startActivity(i);
        else onLog("Clash Royale is not installed");
    }

    private void testGlow() {
        CrAccessibility a = CrAccessibility.get();
        if (a == null) { onLog("turn on step 1 first"); return; }
        a.pill("🎤 musketeer behind the king…", GlowView.LISTEN, 1500);
        a.level(0.8f, true);
        startBtn.postDelayed(() -> a.level(0, false), 1300);
        startBtn.postDelayed(() -> {
            int[] s = a.screenSize();
            a.flash(GlowView.DONE);
            a.ring(s[0] / 2f, s[1] * 0.62f);
            a.pill("✓ MUSKETEER → BEHIND KING · 412 ms", GlowView.DONE, 2000);
        }, 1600);
    }

    // ---------- ControlService.Ui ----------
    @Override public void onLog(String line) {
        log.addFirst(line);
        while (log.size() > 40) log.removeLast();
        if (logTv != null) logTv.setText(String.join("\n", log));
        refresh();
    }

    @Override public void onState(String[] hand, float el, boolean running) {
        StringBuilder b = new StringBuilder();
        for (int i = 0; i < 4; i++) b.append(i + 1).append(": ").append(hand[i] == null ? "?" : hand[i]).append(i < 3 ? "   " : "");
        handTv.setText(String.format(Locale.US, "%s\nelixir %.1f", b, el));
        if (!running) refresh();
    }

    private void refresh() {
        if (accBtn == null) return;
        boolean acc = accOn(), mic = micOn(), run = ControlService.inst != null;
        accBtn.setText(acc ? "✓  ACCESSIBILITY IS ON" : "TURN ON ACCESSIBILITY  ▸");
        accBtn.setBackground(chunky(acc ? GREEN : GOLD));
        micBtn.setText(mic ? "✓  MICROPHONE ALLOWED" : "ALLOW MICROPHONE  ▸");
        micBtn.setBackground(chunky(mic ? GREEN : GOLD));
        startBtn.setText(run ? "■  STOP" : "▶  START BATTLE");
        startBtn.setBackground(chunky(run ? RED : GREEN));
        String st = run ? "● LISTENING - SAY A CARD + A PLACE" : acc && mic ? "READY - PRESS START" : "FINISH STEPS 1 AND 2";
        int c = run ? LEAF : acc && mic ? ROYAL : GOLD3;
        statusTv.setText(st);
        statusTv.setTextColor(c);
        statusTv.setBackground(round(PARCH, INK, 999, 2.5f));
    }

    // ---------- tiny themed UI kit ----------
    private TextView text(String s, float sp, int color) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(sp);
        t.setTextColor(color);
        t.setTypeface(body);
        t.setLineSpacing(2 * dp, 1f);
        return t;
    }

    private TextView display(String s, float sp, int color) {
        TextView t = text(s, sp, color);
        t.setTypeface(display);
        t.setLineSpacing(0, 1f);
        return t;
    }

    private TextView hint(String s) {
        TextView t = text(s, 12.5f, INK2);
        t.setPadding(0, (int) (8 * dp), 0, 0);
        return t;
    }

    private TextView ribbon(String s) {
        TextView t = display(s, 14, 0xffffffff);
        t.setLetterSpacing(0.06f);
        t.setShadowLayer(0.01f, 0, 2 * dp, 0x66000000);
        int h = (int) (12 * dp), v = (int) (5 * dp);
        t.setPadding(h, v, h, v + (int) (4 * dp));
        t.setBackground(chunkyFlat(RED, 9, 3));
        return t;
    }

    /** Parchment panel with an ink outline, a chunky bottom edge and a crimson ribbon title. */
    private LinearLayout panel(LinearLayout parent, String title) {
        LinearLayout p = new LinearLayout(this);
        p.setOrientation(LinearLayout.VERTICAL);
        int pad = (int) (14 * dp);
        p.setPadding(pad, pad, pad, pad + (int) (6 * dp));
        GradientDrawable face = new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM, new int[]{PARCH, PARCH2});
        face.setCornerRadius(18 * dp);
        face.setStroke((int) (3 * dp), INK);
        LayerDrawable bg = new LayerDrawable(new Drawable[]{round(INK, INK, 18, 0), face});
        bg.setLayerInset(1, 0, 0, 0, (int) (6 * dp));
        p.setBackground(bg);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.topMargin = (int) (18 * dp);
        parent.addView(p, lp);
        TextView r = ribbon(title);
        LinearLayout.LayoutParams rl = new LinearLayout.LayoutParams(-2, -2);
        rl.bottomMargin = (int) (4 * dp);
        p.addView(r, rl);
        return p;
    }

    private GradientDrawable round(int fill, int stroke, float r, float strokeDp) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(fill);
        g.setCornerRadius(r * dp);
        if (strokeDp > 0) g.setStroke((int) (strokeDp * dp), stroke);
        return g;
    }

    /** Game button: ink base showing 5 dp below a glossy colour face; pressed = face sinks onto the base. */
    private Drawable chunky(int[] c) {
        StateListDrawable s = new StateListDrawable();
        s.addState(new int[]{android.R.attr.state_pressed}, chunkyLayer(c, 14, (int) (4 * dp), (int) (1 * dp)));
        s.addState(new int[]{}, chunkyLayer(c, 14, 0, (int) (5 * dp)));
        return s;
    }

    private Drawable chunkyFlat(int[] c, float r, float edge) { return chunkyLayer(c, r, 0, (int) (edge * dp)); }

    private Drawable chunkyLayer(int[] c, float r, int top, int bottom) {
        GradientDrawable face = new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM, new int[]{c[0], c[1], c[2]});
        face.setCornerRadius(r * dp);
        face.setStroke((int) (3 * dp), INK);
        GradientDrawable gloss = new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM, new int[]{0x66ffffff, 0x00ffffff});
        gloss.setCornerRadius(r * dp * .7f);
        LayerDrawable l = new LayerDrawable(new Drawable[]{round(INK, INK, r, 0), face, gloss});
        l.setLayerInset(1, 0, top, 0, bottom);
        int g = (int) (5 * dp);
        l.setLayerInset(2, g, top + (int) (4 * dp), g, bottom + (int) (22 * dp));
        return l;
    }

    private TextView button(String s, int[] colors) {
        TextView t = display(s, 19, 0xffffffff);
        t.setGravity(Gravity.CENTER);
        t.setLetterSpacing(0.03f);
        t.setShadowLayer(0.01f, 0, 2.2f * dp, 0x99402000);
        t.setPadding((int) (10 * dp), (int) (13 * dp), (int) (10 * dp), (int) (18 * dp));
        t.setBackground(chunky(colors));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.topMargin = (int) (10 * dp);
        t.setLayoutParams(lp);
        return t;
    }

    private EditText input(String hintText) {
        EditText e = new EditText(this);
        e.setHint(hintText);
        e.setHintTextColor(HINT);
        e.setTextColor(INK);
        e.setTypeface(body);
        e.setSingleLine(true);
        e.setInputType(InputType.TYPE_CLASS_TEXT);
        e.setBackground(round(0xfffffdf3, INK, 12, 3));
        int p = (int) (12 * dp);
        e.setPadding(p, (int) (10 * dp), p, (int) (10 * dp));
        return e;
    }

    /** AI mode switch: asks once for confirmation (Training Camp / friendly battles only). */
    private View aiSwitch() {
        Switch s = (Switch) toggleRow("AI plays the battle by itself", "ai");
        s.setChecked(prefs.getBoolean("ai", false));
        s.setTextSize(16);
        s.setTypeface(display);
        s.setOnCheckedChangeListener((v, on) -> {
            if (!on) { ControlService.setAi(this, false); return; }
            if (prefs.getBoolean("ai_ok", false)) { ControlService.setAi(this, true); startAi(); return; }
            new android.app.AlertDialog.Builder(this)
                    .setTitle("Turn on AI mode?")
                    .setMessage("The AI will play your cards by itself during a battle.\n\nUse it in Training Camp or "
                            + "friendly battles only. Supercell does not allow bots in ranked / ladder matches, and it "
                            + "would be unfair to other players.")
                    .setPositiveButton("Training Camp only - turn on", (d, w) -> {
                        prefs.edit().putBoolean("ai_ok", true).apply();
                        ControlService.setAi(this, true);
                        startAi();
                    })
                    .setNegativeButton("Cancel", (d, w) -> v.setChecked(false))
                    .setOnCancelListener(d -> v.setChecked(false))
                    .show();
        });
        return s;
    }

    private View toggleRow(String label, String key) {
        Switch s = new Switch(this);
        s.setText(label);
        s.setTextColor(INK);
        s.setTypeface(body);
        s.setTextSize(14);
        s.setChecked(prefs.getBoolean(key, !"ai".equals(key)));
        s.setPadding(0, (int) (8 * dp), 0, (int) (8 * dp));
        int[][] st = {{android.R.attr.state_checked}, {}};
        s.setThumbTintList(new ColorStateList(st, new int[]{0xffffffff, 0xfffff6dc}));
        s.setTrackTintList(new ColorStateList(st, new int[]{0xff4aa63f, 0xffb8a37a}));
        s.setOnCheckedChangeListener((v, on) -> prefs.edit().putBoolean(key, on).apply());
        return s;
    }

    /** Warm sky, sun rays from the top and low-poly hills along the bottom (stays put while the page scrolls). */
    private final class SandBackdrop extends Drawable {
        private final Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Path path = new Path();

        @Override public void draw(Canvas c) {
            Rect b = getBounds();
            float w = b.width(), h = b.height();
            p.setShader(new LinearGradient(0, 0, 0, h, new int[]{0xfffff8df, 0xfffbe7b4, 0xfff1cf86, 0xffe5b768},
                    new float[]{0f, .35f, .75f, 1f}, Shader.TileMode.CLAMP));
            c.drawRect(b, p);
            p.setShader(null);
            p.setColor(0x2effffff);                                      // rays
            float cx = w / 2, cy = -h * .05f, R = Math.max(w, h) * 1.6f;
            for (int i = 0; i < 28; i++) {
                double a0 = Math.PI * i / 14.0, a1 = a0 + Math.PI / 40;
                path.reset();
                path.moveTo(cx, cy);
                path.lineTo(cx + (float) Math.cos(a0) * R, cy + (float) Math.sin(a0) * R);
                path.lineTo(cx + (float) Math.cos(a1) * R, cy + (float) Math.sin(a1) * R);
                path.close();
                c.drawPath(path, p);
            }
            hills(c, w, h, 0xffe3b768, new float[]{0, .55f, .08f, .42f, .2f, .5f, .32f, .38f, .46f, .5f, .6f, .36f, .74f, .48f, .86f, .4f, 1, .46f}, 150 * dp);
            hills(c, w, h, 0xffd3a052, new float[]{0, .6f, .12f, .45f, .28f, .62f, .44f, .48f, .6f, .64f, .76f, .5f, .9f, .62f, 1, .52f}, 110 * dp);
            hills(c, w, h, 0xffc38b42, new float[]{0, .55f, .18f, .4f, .38f, .62f, .58f, .45f, .78f, .62f, 1, .48f}, 64 * dp);
        }

        private void hills(Canvas c, float w, float h, int color, float[] pts, float height) {
            path.reset();
            path.moveTo(0, h);
            for (int i = 0; i < pts.length; i += 2) path.lineTo(pts[i] * w, h - height * (1 - pts[i + 1]) * 1.6f);
            path.lineTo(w, h);
            path.close();
            p.setColor(color);
            c.drawPath(path, p);
        }

        @Override public void setAlpha(int a) { }

        @Override public void setColorFilter(ColorFilter cf) { }

        @SuppressWarnings("deprecation") @Override public int getOpacity() { return PixelFormat.OPAQUE; }
    }
}
