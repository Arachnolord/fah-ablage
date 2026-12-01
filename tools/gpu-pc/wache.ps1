# ============================================================================
# Erdacht und programmiert von Fabian Hammer.
# (c) 2026 Fabian Hammer - Alle Rechte vorbehalten. Geistiges Eigentum.
# ============================================================================
# FAH-Ablage – Spielschutz für das Einordnen über den GPU-PC (seit 2.3; Spiel-Signale und Protokoll seit 2.3.1).
#
# Kleiner Dienst neben dem KI-Dienst: Das NAS fragt vor dem Einordnen GET /frei und bekommt
#   {"frei": true|false, "grund": "<Stichwörter, durch Komma>", "auslastung": <% ohne den eigenen KI-Dienst>,
#    "frei_mib": <freier Grafikspeicher>, "gesamt": <% der ganzen Karte>, "eigen": <% des KI-Dienstes>,
#    "stream": <laufende Stream-Sitzungen>, "steam": <App-Nummer des laufenden Steam-Spiels oder 0>,
#    "programm": "<fremdes Programm mit der meisten Grafiklast>", "programm_last": <% dieses Programms>}
# „belegt“, sobald EINES zutrifft (grund):
#   stream     – eine Stream-Sitzung läuft (Apollo/Moonlight zum Fernseher; Encoder-Sitzungen der Karte > 0)
#   steam      – Steam meldet ein laufendes Spiel (RunningAppID; nur solange steam.exe läuft)
#   programm   – ein fremdes Programm nutzt die Grafikkarte zu mindestens -ProgrammGrenze % – so zählen auch leichte
#                Spiele, die die Karte kaum auslasten (dwm, Sperrbildschirm, Bildschirmschoner und der eigene
#                KI-Dienst zählen nicht)
#   auslastung – die Karte ist ohne den eigenen KI-Dienst zu mindestens -Grenze % ausgelastet (z. B. FAH-Musik)
#   speicher   – weniger als -MinFreiMiB Grafikspeicher frei
# Sonst ordnet das NAS selbst ein. Fragen an die KI sind davon nicht betroffen.
# Derselbe Schlüssel wie beim KI-Dienst; erreichbar nur vom NAS (Firewall-Regel aus einrichten.ps1).
# Protokoll wache.log im selben Ordner (nur Zahlen und Programmnamen, nie Inhalte): je Anfrage eine Zeile und ohne
# Anfrage alle -TaktSek Sekunden eine – so lässt sich später nachsehen, was beim Spielen gemessen wurde.
# Ab 1 MB wird es nach wache.log.1 gedreht (zusammen höchstens ~2 MB, gut eine Woche).
# Gestartet von der Aufgabe „\FAH\FAH-Ablage KI Wache“ (einrichten.ps1).
param(
  [int]$Port = 8094,
  [string]$Schluessel = (Join-Path $PSScriptRoot "schluessel.txt"),
  [int]$Grenze = 25,
  [int]$MinFreiMiB = 3000,
  [int]$ProgrammGrenze = 10,
  [int]$TaktSek = 60,
  [string]$Protokoll = (Join-Path $PSScriptRoot "wache.log")
)
$ErrorActionPreference = "Stop"
$smi = (Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue).Source
if (-not $smi) { $smi = Join-Path $env:SystemRoot "System32\nvidia-smi.exe" }
$erwartet = "Bearer " + (Get-Content -Raw $Schluessel).Trim()
# Programme, die nie als Spiel zählen: Fensterverwaltung, Sperrbildschirm, Bildschirmschoner, der eigene KI-Dienst
$Ausnahmen = '^(dwm|llama-server|LogonUI|LockApp|Idle|System)$|\.scr$|^(Mystify|Bubbles|Ribbons|ssText3d|PhotoScreensaver|scrnsave)$'

function Zahl([string]$s) {
  $n = 0
  if ([int]::TryParse(($s -replace '[^\d-]', ''), [ref]$n)) { return $n }
  return 0          # z. B. „[N/A]“
}

function Programme {
  # Last je Prozess auf den Rechen-Engines der Karte (unter Windows rechnet auch CUDA dort)
  $last = @{}
  foreach ($e in @(Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine -ErrorAction Stop)) {
    $u = [int]$e.UtilizationPercentage
    if ($u -le 0) { continue }
    if ($e.Name -notmatch '^pid_(\d+)_.*engtype_(3D|Compute|Cuda|Graphics)') { continue }
    $p = [int]$Matches[1]
    $last[$p] = [Math]::Min(100, [int]$last[$p] + $u)
  }
  $namen = @{}
  foreach ($pr in @(Get-Process -ErrorAction SilentlyContinue)) { $namen[$pr.Id] = $pr.ProcessName }
  $eigen = 0; $top = ""; $topLast = 0
  foreach ($p in @($last.Keys)) {
    $n = [string]$namen[$p]
    if ($n -eq "llama-server") { $eigen += $last[$p]; continue }
    if ($n -and $n -match $Ausnahmen) { continue }
    if (-not $n) { $n = "unbekannt" }
    if ($last[$p] -gt $topLast) { $top = $n; $topLast = $last[$p] }
  }
  return @{ eigen = [Math]::Min(100, $eigen); programm = $top; last = $topLast }
}

