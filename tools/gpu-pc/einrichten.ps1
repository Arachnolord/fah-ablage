# ============================================================================
# Erdacht und programmiert von Fabian Hammer.
# (c) 2026 Fabian Hammer - Alle Rechte vorbehalten. Geistiges Eigentum.
# ============================================================================
# FAH-Ablage – schnellere „Fragen an die KI“ (seit 2.2) und schnelleres Einordnen (seit 2.3) über einen Windows-PC
# mit NVIDIA-Grafikkarte.
#
# Richtet auf dem PC einen llama.cpp-Server ein, der dasselbe Sprachmodell wie die KI auf dem NAS rechnet –
# nur auf der Grafikkarte (Sekunden statt Minuten). Nur das NAS darf ihn erreichen (Windows-Firewall), dazu ein
# Schlüssel. Nach -SchlafNachSekunden ohne Arbeit gibt er den Grafikspeicher wieder frei (Spiele, andere Programme);
# die nächste Anfrage lädt das Modell in wenigen Sekunden neu.
# Dazu die Wache (wache.ps1, Port -Port + 1, ebenfalls nur vom NAS): Spielschutz fürs Einordnen – das NAS schickt
# Dokumente nur, solange die Grafikkarte sonst frei ist. wache.ps1 muss neben diesem Skript liegen.
# Beide starten 30 s nach dem Hochfahren (ohne Anmeldung) und werden außerdem jede Minute geprüft: Läuft einer nicht
# mehr, startet Windows ihn neu (seit 2.3.2 – „Bei Fehler neu starten“ der Aufgabenplanung greift nicht, wenn das
# Programm selbst endet, gemessen 01.12.2026).
#
# Aufruf in einer PowerShell als Administrator, im Ordner mit diesem Skript:
#   .\einrichten.ps1 -NasAdresse 192.168.1.20 -Build b12858 -ShaLlama <sha256> -ShaCudart <sha256>
#   .\einrichten.ps1 -NasAdresse 192.168.1.20            (nur Firewall/Aufgabe neu, Programm bleibt)
#   .\einrichten.ps1 -Entfernen                          (alles wieder weg: Aufgabe, Firewall-Regel, Ordner)
# Das Modell (dieselbe .gguf-Datei wie auf dem NAS unter modelle/) vorher nach <Ordner>\modelle\qwen3-4b.gguf legen.
# Den Schlüssel (<Ordner>\schluessel.txt) in der FAH-Ablage unter Einstellungen → „Schneller über den GPU-PC“ eintragen.
param(
  [string]$NasAdresse = "",
  [int]$Port = 8093,
  [string]$Ordner = "$env:USERPROFILE\fah-ablage-ki",
  [string]$Build = "",
  [string]$ShaLlama = "",
  [string]$ShaCudart = "",
  [string]$Cuda = "13.5",
  [int]$KontextToken = 12288,
  [int]$SchlafNachSekunden = 180,
  [switch]$Entfernen
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$Aufgabe = "FAH-Ablage KI"
$AufgabenPfad = "\FAH\"
$Regel = "FAH-Ablage KI"
$WacheAufgabe = "FAH-Ablage KI Wache"
$WacheRegel = "FAH-Ablage KI Wache"
$WachePort = $Port + 1
$Wache = Join-Path $Ordner "wache.ps1"
$Server = Join-Path $Ordner "bin\llama-server.exe"
$Modell = Join-Path $Ordner "modelle\qwen3-4b.gguf"
$Schluessel = Join-Path $Ordner "schluessel.txt"

# Aufgaben über schtasks.exe: Get-/Unregister-ScheduledTask scheitern, sobald im Ordner \FAH\ eine Aufgabe liegt, die
# PowerShell nicht lesen kann („Das System kann die angegebene Datei nicht finden“).
function Schtasks([string[]]$a) { $alt = $ErrorActionPreference; $ErrorActionPreference = "Continue"
  & schtasks.exe @a 2>&1 | Out-Null; $ErrorActionPreference = $alt }
# Erst abschalten, dann beenden: sonst startet die minütliche Prüfung (s. u.) den Dienst gleich wieder, mitten ins
# Austauschen von bin\ oder ins Entfernen. Register-ScheduledTask -Force legt die Aufgabe danach wieder eingeschaltet an.
function Aufgabe-Stoppen {
  Schtasks @("/Change", "/TN", "$AufgabenPfad$Aufgabe", "/DISABLE")
  Schtasks @("/End", "/TN", "$AufgabenPfad$Aufgabe")
  Get-Process llama-server -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $Server } | Stop-Process -Force
  Start-Sleep -Seconds 1
}
function Wache-Stoppen {
  Schtasks @("/Change", "/TN", "$AufgabenPfad$WacheAufgabe", "/DISABLE")
  Schtasks @("/End", "/TN", "$AufgabenPfad$WacheAufgabe")
  Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like "*-File*$Wache*" -and $_.ProcessId -ne $PID } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
  Start-Sleep -Seconds 1
}

