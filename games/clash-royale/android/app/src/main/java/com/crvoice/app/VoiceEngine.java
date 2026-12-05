package com.crvoice.app;

import android.annotation.SuppressLint;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.media.audiofx.AutomaticGainControl;
import android.media.audiofx.NoiseSuppressor;
import android.os.SystemClock;

import org.json.JSONObject;
import org.vosk.Model;
import org.vosk.Recognizer;

/**
 * Offline, always-on speech: phone mic (voice-recognition source + the phone's noise suppressor)
 * -> Vosk recogniser limited to the game words (grammar) -> partial / final text.
 * A stalled partial that is already a full command fires early (no waiting for the recogniser's end-of-speech).
 */
public final class VoiceEngine extends Thread {
    public interface Listener {
        void onPartial(String text);

        void onFinal(String text, long tSpeechEnd);

        void onLevel(float level, boolean voice);

        boolean isComplete(String text);

        void onVoiceError(String msg);
    }

    static final int RATE = 16000, CHUNK = 640;      // 40 ms
    static final long STALL_MS = 450, QUIET_MS = 250;
    private final Model model;
    private final String grammar;
    private final Listener l;
    private volatile boolean running = true;
    private volatile String pendingGrammar;
    private AudioRecord ar;

    private final java.io.File dump;           // debug: raw 16 kHz PCM of what the recogniser got
    public static volatile boolean useNoiseSuppressor = true;

    public VoiceEngine(Model model, String grammarJson, Listener l, java.io.File dump) {
        super("voice");
        this.model = model; this.grammar = grammarJson; this.l = l; this.dump = dump;
    }

    public void setGrammar(String g) { pendingGrammar = g; }

    /** Drop the recogniser's [unk] (unknown sound) tokens. */
    static String clean(String s) { return s.replace("[unk]", " ").trim().replaceAll("\\s+", " "); }

    public void shutdown() { running = false; interrupt(); }

    @SuppressLint("MissingPermission")
    @Override public void run() {
        Recognizer rec = null;
        try {
            rec = new Recognizer(model, RATE, grammar);
            int min = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT);
            ar = new AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, RATE, AudioFormat.CHANNEL_IN_MONO,
                    AudioFormat.ENCODING_PCM_16BIT, Math.max(min, RATE));
            if (ar.getState() != AudioRecord.STATE_INITIALIZED) throw new IllegalStateException("microphone not available");
            if (useNoiseSuppressor && NoiseSuppressor.isAvailable()) try { NoiseSuppressor.create(ar.getAudioSessionId()).setEnabled(true); } catch (Exception ignored) { }
            if (useNoiseSuppressor && AutomaticGainControl.isAvailable()) try { AutomaticGainControl.create(ar.getAudioSessionId()).setEnabled(true); } catch (Exception ignored) { }
            ar.startRecording();
            short[] buf = new short[CHUNK];
            java.io.OutputStream dumpOut = dump == null ? null : new java.io.BufferedOutputStream(new java.io.FileOutputStream(dump));
            byte[] bb = new byte[CHUNK * 2];
            double procMs = 0;
            double noise = 120, peak = 0;
            long lastStat = 0;
            boolean voice = false;
            long lastVoice = 0, speechEnd = 0, partialT = 0;
            String lastPartial = "", earlySent = null;
            while (running) {
                String g = pendingGrammar;
                if (g != null) { pendingGrammar = null; rec.setGrammar(g); }
                int n = ar.read(buf, 0, CHUNK);
                if (n <= 0) continue;
                long now = SystemClock.uptimeMillis();
                double s = 0;
                for (int i = 0; i < n; i++) s += (double) buf[i] * buf[i];
                double rms = Math.sqrt(s / n);
                boolean loud = rms > Math.max(noise * 2.8, 260);
                if (!loud) noise += (rms - noise) * 0.04;
                if (loud) lastVoice = now;
                boolean v = now - lastVoice < 220;
                if (voice && !v) speechEnd = now;
                voice = v;
                float lvl = (float) Math.max(0, Math.min(1, (20 * Math.log10(Math.max(rms, 1) / Math.max(noise, 1))) / 26));
                l.onLevel(lvl, voice);
                peak = Math.max(peak, rms);
                if (now - lastStat > 3000) {
                    android.util.Log.d("CRVoice", String.format(java.util.Locale.US, "mic: peak %.0f  noise %.0f  voice %s  asr %.1f ms per 40 ms",
                            peak, noise, voice, procMs));
                    peak = 0;
                    lastStat = now;
                }
                if (dumpOut != null) {
                    for (int i = 0; i < n; i++) { bb[2 * i] = (byte) buf[i]; bb[2 * i + 1] = (byte) (buf[i] >> 8); }
                    dumpOut.write(bb, 0, 2 * n);
                    dumpOut.flush();
                }
                long a0 = System.nanoTime();
                boolean fin = rec.acceptWaveForm(buf, n);
                procMs += ((System.nanoTime() - a0) / 1e6 - procMs) * 0.05;

                if (fin) {
                    String raw = new JSONObject(rec.getResult()).optString("text", "").trim();
                    String t = clean(raw);
                    // mostly unknown sound (music, other talk) -> not a command
                    boolean junk = raw.split(" ").length > 2 * Math.max(1, t.isEmpty() ? 0 : t.split(" ").length);
                    if (!t.isEmpty() && !t.equals(earlySent) && !junk) l.onFinal(t, speechEnd > 0 ? speechEnd : now);
                    earlySent = null;
                    lastPartial = "";
                } else {
                    String p = clean(new JSONObject(rec.getPartialResult()).optString("partial", ""));
                    if (!p.equals(lastPartial)) {
                        lastPartial = p;
                        partialT = now;
                        if (!p.isEmpty()) android.util.Log.d("CRVoice", "partial: " + p);
                        if (!p.isEmpty()) l.onPartial(p);
                    } else if (!p.isEmpty() && !voice && now - partialT > STALL_MS && now - lastVoice > QUIET_MS && l.isComplete(p)) {
                        l.onFinal(p, speechEnd > 0 ? speechEnd : now);      // speaker stopped: act now
                        earlySent = p;
                        rec.reset();
                        lastPartial = "";
                    }
                }
            }
        } catch (Throwable e) {
            if (running) l.onVoiceError(e.getMessage() == null ? e.toString() : e.getMessage());
        } finally {
            try { if (ar != null) { ar.stop(); ar.release(); } } catch (Exception ignored) { }
            if (rec != null) rec.close();
        }
    }
}
