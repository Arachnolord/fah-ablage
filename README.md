# FAH-Ablage

Dokumentenablage mit **lokaler KI** – läuft überall, wo Docker installiert ist (NAS, Mini-PC, Server). Dokumente einzeln in den Eingang legen
(Freigabeordner oder Upload in der Weboberfläche, auch vom Handy) – die App liest sie, erkennt Art,
Absender, Briefdatum und Titel und legt sie selbst ab:

    Versicherungen / TK / 2026 / 2026-11-12 Beitragsbescheid.pdf

Nichts verlässt das NAS: Texterkennung (tesseract/ocrmypdf, Deutsch) und Sprachmodell
(Qwen3-4B über llama.cpp) laufen in den eigenen Containern.

## So sieht es aus

*Aufgenommen aus einer Wegwerf-Instanz mit erfundenen Briefen an „Max Mustermann, Musterstadt“ und erfundenen Notizen –
keine echten Dokumente oder Daten. Neu machen: `node tools/bildschirmfotos.mjs` (siehe „Entwicklung“).*

![Übersicht](docs/screenshots/1-uebersicht.png)

Die Übersicht: Dateien hineinziehen, darunter Kacheln für „in Arbeit“, „abgelegt“, Notizen, Fragen an die KI, Doppelte,
Unsichere und den zweiten Blick, dazu die Schnellsuche und die zuletzt hinzugefügten Dokumente.

![Dokumente als Tabelle](docs/screenshots/2-dokumente.png)

Alle Dokumente als Tabelle – von der App selbst nach Art, Absender und Briefdatum abgelegt, unsichere sind markiert.

![Dokumente als Kacheln](docs/screenshots/3-kacheln.png)

Dieselbe Liste als Kacheln mit einer Vorschau der ersten Seite.

![Ein Dokument](docs/screenshots/4-dokument.png)

Ein Dokument mit Vorschau: Titel, Art, Absender und Datum korrigieren – die Datei wandert mit, die App merkt sich die
Zuordnung. Oben der Hinweis, warum es als „unsicher“ abgelegt wurde.

![Absender](docs/screenshots/5-absender.png)

Alle Absender mit der Art, unter der ihre Briefe meist liegen, Anzahl und letztem Brief.

![Notiz lesen](docs/screenshots/7-notizen.png)

Notizen wie in Obsidian: links Dateibaum (Notizen und die Ablage), in der Mitte eine Notiz mit Aufgaben, Kasten und
Links auf Dokumente der Ablage, rechts Rückverweise, ausgehende Links, Tags und Gliederung.

![Notiz bearbeiten](docs/screenshots/8-notiz-bearbeiten.png)

Dieselbe Notiz im Bearbeiten-Modus – reines Markdown, `[[dok:…]]` verlinkt ein Dokument über seine Nummer.

![Graph](docs/screenshots/9-graph.png)

Der Graph: jede Notiz und jedes Dokument ein Punkt, Dokumente als Sterne um ihren Absender, Linien sind Links.

![Fragen an die KI](docs/screenshots/10-fragen.png)

Fragen an die KI (seit 2.1): eine Frage in Alltagssprache, die lokale KI antwortet nur aus den gefundenen Notizen und
Dokumenten – jede Aussage mit Quelle [Q…], ein Klick öffnet sie. (Im Bild antwortet die Schein-KI der Demo.)

![KI schneller über den GPU-PC](docs/screenshots/12-gpu-pc.png)

Einstellungen → „KI schneller über den GPU-PC“ (seit 2.3): Adresse und Schlüssel des PCs, darunter das Häkchen „Auch
neue Dokumente über den GPU-PC einordnen“ mit Spielschutz (Stream, Steam-Spiel, andere Programme auf der Grafikkarte,
Auslastung) und der Zähler, wie viele Dokumente der PC schon eingeordnet hat. (Erfundene Adresse aus der Demo.)

