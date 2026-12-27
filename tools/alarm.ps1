# tools/alarm.ps1 - rings on the laptop when a Jarvis reminder is due.
# Run by a Windows Scheduled Task (see tools/alarm.py) that can wake the laptop
# from sleep. The reminder text is read from a file, never from the command
# line, so nothing in it can be executed.
param(
    [Parameter(Mandatory = $true)][int]$Id,
    [switch]$SelfTest
)
$dir  = Join-Path (Split-Path -Parent $PSScriptRoot) 'data\alarms'
$file = Join-Path $dir "$Id.txt"
if (-not (Test-Path $file)) { exit 0 }
$text = (Get-Content -Raw -Encoding UTF8 $file).Trim()

# Written first so the server will not deliver the same reminder a second time.
New-Item -ItemType File -Force -Path (Join-Path $dir "$Id.rung") | Out-Null
if ($SelfTest) { exit 0 }

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Speech

# Beep for up to two minutes in the background while the message box is open.
$beeper = Start-Job -ScriptBlock {
    for ($i = 0; $i -lt 120; $i++) { [console]::Beep(1000, 400); Start-Sleep -Milliseconds 600 }
}
try {
    $voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
    $voice.SpeakAsync("Reminder, sir. $text") | Out-Null
    $owner = New-Object System.Windows.Forms.Form -Property @{ TopMost = $true }
    [System.Windows.Forms.MessageBox]::Show($owner, $text, 'Jarvis reminder') | Out-Null
} finally {
    Stop-Job $beeper -ErrorAction SilentlyContinue
    Remove-Job $beeper -Force -ErrorAction SilentlyContinue
}
