param([string]$GrammarFile, [string]$WavFile = "")
# Offline Windows speech recognizer with a strict Clash Royale command grammar.
# Prints  HYP|partial text   and   FINAL|text|confidence   lines to stdout.
# Input: default mic (no 2nd arg) | "PCM" = raw 16 kHz mono int16 stream on stdin | WAV path / "STDIN" = files
Add-Type -AssemblyName System.Speech
$src = @"
using System;
using System.IO;
using System.Threading;
using System.Speech.Recognition;
using System.Speech.AudioFormat;

// The recognizer insists on a seekable stream; a live pipe is not. This wrapper pretends to be one.
public class LiveStream : Stream {
    Stream src; long pos;
    public LiveStream(Stream s) { src = s; }
    public override bool CanRead { get { return true; } }
    public override bool CanSeek { get { return true; } }
    public override bool CanWrite { get { return false; } }
    public override long Length { get { return -1L; } }
    public override long Position { get { return pos; } set { } }
    public override long Seek(long o, SeekOrigin so) { return pos; }
    public override void SetLength(long v) { }
    public override void Flush() { }
    public override void Write(byte[] b, int o, int c) { throw new NotSupportedException(); }
    public override int Read(byte[] b, int o, int c) {
        // always hand back the full request (a short read makes the recognizer stop reading)
        int n = 0;
        while (n < c) {
            int k = src.Read(b, o + n, c - n);   // blocks until audio arrives; 0 = Python side closed
            if (k <= 0) break;
            n += k;
        }
        pos += n;
        return n;
    }
}

public static class CrListener {
    public static SpeechRecognitionEngine Keep;
    static string[] Get(string[] lines, string key) {
        foreach (var l in lines) if (l.StartsWith(key + "\t")) return l.Substring(key.Length + 1).Split('|');
        return new string[0];
    }
    public static void Run(string path, string wav) {
        var lines = File.ReadAllLines(path);
        var eng = new SpeechRecognitionEngine(new System.Globalization.CultureInfo("en-US"));
        var cul = eng.RecognizerInfo.Culture;

        var cmd = new GrammarBuilder(); cmd.Culture = cul;
        cmd.Append(new GrammarBuilder(new Choices(Get(lines, "VERB"))), 0, 1);
        cmd.Append(new GrammarBuilder(new Choices("the", "a", "my")), 0, 1);   // "drop THE giant ..."
        cmd.Append(new Choices(Get(lines, "CARD")));
        cmd.Append(new GrammarBuilder(new Choices(Get(lines, "PREP"))), 0, 1);
        cmd.Append(new GrammarBuilder(new Choices(Get(lines, "POS"))), 0, 1);

        var tail = new GrammarBuilder(new Choices("then", "and", "and then", "next")); tail.Culture = cul;
        tail.Append(cmd);
        var utt = new GrammarBuilder(cmd, 1, 1); utt.Culture = cul;
        utt.Append(tail, 0, 2);
        var special = new GrammarBuilder(new Choices(Get(lines, "SPECIAL"))); special.Culture = cul;
        var root = new GrammarBuilder(new Choices(utt, special)); root.Culture = cul;

        eng.LoadGrammar(new Grammar(root));
        eng.EndSilenceTimeout = TimeSpan.FromMilliseconds(180);
        eng.EndSilenceTimeoutAmbiguous = TimeSpan.FromMilliseconds(300);
        if (wav != "" && wav != "PCM") {  // audio-file mode: "STDIN" = keep reading WAV paths from stdin
            Console.WriteLine("READY|"); Console.Out.Flush();
            string p = wav;
            while (p != null) {
                if (p != "STDIN" && p.Trim() != "") {
                    eng.SetInputToWaveFile(p.Trim());
                    var sw = System.Diagnostics.Stopwatch.StartNew();
                    var r = eng.Recognize();
                    Console.WriteLine(r == null ? "NONE|" : "FINAL|" + r.Text + "|" + r.Confidence.ToString("0.00", System.Globalization.CultureInfo.InvariantCulture) + "|" + sw.ElapsedMilliseconds + "ms");
                    Console.Out.Flush();
                    if (wav != "STDIN") return;
                }
                p = Console.In.ReadLine();
            }
            return;
        }
        var inv = System.Globalization.CultureInfo.InvariantCulture;
        var lastLvl = DateTime.MinValue; int peak = 0;
        eng.SpeechDetected += (s, e) => { Console.WriteLine("START|"); Console.Out.Flush(); };
        eng.SpeechHypothesized += (s, e) => { Console.WriteLine("HYP|" + e.Result.Text + "|" + e.Result.Confidence.ToString("0.00", inv)); Console.Out.Flush(); };
        eng.SpeechRecognized += (s, e) => {
            Console.WriteLine("FINAL|" + e.Result.Text + "|" + e.Result.Confidence.ToString("0.00", inv));
            Console.Out.Flush();
        };
        eng.SpeechRecognitionRejected += (s, e) => {
            string t = (e.Result != null && e.Result.Text != null) ? e.Result.Text : "";
            float c = e.Result != null ? e.Result.Confidence : 0f;
            Console.WriteLine("REJECT|" + t + "|" + c.ToString("0.00", inv)); Console.Out.Flush();
        };
        eng.AudioSignalProblemOccurred += (s, e) => { Console.WriteLine("PROBLEM|" + e.AudioSignalProblem); Console.Out.Flush(); };
        eng.AudioLevelUpdated += (s, e) => {
            if (e.AudioLevel > peak) peak = e.AudioLevel;
            if ((DateTime.Now - lastLvl).TotalMilliseconds > 200) {
                lastLvl = DateTime.Now; Console.WriteLine("LEVEL|" + peak); Console.Out.Flush(); peak = 0;
            }
        };
        if (wav == "PCM")   // cleaned audio (AI noise filter in Python) streamed as raw 16 kHz 16-bit mono on stdin
            eng.SetInputToAudioStream(new LiveStream(Console.OpenStandardInput()),
                new SpeechAudioFormatInfo(16000, AudioBitsPerSample.Sixteen, AudioChannel.Mono));
        else
            eng.SetInputToDefaultAudioDevice();
        eng.RecognizeAsync(RecognizeMode.Multiple);
        Keep = eng;   // keep a live reference: otherwise the GC can collect the engine and recognition silently stops
        Console.WriteLine("READY|"); Console.Out.Flush();
        Thread.Sleep(Timeout.Infinite);
        GC.KeepAlive(eng);
    }
}
"@
Add-Type -TypeDefinition $src -ReferencedAssemblies System.Speech
[CrListener]::Run($GrammarFile, $WavFile)