<img src="docs/screenshots/6-handy.png" alt="Übersicht auf dem Handy" width="260"> <img src="docs/screenshots/11-fragen-handy.png" alt="Fragen auf dem Handy" width="260">

Auf dem Handy: dieselbe Übersicht (Menü oben, Kacheln untereinander, Dokumente auch von hier hochladen) und die
Fragen an die KI.

## Bedienung
- **Notizen (seit 2.0):** Notiz-Tresor wie in Obsidian – Markdown-Dateien in `Dokumente/Notizen` auf dem NAS
  (auch im Finder les- und änderbar). Drei Spalten: Dateibaum (Notizen + Dokumente der Ablage nach Art/Absender),
  Tabs mit Lesen/Bearbeiten (⌘E), rechts Rückverweise, ausgehende Links, Tags, Gliederung. `[[Name]]` verlinkt
  Notizen, `[[dok:123|…]]` Dokumente der Ablage (Vorschläge nach `[[`; ein Klick öffnet das Dokument im Tab daneben),
  `![[Bild.png]]` bettet Bilder ein
  (einfügen/hineinziehen → `Anhänge/`), `#tag`, `- [ ]` Aufgaben, `> [!note]` Kästen. Umbenennen/Verschieben zieht
  alle Links mit. Graph-Ansicht: jede Datei ein Punkt – alle Dokumente der Ablage von Anfang an (als Sterne um ihren Absender), neue kommen von selbst dazu (abschaltbar unter „Ansicht“). Schnell öffnen ⌘O,
  Suche ⌘⇧F, neue Notiz Alt+N. Speichert automatisch; Änderungen von außen werden übernommen, Konflikte gemeldet.
  Gelöschtes liegt in `Notizen/.papierkorb`. Als App: im Browser „Zum Home-Bildschirm“ bzw. „Als App installieren“.
- **Fragen an die KI (seit 2.1):** In den Notizen „✦ Fragen“ (oder Kachel auf der Übersicht). Die App sucht zu den
  Wörtern der Frage die passendsten Notizen und Dokumente (je höchstens 3, zusammen höchstens 4000 Zeichen, nur Quellen mit einem inhaltlichen Treffer –
  eine Jahreszahl allein reicht nicht) und gibt sie als Quellen [Q1] … an die lokale KI. Seit 2.2.1 zählen auch
  zusammengesetzte Wörter („Steuerbescheid“ findet den Einkommensteuerbescheid, „Mobilfunkvertrag“ den Brief mit
  „Mobilfunk“ und „Vertrag“), wer mehr Wörter der Frage trifft, kommt zuerst, und „letzte“, „aktuelle“ oder „zuletzt“
  nehmen die neuesten Briefe. Die Antwort kommt Stück für Stück,
  stützt sich nur auf diese Quellen und verweist auf sie. Nichts verlässt das NAS, nichts wird gespeichert (nur die Anzahl
  der Fragen für die Kachel). Auf dem NAS (2 Kerne) dauert eine Antwort meist 2–5 Minuten – gemessen: ~12 Token/s Einlesen, ~2 Token/s Schreiben; die
  Quellen sind deshalb auf 4000 Zeichen begrenzt. Eine Frage nach der anderen.
