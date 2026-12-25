# Freefall Helper speech worker: Windows' built-in offline recognizer (System.Speech).
# Reads "listen" lines on stdin. While listening prints "LEVEL <0-100>" and "PART <words so far>",
# then "TEXT <words>", "NONE" or "ERR <reason>". Events are handled in C#: PowerShell 5.1
# crashes when the engine raises events on its own threads.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Speech
Add-Type -ReferencedAssemblies System.Speech -TypeDefinition @'
using System;
using System.Speech.Recognition;
public static class FFSpeech {
    static SpeechRecognitionEngine r;
    static readonly object L = new object();
    static DateTime last = DateTime.MinValue;
    public static void Say(string s) { lock (L) { Console.Out.WriteLine(s); Console.Out.Flush(); } }
    public static void Init() {
        r = new SpeechRecognitionEngine();
        r.SetInputToDefaultAudioDevice();
        r.LoadGrammar(new DictationGrammar());
        r.InitialSilenceTimeout = TimeSpan.FromSeconds(8);
        r.EndSilenceTimeout = TimeSpan.FromSeconds(0.9);
        r.EndSilenceTimeoutAmbiguous = TimeSpan.FromSeconds(1.2);
        r.SpeechHypothesized += (s, e) => Say("PART " + e.Result.Text);
        r.AudioLevelUpdated += (s, e) => {
            DateTime n = DateTime.UtcNow;
            if ((n - last).TotalMilliseconds >= 50) { last = n; Say("LEVEL " + e.AudioLevel); }
        };
    }
    public static void Listen() {
        try {
            RecognitionResult res = r.Recognize(TimeSpan.FromSeconds(25));
            Say(res != null && !String.IsNullOrEmpty(res.Text) ? "TEXT " + res.Text : "NONE");
        } catch (Exception ex) { Say("ERR " + ex.Message); }
    }
}
'@
try { [FFSpeech]::Init() } catch { [FFSpeech]::Say("ERR " + $_.Exception.InnerException.Message); exit 1 }
[FFSpeech]::Say("READY")
while ($null -ne ($line = [Console]::In.ReadLine())) {
    if ($line -eq 'listen') { [FFSpeech]::Listen() }
}