if ($Entfernen) {
  Wache-Stoppen
  Schtasks @("/Delete", "/TN", "$AufgabenPfad$WacheAufgabe", "/F")
  Remove-NetFirewallRule -DisplayName $WacheRegel -ErrorAction SilentlyContinue
  Aufgabe-Stoppen
  Schtasks @("/Delete", "/TN", "$AufgabenPfad$Aufgabe", "/F")
  Remove-NetFirewallRule -DisplayName $Regel -ErrorAction SilentlyContinue
  if (Test-Path $Ordner) { Remove-Item -Recurse -Force $Ordner }
  "Entfernt: Aufgaben, Firewall-Regeln und $Ordner."
  return
}
if (-not $NasAdresse) { throw "-NasAdresse fehlt (Adresse des NAS, auf dem die FAH-Ablage läuft)." }
foreach ($d in @($Ordner, (Join-Path $Ordner "bin"), (Join-Path $Ordner "modelle"))) {
  New-Item -ItemType Directory -Force -Path $d | Out-Null
}

# 1. Programm (llama.cpp für Windows mit CUDA) – nur mit geprüfter Prüfsumme
if ($Build) {
  if (-not $ShaLlama -or -not $ShaCudart) { throw "Zu -Build gehören -ShaLlama und -ShaCudart (sha256 aus dem GitHub-Release)." }
  $laden = Join-Path $Ordner "laden"
  New-Item -ItemType Directory -Force -Path $laden | Out-Null
  $basis = "https://github.com/ggml-org/llama.cpp/releases/download/$Build"
  $pakete = @(@{ Name = "llama-$Build-bin-win-cuda-$Cuda-x64.zip"; Sha = $ShaLlama },
              @{ Name = "cudart-llama-bin-win-cuda-$Cuda-x64.zip"; Sha = $ShaCudart })
  foreach ($p in $pakete) {
    $ziel = Join-Path $laden $p.Name
    if (-not (Test-Path $ziel) -or (Get-FileHash $ziel -Algorithm SHA256).Hash -ne $p.Sha.ToUpper()) {
      & curl.exe -sS -L --fail -o $ziel "$basis/$($p.Name)"
      if ($LASTEXITCODE -ne 0) { throw "Download fehlgeschlagen: $($p.Name)" }
    }
    $ist = (Get-FileHash $ziel -Algorithm SHA256).Hash
    if ($ist -ne $p.Sha.ToUpper()) { Remove-Item $ziel; throw "Prüfsumme passt nicht: $($p.Name)" }
  }
  Aufgabe-Stoppen
  $bin = Join-Path $Ordner "bin"
  Get-ChildItem $bin | Remove-Item -Recurse -Force
  foreach ($p in $pakete) { Expand-Archive -Path (Join-Path $laden $p.Name) -DestinationPath $bin -Force }
  Remove-Item -Recurse -Force $laden
  Set-Content -Path (Join-Path $Ordner "version.txt") -Value "$Build cuda-$Cuda" -Encoding ascii
}
if (-not (Test-Path $Server)) { throw "llama-server.exe fehlt – einmal mit -Build … aufrufen." }
if (-not (Test-Path $Modell)) { throw "Modell fehlt: $Modell (dieselbe Datei wie auf dem NAS unter modelle/qwen3-4b.gguf)." }