- **Schneller über den GPU-PC (seit 2.2, optional):** Ist unter Einstellungen ein PC mit NVIDIA-Grafikkarte eingetragen,
  rechnet er die Fragen – dasselbe Modell, gemessen auf einer RTX 5060 Ti: ~4 800 Token/s Einlesen, ~100 Token/s
  Schreiben, eine Antwort in wenigen Sekunden. Er bekommt mehr Quellen (je 5 Notizen und Dokumente, zusammen 12 000
  Zeichen) und darf länger antworten. Vor jeder Frage prüft die App in ≤ 2 s, ob er da ist; ist er aus oder fällt er
  vor dem ersten Wort aus, rechnet wie bisher das NAS. Die Ausschnitte gehen dafür im Heimnetz an den PC, nie ins
  Internet. Einrichtung auf dem PC: `tools/gpu-pc/einrichten.ps1` (llama.cpp für Windows mit CUDA, Aufgabe beim
  Systemstart, Firewall nur für das NAS, Schlüssel; gibt den Grafikspeicher 3 Minuten nach der letzten Arbeit frei).
  Dienst und Wache starten 30 s nach dem Hochfahren ohne Anmeldung, und Windows prüft jede Minute, ob sie noch laufen –
  nach einem Absturz sind sie spätestens nach etwa einer Minute wieder da (seit 2.3.2; dafür `einrichten.ps1` aus der
  Release-ZIP einmal neu ausführen).
- **Auch das Einordnen über den GPU-PC (seit 2.3, abschaltbar):** Neue Dokumente, Importe und der zweite Blick laufen
  dann in Sekunden statt Minuten über den PC – aber nur mit **Spielschutz**: Die Wache auf dem PC
  (`tools/gpu-pc/wache.ps1`, richtet `einrichten.ps1` mit ein, Port der KI + 1, nur für das NAS, derselbe Schlüssel)
  meldet die Grafikkarte als belegt, sobald ein Spiel-Stream läuft (Apollo/Moonlight, Encoder-Sitzungen), Steam ein
  laufendes Spiel meldet, ein anderes Programm sie zu mindestens 10 % nutzt (so zählen auch leichte Spiele) oder sie ohne
  den eigenen KI-Dienst zu 25 % ausgelastet ist bzw. unter 3 GB frei hat (z. B. FAH-Musik; seit 2.3.1, vorher nur
  Auslastung). Dann, wenn der PC aus ist oder die Wache nicht antwortet, ordnet wie bisher das NAS ein. Fällt der PC
  mitten im Einordnen aus, rechnet das NAS dasselbe Dokument sofort, der PC hat dann 5 Minuten Ruhe. Nachprüfbar: Die
  Wache schreibt auf dem PC `wache.log` (je Anfrage und jede Minute eine Zeile mit Zahlen und dem Programm mit der
  meisten Grafiklast), die App eine Zeile `gpu_wahl …` je Entscheidung; die Karte zählt Dokumente auf dem PC und auf dem
  NAS, weil der PC aus oder belegt war.
- **Übersicht:** Dateien hineinziehen oder antippen, Kacheln für „in Arbeit“, „abgelegt“, „unsicher“, Import.
- **Suche:** Volltext, Art, Absender, Zeitraum, Jahr-Schnellwahl, nur unsichere, Papierkorb.
- **Dokument:** Öffnen/Herunterladen, Art/Absender/Datum/Titel korrigieren → Datei wandert mit,
  die App merkt sich die Zuordnung als Regel (Absender → Art, Schreibweise → Absender).
