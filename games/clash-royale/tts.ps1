param([string]$Text, [string]$OutFile = "")
# Text-to-speech helper for testing: speaks out loud, or writes a 16 kHz WAV when -OutFile is given.
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.Rate = 0
$s.Volume = 100
if ($OutFile) {
    $fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
    $s.SetOutputToWaveFile($OutFile, $fmt)
}
$s.Speak($Text)
$s.Dispose()