# 2. Schlüssel – einmal zufällig, lesbar nur für SYSTEM, Administratoren und diesen Benutzer
if (-not (Test-Path $Schluessel)) {
  $b = New-Object byte[] 32
  [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
  Set-Content -Path $Schluessel -Value (($b | ForEach-Object { $_.ToString("x2") }) -join "") -NoNewline -Encoding ascii
}
& icacls.exe $Schluessel /inheritance:r /grant:r "*S-1-5-18:R" "*S-1-5-32-544:F" "$($env:USERNAME):F" | Out-Null

# 3. Firewall: nur das NAS
Remove-NetFirewallRule -DisplayName $Regel -ErrorAction SilentlyContinue
New-NetFirewallRule -DisplayName $Regel -Description "FAH-Ablage: Fragen an die KI vom NAS ($NasAdresse)" -Direction Inbound `
  -Action Allow -Protocol TCP -LocalPort $Port -RemoteAddress $NasAdresse -Program $Server -Profile Any | Out-Null
# Die Wache lauscht über http.sys (Prozess „System“) – daher ohne Programm-Filter, nur Port und NAS-Adresse.
Remove-NetFirewallRule -DisplayName $WacheRegel -ErrorAction SilentlyContinue
New-NetFirewallRule -DisplayName $WacheRegel -Description "FAH-Ablage: Spielschutz fürs Einordnen, nur vom NAS ($NasAdresse)" `
  -Direction Inbound -Action Allow -Protocol TCP -LocalPort $WachePort -RemoteAddress $NasAdresse -Profile Any | Out-Null

# 4. Aufgabe: startet mit Windows (vor jeder Anmeldung), unsichtbar, ohne Zeitlimit; 30 s Abstand zum Hochfahren
#    (Grafiktreiber und Netz sind dann sicher da). Dazu ein Minutentakt ab jetzt ohne Ende – läuft der Dienst noch,
#    verwirft Windows den Start (IgnoreNew), sonst startet er neu. So kommt er auch nach einem Absturz oder einem zu
#    frühen Start von selbst wieder. Gemessen 01.12.2026: „-RestartCount“ greift nur, wenn Windows das Programm nicht
#    starten kann, und eine Wiederholung am Systemstart-Auslöser erst nach dem nächsten Hochfahren – daher ein eigener
#    Zeit-Auslöser, der sofort und nach jedem Neustart weiterläuft.
$argumente = @(
  "-m", "`"$Modell`"", "--host", "0.0.0.0", "--port", "$Port",
  "--ctx-size", "$KontextToken", "--parallel", "1", "--n-gpu-layers", "999", "--flash-attn", "on",
  "--threads", "4", "--api-key-file", "`"$Schluessel`"", "--sleep-idle-seconds", "$SchlafNachSekunden",
  "--no-webui", "--no-slots"            # ohne Chat-Oberfläche und ohne /slots (zeigt sonst den letzten Prompt)
) -join " "
Aufgabe-Stoppen
$aktion = New-ScheduledTaskAction -Execute $Server -Argument $argumente -WorkingDirectory $Ordner
$beimStart = New-ScheduledTaskTrigger -AtStartup
$beimStart.Delay = "PT30S"
$takt = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1)
$takt.Repetition.StopAtDurationEnd = $false          # ohne -RepetitionDuration: ohne Ende; nie den Dienst beenden
$ausloeser = @($beimStart, $takt)
$wer = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$regeln = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 `
  -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
  -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskPath $AufgabenPfad -TaskName $Aufgabe -Action $aktion -Trigger $ausloeser -Principal $wer `
  -Settings $regeln -Description "FAH-Ablage: Sprachmodell auf der Grafikkarte für Fragen an die KI" -Force | Out-Null
Schtasks @("/Run", "/TN", "$AufgabenPfad$Aufgabe")

# 4b. Wache (Spielschutz fürs Einordnen): dieselben Regeln, eigene Aufgabe
$quelleWache = Join-Path $PSScriptRoot "wache.ps1"
if (-not (Test-Path $quelleWache) -and -not (Test-Path $Wache)) { throw "wache.ps1 fehlt – gehört neben einrichten.ps1." }
Wache-Stoppen
if ((Test-Path $quelleWache) -and ((Resolve-Path $quelleWache).Path -ne (Join-Path (Resolve-Path $Ordner).Path "wache.ps1"))) {
  Copy-Item -Force $quelleWache $Wache
}
$wacheArgumente = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$Wache`" " +
  "-Port $WachePort -Schluessel `"$Schluessel`""
$wacheAktion = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" `
  -Argument $wacheArgumente -WorkingDirectory $Ordner
Register-ScheduledTask -TaskPath $AufgabenPfad -TaskName $WacheAufgabe -Action $wacheAktion -Trigger $ausloeser -Principal $wer `
  -Settings $regeln -Description "FAH-Ablage: Spielschutz – meldet dem NAS, ob die Grafikkarte frei ist" -Force | Out-Null
Schtasks @("/Run", "/TN", "$AufgabenPfad$WacheAufgabe")

# 5. Warten, bis er antwortet
$ok = $false
for ($i = 0; $i -lt 60; $i++) {
  try { if ((Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 "http://127.0.0.1:$Port/health").StatusCode -eq 200) { $ok = $true; break } } catch { }
  Start-Sleep -Seconds 1
}
if (-not $ok) { throw "Der Server meldet sich nicht auf Port $Port – Aufgabenplanung → FAH → $Aufgabe ansehen." }
$wacheOk = $false
$kopf = @{ Authorization = "Bearer " + (Get-Content -Raw $Schluessel).Trim() }
for ($i = 0; $i -lt 30; $i++) {
  try { if ((Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 -Headers $kopf "http://127.0.0.1:$WachePort/frei").StatusCode -eq 200) { $wacheOk = $true; break } } catch { }
  Start-Sleep -Seconds 1
}
if (-not $wacheOk) { throw "Die Wache meldet sich nicht auf Port $WachePort – Aufgabenplanung → FAH → $WacheAufgabe ansehen." }
"Bereit: KI auf Port $Port, Spielschutz auf Port $WachePort, nur von $NasAdresse erreichbar, Grafikspeicher frei nach $SchlafNachSekunden s ohne Arbeit."