- **Einstellungen:** Arten-Liste, Schwelle für „unsicher“, Ordner importieren (beliebiger Ordner im persönlichen Ordner, per Klick gewählt; Eingang/Archiv ausgenommen, Video/Musik übersprungen), GPU-PC für Fragen und Einordnen (Adresse, Schlüssel, „Auch neue Dokumente einordnen“, „Verbindung prüfen“ mit Spielschutz), gelernte Regeln.
- **Zweiter Blick:** Unsichere Dokumente werden ein zweites Mal angeschaut – erst mit fast gleichen, schon sicheren Dokumenten verglichen (≥ 2 Nachbarn, Ähnlichkeit ≥ 0,6, 80 % einig; gemessen 99,6 % richtig), dann von der KI mit mehr Text und diesen Vorbildern. Geklärte unter Dokumente → „vom zweiten Blick geklärt“.
- **Lohnzettel:** Titel immer „Gehaltsabrechnung <Monat> <Jahr>“ (Abrechnungsmonat aus dem Text).
- **Doppelte:** Liste aller byte-gleichen (SHA-256) Dateien, die nicht erneut abgelegt wurden, je abgelegtem Dokument; aufbewahrte Kopien aus dem Eingang herunterladen/löschen. Ähnliche Dokumente (Lohnzettel anderer Monat) sind nie „doppelt“.
- **Warteschlange:** was noch eingelesen wird, in Verarbeitungsreihenfolge (Eingang/Upload vor Import), „Import abbrechen“ je Ordner.
- **Bericht:** Ergebnis des Imports je altem Ordner (Einheitlichkeit, Anteil unsicher).
- **Prüfen:** Aus „Unsicher“ heraus öffnet „Speichern & weiter“ gleich das nächste unsichere Dokument.
- **Sicherung & Wiederherstellung** (Einstellungen): eine `.tar`-Datei mit Archiv, Datenbank (Arten,
  Absender, Korrekturen, Regeln, Volltext) und Einstellungen – ohne Zugang/Passwort. Wiederherstellen
  nur in eine leere Ablage (frische Installation), nichts wird überschrieben; die 3 neuesten bleiben liegen
  (`config/sicherungen/`). Seit 2.0 sind die Notizen mit drin (ohne deren Papierkorb). Zusätzlich sichert die FAH-Sicherung täglich 04:15 (Auftrag „FAH-Ablage“).

Abgelegt wird **immer**. „Unsicher“ ist nur eine Markierung (KI knapp, Sonstiges, kaum Text,
kein Datum, anders als frühere Briefe desselben Absenders, Datei nicht lesbar).

## Betrieb (NAS)
| | |
|---|---|
| Ordner | `/volume3/docker/fah-ablage` |
| WebGUI | `http://192.168.1.23:8093` (Port-Automatik in `manage.sh`) |
| Container | `fah-ablage` (Web + Arbeiter, uid 1000:10), `fah-ablage-ki` (llama.cpp, 2 Kerne, cpu_shares 256) |
| Netz | `172.16.41.0/24` fest |
| Eingang / Archiv | `/home/benutzer/Dokumente/Eingang`, `…/Ablage` |
| Notizen | `NOTIZEN_DIR` = `/home/benutzer/Dokumente/Notizen` (legt `manage.sh` beim Update an) |
| Import (nur lesend) | `QUELLEN_DIR` = `/home/benutzer`, Voreinstellung `IMPORT_DIR` = `…/Privat` |
| Daten | `config/` (SQLite, Zugang, Papierkorb, Dubletten), `modelle/qwen3-4b.gguf` (Kopie aus KnowSora) |

Update: `sh tools/baue_zip.sh` → `fah-ablage.zip` per `cat | ssh` nach `/volume3/docker/fah-ablage/`
→ `./manage.sh update`. `config/`, `modelle/`, `.env`, `docker-compose.yml` bleiben unberührt.

## Entwicklung
Tests lokal (ohne Docker): venv mit `app/requirements.txt` + `pytest`, dann `python -m pytest -q tests/`.
Bildschirmfotos neu machen (nach jeder sichtbaren Änderung): `node tools/bildschirmfotos.mjs` – startet mit
`tools/demo_instanz.py` eine Wegwerf-Instanz mit erfundenen Daten (ohne KI), bedient sie in Chromium headless, prüft dabei
die Oberfläche (breit und 390 px schmal) und schreibt `docs/screenshots/*.png`. Nur prüfen: `--nur-probe`. Python aus
`ABLAGE_PYTHON` (Vorgabe `~/.cache/fah-ablage-venv/bin/python`, venv mit `app/requirements.txt`).
Kennzahlen des Probelaufs (nur Zahlen, nie Inhalte): `docker exec fah-ablage python3 /app/werkzeuge/probelauf_zahlen.py`.
Entwurf und Plan: `docs/superpowers/`.
