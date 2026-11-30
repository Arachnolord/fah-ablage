# ============================================================================
# Erdacht und programmiert von Fabian Hammer.
# (c) 2026 Fabian Hammer - Alle Rechte vorbehalten. Geistiges Eigentum.
# ============================================================================
# FAH-Ablage – Spielschutz für das Einordnen über den GPU-PC (seit 2.3).
#
# Kleiner Dienst neben dem KI-Dienst: Das NAS fragt vor dem Einordnen GET /frei und bekommt
#   {"frei": true|false, "auslastung": <% der Grafikkarte>, "frei_mib": <freier Grafikspeicher>}
# „frei“ heißt: Auslastung im Mittel von 3 Proben unter -Grenze % und mindestens -MinFreiMiB frei – also kein Spiel,
# kein anderes KI-Programm (z. B. FAH-Musik). Sonst ordnet das NAS selbst ein. Fragen an die KI sind davon nicht
# betroffen. Gemessen wird die ganze Karte (unter Windows zeigt nvidia-smi je Programm keinen Speicher an).
# Derselbe Schlüssel wie beim KI-Dienst; erreichbar nur vom NAS (Firewall-Regel aus einrichten.ps1).
# Gestartet von der Aufgabe „\FAH\FAH-Ablage KI Wache“ (einrichten.ps1), protokolliert nichts.
param(
  [int]$Port = 8094,
  [string]$Schluessel = (Join-Path $PSScriptRoot "schluessel.txt"),
  [int]$Grenze = 25,
  [int]$MinFreiMiB = 3000
)
$ErrorActionPreference = "Stop"
$smi = (Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue).Source
if (-not $smi) { $smi = Join-Path $env:SystemRoot "System32\nvidia-smi.exe" }
$erwartet = "Bearer " + (Get-Content -Raw $Schluessel).Trim()

function Messen {
  $ErrorActionPreference = "Continue"     # PS 5.1: sonst wird jede stderr-Zeile von nvidia-smi zum Abbruch
  try {
    $proben = @()
    for ($i = 0; $i -lt 3; $i++) {
      if ($i) { Start-Sleep -Milliseconds 300 }
      # Ohne Select-Object -First: das bricht nvidia-smi ab, und $LASTEXITCODE wird -1.
      $zeilen = @(& $smi --query-gpu=utilization.gpu,memory.used,memory.total --format=csv,noheader,nounits 2>$null)
      if ($LASTEXITCODE -ne 0 -or $zeilen.Count -lt 1) { return $null }
      $zeile = $zeilen[0]
      $proben += ,([int[]]($zeile -split "," | ForEach-Object { $_.Trim() }))
    }
    $auslastung = [int][Math]::Round(($proben | ForEach-Object { $_[0] } | Measure-Object -Average).Average)
    $frei = $proben[-1][2] - $proben[-1][1]
    return [ordered]@{ frei = ($auslastung -lt $Grenze -and $frei -ge $MinFreiMiB); auslastung = $auslastung; frei_mib = $frei }
  } catch { return $null }
}

$hoerer = New-Object System.Net.HttpListener
$hoerer.Prefixes.Add("http://+:$Port/")
$hoerer.Start()
while ($true) {
  $k = $hoerer.GetContext()
  try {
    $antwort = $k.Response
    if ($k.Request.Headers["Authorization"] -cne $erwartet) { $antwort.StatusCode = 401; $text = '{"fehler":"schluessel"}' }
    elseif ($k.Request.HttpMethod -ne "GET" -or $k.Request.Url.AbsolutePath -ne "/frei") { $antwort.StatusCode = 404; $text = '{}' }
    else {
      $m = Messen
      if ($m) { $text = ConvertTo-Json $m -Compress } else { $antwort.StatusCode = 503; $text = '{"fehler":"nvidia-smi"}' }
    }
    $bytes = [Text.Encoding]::UTF8.GetBytes($text)
    $antwort.ContentType = "application/json"
    $antwort.ContentLength64 = $bytes.Length
    $antwort.OutputStream.Write($bytes, 0, $bytes.Length)
  } catch { } finally { try { $k.Response.Close() } catch { } }
}
