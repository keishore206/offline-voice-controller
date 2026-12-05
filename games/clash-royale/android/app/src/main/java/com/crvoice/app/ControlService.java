package com.crvoice.app;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ServiceInfo;
import android.content.res.AssetManager;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.SystemClock;

import org.json.JSONArray;
import org.vosk.LibVosk;
import org.vosk.LogLevel;
import org.vosk.Model;

import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * Runs while the controller is on (foreground service: microphone + screen capture):
 *   VoiceEngine  ->  parse  ->  queue  ->  executor: find the card in the hand, wait for elixir, drag it to the spot
 *   vision thread: reads the hand + elixir from the screen ~6x per second
 */
public final class ControlService extends Service implements VoiceEngine.Listener {
    public static final String ACTION_STOP = "stop", EXTRA_CODE = "code", EXTRA_DATA = "data";
    public interface Ui {
        void onLog(String line);

        void onState(String[] hand, float elixir, boolean running);
    }

    static volatile ControlService inst;
    static volatile Ui ui;
    private static final Handler MAIN = new Handler(Looper.getMainLooper());

    private Cards cards;
    private CommandParser parser;
    private Vision vision;
    private ScreenGrabber grab;
    private VoiceEngine voice;
    private Model model;
    private SharedPreferences prefs;
    private final LinkedBlockingQueue<Job> jobs = new LinkedBlockingQueue<>();
    private final AtomicInteger gen = new AtomicInteger();
    private volatile boolean running;
    volatile String[] hand = new String[4];
    volatile float elixir;
    volatile long visionT;
    private volatile long deployT;
    private CommandParser.Action lastPlay;
    private final List<Long> lats = new ArrayList<>();
    private Thread visionThread, execThread, aiThread;
    // AI mode: plays the battle by itself (Training Camp / friendly battles only)
    volatile boolean aiOn;
    private Units.Arena arena;
    private volatile Units units;
    private BattleAI ai;
    private final Object touchLock = new Object();             // one drag at a time (AI and voice share the finger)
    private int aiMoves;
    private long aiDbgT;
    // AI mode starts a Training Camp match by itself (☰ -> Training Camp -> OK), one match per request
    volatile boolean wantMatch;
    private UiCheck uiCheck;
    private long autoT;
    private int autoSteps;
    public static final String EXTRA_MATCH = "match";

    static final class Job {
        final CommandParser.Action a;
        final long t0;
        final int gen;

        Job(CommandParser.Action a, long t0, int gen) { this.a = a; this.t0 = t0; this.gen = gen; }
    }

    // ---------- helpers for the UI ----------
    public static void uiLog(String s) {
        android.util.Log.i("CRVoice", s);
        String line = String.format(Locale.US, "%tT  %s", System.currentTimeMillis(), s);
        MAIN.post(() -> { Ui u = ui; if (u != null) u.onLog(line); });
    }

    private void uiState() {
        String[] h = hand.clone();
        float e = elixir;
        boolean r = running;
        MAIN.post(() -> { Ui u = ui; if (u != null) u.onState(h, e, r); });
    }

    private static CrAccessibility acc() { return CrAccessibility.get(); }

    private void pill(String t, int kind, long ms) { CrAccessibility a = acc(); if (a != null) a.pill(t, kind, ms); }