function SteamSpiel {
  if (-not (Get-Process steam -ErrorAction SilentlyContinue)) { return 0 }     # Steam aus: alter Registry-Wert zählt nicht
  foreach ($k in @(Get-ChildItem Registry::HKEY_USERS -ErrorAction SilentlyContinue)) {
    if ($k.PSChildName -notmatch '^S-1-5-21-[\d-]+$') { continue }
    $v = (Get-ItemProperty -LiteralPath ("Registry::HKEY_USERS\" + $k.PSChildName + "\Software\Valve\Steam") `
      -Name RunningAppID -ErrorAction SilentlyContinue).RunningAppID
    if ($v) { return [int]$v }
  }
  return 0
}

function Messen([int]$Proben = 3) {
  $ErrorActionPreference = "Continue"     # PS 5.1: sonst wird jede stderr-Zeile von nvidia-smi zum Abbruch
  try {
    $werte = @()
    for ($i = 0; $i -lt $Proben; $i++) {
      if ($i) { Start-Sleep -Milliseconds 300 }
      # Ohne Select-Object -First: das bricht nvidia-smi ab, und $LASTEXITCODE wird -1.
      $zeilen = @(& $smi --query-gpu=utilization.gpu,memory.used,memory.total,encoder.stats.sessionCount --format=csv,noheader,nounits 2>$null)
      if ($LASTEXITCODE -ne 0 -or $zeilen.Count -lt 1) { return $null }
      $werte += ,(@($zeilen[0] -split "," | ForEach-Object { Zahl $_ }))
    }
    $gesamt = [int][Math]::Round(($werte | ForEach-Object { $_[0] } | Measure-Object -Average).Average)
    $freiMiB = [int]($werte[-1][2] - $werte[-1][1])
    $stream = [int](($werte | ForEach-Object { $_[3] } | Measure-Object -Maximum).Maximum)
    try { $pr = Programme } catch { $pr = @{ eigen = 0; programm = ""; last = 0 } }
    $fremd = [int][Math]::Max(0, $gesamt - $pr.eigen)
    $steam = 0
    try { $steam = [int](SteamSpiel) } catch { }
    $gruende = @()
    if ($stream -gt 0) { $gruende += "stream" }
    if ($steam -ne 0) { $gruende += "steam" }
    if ($pr.last -ge $ProgrammGrenze) { $gruende += "programm" }
    if ($fremd -ge $Grenze) { $gruende += "auslastung" }
    if ($freiMiB -lt $MinFreiMiB) { $gruende += "speicher" }
    return [ordered]@{ frei = ($gruende.Count -eq 0); grund = ($gruende -join ","); auslastung = $fremd; frei_mib = $freiMiB;
      gesamt = $gesamt; eigen = [int]$pr.eigen; stream = $stream; steam = $steam;
      programm = [string]$pr.programm; programm_last = [int]$pr.last }
  } catch { return $null }
}

function Protokollieren([string]$Art, $m) {
  try {
    if ((Test-Path -LiteralPath $Protokoll) -and (Get-Item -LiteralPath $Protokoll).Length -gt 1MB) {
      Move-Item -Force -LiteralPath $Protokoll -Destination ($Protokoll + ".1")
    }
    $zeit = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    if ($m) {
      $grund = if ($m.grund) { $m.grund } else { "-" }
      $prog = if ($m.programm) { $m.programm } else { "-" }
      $z = "$zeit`t$Art`tfrei=$([int]$m.frei)`tgrund=$grund`tauslastung=$($m.auslastung)`tgesamt=$($m.gesamt)`teigen=$($m.eigen)" +
           "`tfrei_mib=$($m.frei_mib)`tstream=$($m.stream)`tsteam=$($m.steam)`tprogramm=$prog`tprogramm_last=$($m.programm_last)"
    } else { $z = "$zeit`t$Art`tfehler=nvidia-smi" }
    Add-Content -LiteralPath $Protokoll -Value $z -Encoding UTF8
  } catch { }
}

$hoerer = New-Object System.Net.HttpListener
$hoerer.Prefixes.Add("http://+:$Port/")
$hoerer.Start()
Protokollieren "start" (Messen 1)
$naechster = (Get-Date).AddSeconds($TaktSek)
while ($true) {
  $warten = $hoerer.BeginGetContext($null, $null)
  while (-not $warten.AsyncWaitHandle.WaitOne(1000)) {
    if ($TaktSek -gt 0 -and (Get-Date) -ge $naechster) {
      Protokollieren "takt" (Messen 1)
      $naechster = (Get-Date).AddSeconds($TaktSek)
    }
  }
  $k = $hoerer.EndGetContext($warten)
  try {
    $antwort = $k.Response
    if ($k.Request.Headers["Authorization"] -cne $erwartet) { $antwort.StatusCode = 401; $text = '{"fehler":"schluessel"}' }
    elseif ($k.Request.HttpMethod -ne "GET" -or $k.Request.Url.AbsolutePath -ne "/frei") { $antwort.StatusCode = 404; $text = '{}' }
    else {
      $m = Messen
      Protokollieren "anfrage" $m
      if ($m) { $text = ConvertTo-Json $m -Compress } else { $antwort.StatusCode = 503; $text = '{"fehler":"nvidia-smi"}' }
    }
    $bytes = [Text.Encoding]::UTF8.GetBytes($text)
    $antwort.ContentType = "application/json"
    $antwort.ContentLength64 = $bytes.Length
    $antwort.OutputStream.Write($bytes, 0, $bytes.Length)
  } catch { } finally { try { $k.Response.Close() } catch { } }
}