    // ---------- lifecycle ----------
    @Override public IBinder onBind(Intent i) { return null; }

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && ACTION_STOP.equals(intent.getAction())) { stopSelf(); return START_NOT_STICKY; }
        if (running) return START_NOT_STICKY;
        prefs = getSharedPreferences("crvoice", MODE_PRIVATE);
        startInForeground();
        running = true;
        inst = this;
        int code = intent == null ? 0 : intent.getIntExtra(EXTRA_CODE, 0);
        Intent data = intent == null ? null : intent.getParcelableExtra(EXTRA_DATA);
        try {
            cards = Cards.load(this);
            parser = new CommandParser(cards);
            vision = new Vision(this);
            try { uiCheck = new UiCheck(this); } catch (Exception e) { uiLog("menu recogniser not available: " + e); }
            wantMatch = intent != null && intent.getBooleanExtra(EXTRA_MATCH, false);
            if (data != null) grab = new ScreenGrabber(this, code, data, this::captureLost);
        } catch (Exception e) {
            uiLog("start failed: " + e);
            stopSelf();
            return START_NOT_STICKY;
        }
        uiLog("deck: " + String.join(", ", vision.deck()));
        arena = new Units.Arena(vision.lb, vision.rb, vision.king, vision.lt, vision.rt);
        ai = new BattleAI(cards, arena);
        aiOn = prefs.getBoolean("ai", false);
        if (aiOn) uiLog("🤖 AI mode is ON - it plays by itself in a battle (Training Camp / friendly only)");
        visionThread = new Thread(this::visionLoop, "vision");
        visionThread.start();
        execThread = new Thread(this::execLoop, "exec");
        execThread.start();
        aiThread = new Thread(this::aiLoop, "ai");
        aiThread.start();
        new Thread(this::startVoice, "voice-init").start();
        return START_NOT_STICKY;
    }

    private void startInForeground() {
        NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
        nm.createNotificationChannel(new NotificationChannel("ctl", "Voice controller", NotificationManager.IMPORTANCE_LOW));
        PendingIntent stop = PendingIntent.getService(this, 1, new Intent(this, ControlService.class).setAction(ACTION_STOP),
                PendingIntent.FLAG_IMMUTABLE);
        PendingIntent open = PendingIntent.getActivity(this, 2, new Intent(this, MainActivity.class), PendingIntent.FLAG_IMMUTABLE);
        Notification n = new Notification.Builder(this, "ctl")
                .setSmallIcon(R.drawable.ic_bolt)
                .setContentTitle("CR Voice is listening")
                .setContentText("Say a card + a place, e.g. \"musketeer behind the king\"")
                .setContentIntent(open)
                .addAction(new Notification.Action.Builder(null, "Stop", stop).build())
                .setOngoing(true)
                .build();
        if (Build.VERSION.SDK_INT >= 30)
            startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE | ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION);
        else if (Build.VERSION.SDK_INT == 29) startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION);
        else startForeground(1, n);
    }

    @Override public void onDestroy() {
        running = false;
        inst = null;
        gen.incrementAndGet();
        if (voice != null) voice.shutdown();
        if (execThread != null) execThread.interrupt();
        if (aiThread != null) aiThread.interrupt();
        if (grab != null) grab.stop();
        if (model != null) try { model.close(); } catch (Exception ignored) { }
        uiLog("stopped");
        uiState();
        super.onDestroy();
    }

    // ---------- voice ----------
    private void startVoice() {
        try {
            LibVosk.setLogLevel(LogLevel.WARNINGS);
            File dir = unpackModel();
            uiLog("loading offline speech model…");
            model = new Model(dir.getAbsolutePath());
            File dbg = new File(getFilesDir(), "dump_on");          // debug switch: save what the mic hears
            VoiceEngine.useNoiseSuppressor = !new File(getFilesDir(), "ns_off").exists();
            voice = new VoiceEngine(model, grammar(), this, dbg.exists() ? new File(getFilesDir(), "mic.pcm") : null);
            voice.start();
            uiLog("listening - say e.g. \"giant right bridge\"");
            pill("CR Voice listening · say a card + a place", GlowView.LISTEN, 2500);
            CrAccessibility a = acc();
            if (a != null) a.flash(GlowView.LISTEN);
        } catch (Throwable e) {
            uiLog("speech model failed: " + e);
        }
    }

    /** Vosk needs real files: copy assets/model to app storage once. */
    private File unpackModel() throws Exception {
        File dir = new File(getFilesDir(), "model");
        String ver = Cards.readAsset(this, "model/version").trim();
        File mark = new File(dir, "version");
        if (mark.exists() && new String(java.nio.file.Files.readAllBytes(mark.toPath())).trim().equals(ver)) return dir;
        uiLog("unpacking speech model (first start only)…");
        copyAssets(getAssets(), "model", dir);
        return dir;
    }

    private static void copyAssets(AssetManager am, String path, File out) throws Exception {
        String[] list = am.list(path);
        if (list == null || list.length == 0) {
            out.getParentFile().mkdirs();
            try (InputStream in = am.open(path); OutputStream o = new FileOutputStream(out)) {
                byte[] b = new byte[65536];
                for (int n; (n = in.read(b)) > 0; ) o.write(b, 0, n);
            }
            return;
        }
        out.mkdirs();
        for (String f : list) copyAssets(am, path + "/" + f, new File(out, f));
    }

    /** Grammar: words of the 8 deck cards + places + fillers that the model knows, plus [unk] for anything else. */
    private String grammar() throws Exception {
        Set<String> known = new HashSet<>();
        JSONArray v = new JSONArray(Cards.readAsset(this, "vocab.json"));
        for (int i = 0; i < v.length(); i++) known.add(v.getString(i));
        Set<String> w = new HashSet<>(cards.deckWords(vision.deck()));
        w.addAll(CommandParser.FILLER);
        w.addAll(CommandParser.POS_WORDS);
        w.addAll(CommandParser.COMMON_WORDS);
        JSONArray g = new JSONArray();
        for (String x : w) if (known.contains(x)) g.put(x);
        g.put("[unk]");
        return g.toString();
    }

    @Override public void onPartial(String text) { pill("🎤 " + text + "…", GlowView.LISTEN, 1800); }

    @Override public void onLevel(float level, boolean v) { CrAccessibility a = acc(); if (a != null) a.level(level, v); }

    @Override public boolean isComplete(String text) { return parser.complete(text, vision.deck(), true); }

    @Override public void onVoiceError(String msg) { uiLog("microphone/speech error: " + msg); }

    @Override public void onFinal(String text, long tEnd) {
        // voice must be a full command (card + place, a slot, or cancel/repeat): a lone card word from music or chatter is ignored
        String lc = " " + text.toLowerCase(Locale.ROOT) + " ";
        boolean loneRepeat = !lc.contains(" same ") && !lc.contains(" repeat ") && lc.contains(" again ");
        if (!parser.complete(text, vision.deck()) || loneRepeat) {
            uiLog("ignored (not a full command): \"" + text + "\"");
            pill("“" + text + "” - say a card + a place", GlowView.LISTEN, 1200);
            return;
        }
        submit(text, tEnd);
    }

    /** Voice or typed command. */
    public void submit(String text, long t0) {
        long a = System.nanoTime();
        List<CommandParser.Action> acts = parser.parse(text, vision.deck());
        double ms = (System.nanoTime() - a) / 1e6;
        String desc = CommandParser.describe(acts);
        uiLog(String.format(Locale.US, "heard \"%s\" → %s  (%.1f ms)", text, desc, ms));
        if (acts.isEmpty()) {
            pill("“" + text + "” - not understood", GlowView.ERR, 2200);
            CrAccessibility c = acc();
            if (c != null) c.flash(GlowView.ERR);
            return;
        }
        pill("“" + text + "”  →  " + desc, GlowView.LISTEN, 2500);
        int g = gen.incrementAndGet();          // a new command replaces one still waiting
        for (CommandParser.Action x : acts) jobs.add(new Job(x, t0, g));
    }

    // ---------- vision ----------
    private void visionLoop() {
        while (running) {
            long t = SystemClock.uptimeMillis();
            if (grab != null && !grab.stopped) {
                Vision.Frame f = grab.grab();
                if (f != null) {
                    hand = vision.readHand(f);
                    elixir = vision.readElixir(f);
                    // troops on the arena (AI mode); not while our own drag shows the red "no drop" zone
                    if (aiOn && arena != null && SystemClock.uptimeMillis() - deployT > 550) units = Units.detect(f, arena);
                    visionT = f.t;                        // when the frame was captured: a dead capture is not "fresh"
                    uiState();
                }
            }
            long sleep = 160 - (SystemClock.uptimeMillis() - t);
            if (sleep > 0) try { Thread.sleep(sleep); } catch (InterruptedException e) { return; }
        }
    }

    public Vision.Frame frame() { return grab == null ? null : grab.grab(); }

    public Vision vision() { return vision; }

    boolean inBattle() {
        for (String h : hand) if (h != null) return true;
        return elixir > 0;
    }

    // ---------- executor ----------
    private void status(Job j, String label, String s) { uiLog(label + "  " + s); }

    private void execLoop() {
        while (running) {
            Job j;
            try { j = jobs.take(); } catch (InterruptedException e) { return; }
            try { run(j); } catch (InterruptedException e) { return; } catch (Exception e) { uiLog("error: " + e); }
        }
    }

    private boolean waitFor(java.util.function.BooleanSupplier ok, long ms, Job j) throws InterruptedException {
        long end = SystemClock.uptimeMillis() + ms;
        while (!ok.getAsBoolean()) {
            if (SystemClock.uptimeMillis() > end || j.gen != gen.get() || !running) return false;
            Thread.sleep(40);
        }
        return true;
    }

    private void fail(String label, String why) {
        uiLog(label + "  not played - " + why);
        pill("✗ " + label + " - " + why, GlowView.ERR, 2600);
        CrAccessibility c = acc();
        if (c != null) c.flash(GlowView.ERR);
    }

    private void run(Job j) throws InterruptedException {
        CommandParser.Action a = j.a;
        if (j.gen != gen.get()) { uiLog("skipped (replaced by a newer command)"); return; }
        if (a.kind.equals("cancel")) { jobs.clear(); uiLog("cancelled"); pill("cancelled", GlowView.WAIT, 1200); return; }
        if (a.kind.equals("repeat")) { if (lastPlay == null) return; a = lastPlay.copy(); }
        if (a.kind.equals("cycle")) {
            String best = null;
            for (String h : hand) if (h != null && (best == null || cards.cost(h) < cards.cost(best))) best = h;
            if (best == null) { fail("cycle", "no cards seen"); return; }
            a = new CommandParser.Action(best, null, "behind king");
        }
        String label = (a.card != null ? a.card : "card " + (a.slot + 1)) + " → " + a.pos;
        CrAccessibility acc = acc();
        if (acc == null) { fail(label, "turn on CR Voice in Accessibility settings"); return; }
        if (!waitFor(acc::gameInFront, 3000, j)) { fail(label, "Clash Royale is not on screen (" + acc.fgPkg + ")"); return; }
        if (grab == null) { fail(label, "screen capture is off - press START again"); return; }
        final long after = deployT + 280;          // the hand must be re-read after the last deploy
        if (!waitFor(() -> visionT > after, 1500, j)) { fail(label, "screen not updating"); return; }
        if (!inBattle()) {
            pill(label + " - waiting for a battle", GlowView.WAIT, 2000);
            if (!waitFor(this::inBattle, 4000, j)) { fail(label, "no battle on screen"); return; }
        }
        // which slot
        int slot = -1;
        String card = a.card;
        if (a.slot != null) { slot = a.slot; card = hand[slot]; }
        else {
            final String want = a.card;
            for (int i = 0; i < 4; i++) if (want.equals(hand[i])) slot = i;
            if (slot < 0) { fail(label, "not in hand (say \"card 1-4\")"); return; }
        }
        // elixir
        int cost = card == null ? 0 : cards.cost(card);
        if (prefs.getBoolean("wait", true) && elixir + 0.15f < cost) {
            acc.mode(GlowView.WAIT, 20000);
            pill(String.format(Locale.US, "⏳ %s - elixir %.0f/%d", label, Math.floor(elixir), cost), GlowView.WAIT, 20000);
            boolean ok = waitFor(() -> elixir + 0.15f >= cost, 20000, j);
            acc.mode(GlowView.LISTEN, 0);
            acc.pill("", GlowView.LISTEN, 0);
            if (!ok) { if (j.gen == gen.get()) fail(label, "not enough elixir"); else uiLog(label + "  skipped (newer command)"); return; }
            final String c2 = card;
            final int s2 = slot;
            if (a.card != null && !c2.equals(hand[s2])) {                      // the card moved while waiting
                slot = -1;
                for (int i = 0; i < 4; i++) if (c2.equals(hand[i])) slot = i;
                if (slot < 0) { fail(label, "card left the hand"); return; }
            }
        }
        // touch
        int[] scr = acc.screenSize();
        float[] tgt = vision.point(a.pos, card != null && cards.canGoAnywhere(card));
        float sx = vision.slots[slot][0] * scr[0], sy = vision.slots[slot][1] * scr[1];
        float tx = tgt[0] * scr[0], ty = tgt[1] * scr[1];
        boolean ok;
        synchronized (touchLock) {
            ok = acc.deploy(sx, sy, tx, ty, prefs.getBoolean("drag", true));
            deployT = SystemClock.uptimeMillis();
        }
        long ms = deployT - j.t0;
        if (!ok) { fail(label, "the touch was cancelled"); return; }
        lastPlay = a;
        lats.add(ms);
        long sum = 0, best = Long.MAX_VALUE;
        for (long x : lats) { sum += x; best = Math.min(best, x); }
        uiLog(String.format(Locale.US, "DEPLOYED %s  slot %d  %d ms  (avg %d, best %d, n=%d)", label, slot + 1, ms, sum / lats.size(), best, lats.size()));
        acc.flash(GlowView.DONE);
        acc.ring(tx, ty);
        pill(String.format(Locale.US, "✓ %s · %d ms", label.toUpperCase(Locale.US), ms), GlowView.DONE, 2200);
    }

    // ---------- AI mode ----------
    /** Turn AI mode on / off (MainActivity switch, adb test hook). Saved, so it survives a restart. */
    static void setAi(Context c, boolean on) {
        c.getSharedPreferences("crvoice", MODE_PRIVATE).edit().putBoolean("ai", on).apply();
        ControlService s = inst;
        if (s == null) return;
        s.aiOn = on;
        s.wantMatch = on;                                          // switching AI on = "go and play a match"
        s.autoSteps = 0;
        uiLog(on ? "🤖 AI mode ON - it plays by itself during a battle (Training Camp / friendly only)" : "🤖 AI mode OFF");
        s.pill(on ? "🤖 AI mode ON - I'll play the battle" : "🤖 AI mode OFF", on ? GlowView.DONE : GlowView.WAIT, 2500);
    }

    /**
     * Every ~200 ms while AI mode is on and a battle is on screen: perceive (hand, elixir, troops) -> decide -> drag.
     * It never taps outside the arena and the card bar, never touches menus, and stops by itself when the battle ends.
     */
    private void aiLoop() {
        boolean wasInBattle = false;
        long noBattleSince = 0;
        while (running) {
            try { Thread.sleep(200); } catch (InterruptedException e) { return; }
            if (!aiOn || ai == null) { wasInBattle = false; continue; }
            CrAccessibility acc = acc();
            if (acc == null || !acc.gameInFront() || grab == null || grab.stopped) continue;
            long now = SystemClock.uptimeMillis();
            boolean battle = inBattle() && now - visionT < 1000;
            if (!battle && wantMatch) autoStartMatch(acc, now);
            if (!battle) {
                if (wasInBattle && noBattleSince == 0) noBattleSince = now;
                if (wasInBattle && now - noBattleSince > 3000) {
                    uiLog(String.format(Locale.US, "🤖 battle over - AI played %d cards; it waits for the next battle (it never starts one)", aiMoves));
                    pill("🤖 battle over · " + aiMoves + " cards played", GlowView.DONE, 4000);
                    wasInBattle = false;
                    aiMoves = 0;
                }
                continue;
            }
            if (!wasInBattle) {
                wasInBattle = true;
                wantMatch = false;
                autoSteps = 0;
                ai = new BattleAI(cards, arena);                     // fresh memory for every battle
                uiLog("🤖 battle found - AI is playing");
                pill("🤖 AI is playing", GlowView.DONE, 2000);
            }
            noBattleSince = 0;
            if (now - aiDbgT > 2000) {                              // what the AI sees (logcat, for tuning)
                aiDbgT = now;
                android.util.Log.d("CRVoice", String.format(Locale.US, "ai sees %s | hand %s | elixir %.1f", units,
                        java.util.Arrays.toString(hand), elixir));
            }
            if (visionT < deployT + 300) continue;                  // hand not re-read since the last card
            BattleAI.Move m = ai.decide(hand.clone(), elixir, units, now);
            if (m == null) continue;
            String card = hand[m.slot];
            if (card != null && !card.equals(m.card)) continue;      // hand changed meanwhile (null = greyed card the AI remembers)
            int[] scr = acc.screenSize();
            float sx = vision.slots[m.slot][0] * scr[0], sy = vision.slots[m.slot][1] * scr[1];
            float tx = m.x * scr[0], ty = m.y * scr[1];
            boolean ok;
            synchronized (touchLock) {
                ok = acc.deploy(sx, sy, tx, ty, prefs.getBoolean("drag", true));
                deployT = SystemClock.uptimeMillis();
            }
            Units u = units;
            if (!ok) { uiLog("🤖 the touch was cancelled: " + m); continue; }
            aiMoves++;
            uiLog(String.format(Locale.US, "🤖 AI %s  | elixir %.1f | sees %d enemy, %d own", m, elixir,
                    u == null ? 0 : u.enemy.size(), u == null ? 0 : u.mine.size()));
            acc.flash(GlowView.DONE);
            acc.ring(tx, ty);
            pill("🤖 " + m.why, GlowView.DONE, 2000);
        }
    }

    /**
     * Start a Training Camp match: ☰ -> Training Camp -> OK. It only taps when the screen is recognised exactly
     * (UiCheck); on any other screen (battle, results, popups, the ranked Battle screen) it does nothing and waits.
     */
    private void autoStartMatch(CrAccessibility acc, long now) {
        if (uiCheck == null || now - autoT < 1800) return;
        Vision.Frame f = grab.grab();
        if (f == null || now - f.t > 1500) return;
        UiCheck.Screen s = uiCheck.detect(f);
        float[] tap = s == UiCheck.Screen.MAIN_MENU ? UiCheck.TAP_MENU : s == UiCheck.Screen.MENU_OPEN ? UiCheck.TAP_TRAINING
                : s == UiCheck.Screen.TRAINING_DIALOG ? UiCheck.TAP_OK : null;
        if (tap == null) return;
        autoT = now;
        if (++autoSteps > 12) {
            wantMatch = false;
            uiLog("🤖 could not start Training Camp by itself - start it yourself (☰ → Training Camp → OK), the AI then plays");
            pill("🤖 start Training Camp yourself - I'll play it", GlowView.WAIT, 4000);
            return;
        }
        String what = s == UiCheck.Screen.MAIN_MENU ? "opening the ☰ menu" : s == UiCheck.Screen.MENU_OPEN ? "choosing Training Camp" : "OK - starting the training match";
        int[] scr = acc.screenSize();
        boolean ok;
        synchronized (touchLock) { ok = acc.tapAt(tap[0] * scr[0], tap[1] * scr[1]); }
        uiLog("🤖 Training Camp: " + what + (ok ? "" : " (tap cancelled)"));
        pill("🤖 " + what, GlowView.LISTEN, 1500);
    }

    /** Android stopped screen sharing (phone locked, or ended from the status bar): ask for it again right away. */
    private void captureLost() {
        uiLog("screen capture stopped");
        if (!aiOn) return;
        uiLog("🤖 screen sharing ended (phone locked?) - opening CR Voice: tap \"Share screen\" and the AI carries on");
        pill("🤖 screen sharing ended - tap Share screen to continue", GlowView.ERR, 5000);
        try {
            startActivity(new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    .putExtra(MainActivity.EXTRA_RECAPTURE, true));
        } catch (Exception e) { uiLog("open CR Voice and press START to continue"); }
    }

    boolean captureAlive() { return grab != null && !grab.stopped; }

    /** Learn the 4 cards in hand right now under the given names (empty = skip). */
    public String learn(String[] names) {
        Vision.Frame f = frame();
        if (f == null) return "no screen capture - press START first";
        StringBuilder b = new StringBuilder();
        try {
            for (int i = 0; i < 4; i++) {
                String n = names[i] == null ? "" : names[i].trim().toLowerCase(Locale.US);
                if (n.isEmpty()) continue;
                if (!cards.map.containsKey(n)) { b.append("unknown card: ").append(n).append("; "); continue; }
                vision.learn(this, f, i, n);
                b.append("slot ").append(i + 1).append(" = ").append(n).append("; ");
            }
            if (voice != null) voice.setGrammar(grammar());
        } catch (Exception e) { return "learn failed: " + e; }
        return b.length() == 0 ? "nothing to learn" : b + "deck: " + String.join(", ", vision.deck());
    }

    static void start(Context c, int code, Intent data) { start(c, code, data, false); }

    static void start(Context c, int code, Intent data, boolean match) {
        Intent i = new Intent(c, ControlService.class).putExtra(EXTRA_CODE, code).putExtra(EXTRA_DATA, data)
                .putExtra(EXTRA_MATCH, match);
        c.startForegroundService(i);
    }
}
