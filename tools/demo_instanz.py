#!/usr/bin/env python3
# ============================================================================
# Erdacht und programmiert von Fabian Hammer.
# (c) 2026 Fabian Hammer - Alle Rechte vorbehalten. Geistiges Eigentum.
# ============================================================================
"""Wegwerf-Instanz mit ERFUNDENEN Daten – für die Bildschirmfotos (tools/bildschirmfotos.mjs) und Proben.

Aufruf (am Mac, venv mit app/requirements.txt):  python3 tools/demo_instanz.py <leerer-ordner> <port>

Legt in <ordner> Eingang/Archiv/Notizen/Konfig an, füllt sie mit Briefen an „Max Mustermann, Musterstadt“
und ein paar Notizen, richtet den Zugang max / demo-passwort ein und startet die App auf 127.0.0.1:<port>
– ohne Arbeiter und ohne Sprachmodell: für „Fragen an die KI“ antwortet eine Schein-KI mit einer festen,
erfundenen Antwort (nichts wird eingelesen, nichts verlässt den Rechner). Nie gegen die echte Ablage.
"""
import hashlib
import os
import sys
import time
from datetime import date
from pathlib import Path

HIER = Path(__file__).resolve().parent
BENUTZER, PASSWORT = "max", "demo-passwort"


def _umgebung(basis: Path) -> None:
    for name in ("config", "eingang", "archiv", "notizen", "quellen"):
        (basis / name).mkdir(parents=True, exist_ok=True)
    os.environ.update({
        "DATA_DIR": str(basis / "config"), "EINGANG_DIR": str(basis / "eingang"),
        "ARCHIV_DIR": str(basis / "archiv"), "NOTIZEN_DIR": str(basis / "notizen"),
        "QUELLEN_DIR": str(basis / "quellen"), "KI_URL": "http://127.0.0.1:9",
        "EINGANG_ANZEIGE": "/home/max/Dokumente/Eingang", "ARCHIV_ANZEIGE": "/home/max/Dokumente/Ablage",
        "QUELLEN_ANZEIGE": "/home/max", "NOTIZEN_ANZEIGE": "/home/max/Dokumente/Notizen",
        "IMPORT_ANZEIGE": "/home/max/Dokumente/Privat", "ABLAGE_KEIN_AUTOSTART": "1",
    })
    sys.path.insert(0, str(HIER.parent / "app"))
    sys.path.insert(0, str(HIER))


EMPF = ["Max Mustermann", "Musterstraße 1", "12345 Musterstadt", ""]
# (Art, Absender, Datum, Titel, Tage seit Eingang, unsicher-Grund, Briefzeilen)
DOKUMENTE = [
    ("Versicherungen", "Musterkasse Krankenversicherung", "2026-11-12", "Beitragsbescheid ab 01.01.2027", 0, "",
     ["Ab dem 1. Januar 2027 beträgt Ihr monatlicher Beitrag", "zur Kranken- und Pflegeversicherung 512,34 Euro."]),
    ("Rechnungen & Belege", "Baumarkt Muster", "2026-11-20", "Kassenbon Gartenschlauch", 0, "kein Datum gefunden",
     ["Gartenschlauch 25 m 29,99", "Schlauchkupplung 4,49", "Summe EUR 34,48"]),
    ("Telefon & Internet", "Internet Beispiel AG", "2026-11-03", "Rechnung Internet November 2026", 1, "",
     ["Ihre Rechnung für November 2026", "Glasfaser 500 Mbit/s 44,95 Euro"]),
    ("Arbeit & Gehalt", "Musterfirma GmbH", "2026-10-28", "Gehaltsabrechnung Oktober 2026", 2, "",
     ["Abrechnung der Brutto/Netto-Bezüge Oktober 2026", "Gesamtbrutto 4.200,00", "Auszahlungsbetrag 2.812,40"]),
    ("Energie & Nebenkosten", "Stadtwerke Musterstadt", "2026-10-15", "Jahresabrechnung Strom 2025", 3, "",
     ["Jahresabrechnung Strom 2025", "Verbrauch 2.345 kWh, Abschlag ab März 85,00 Euro monatlich."]),
    ("Bank & Finanzen", "Musterbank eG", "2026-10-01", "Kontoauszug Oktober 2026", 4, "",
     ["Kontoauszug Nr. 10/2026", "Alter Kontostand 1.234,56 EUR", "Neuer Kontostand 1.876,20 EUR"]),
    ("Rente", "Rentenversicherung Musterland", "2026-09-30", "Renteninformation 2026", 5, "",
     ["Renteninformation", "Ihre bisher erreichte Rentenanwartschaft", "entspräche einer monatlichen Rente von 1.234,56 Euro."]),
    ("Arbeit & Gehalt", "Musterfirma GmbH", "2026-09-28", "Gehaltsabrechnung September 2026", 6, "",
     ["Abrechnung der Brutto/Netto-Bezüge September 2026", "Gesamtbrutto 4.200,00", "Auszahlungsbetrag 2.809,15"]),
    ("Verträge & Abos", "Beispiel Mobilfunk GmbH", "2026-08-21", "Vertragsbestätigung Mobilfunk", 7, "",
     ["Vielen Dank für Ihren Auftrag.", "Tarif Muster M, 24 Monate, 19,99 Euro monatlich."]),
    ("Arbeit & Gehalt", "Musterfirma GmbH", "2026-08-28", "Gehaltsabrechnung August 2026", 8, "",
     ["Abrechnung der Brutto/Netto-Bezüge August 2026", "Gesamtbrutto 4.200,00", "Auszahlungsbetrag 2.809,15"]),
    ("Fahrzeuge", "Muster Versicherung AG", "2026-07-02", "Kfz-Versicherung Beitragsrechnung", 9, "",
     ["Versicherungsschein Kfz-Haftpflicht", "Fahrzeug: MS-AB 1234", "Beitrag 2027: 389,40 Euro jährlich."]),
    ("Wohnen", "Hausverwaltung Beispiel", "2026-06-20", "Nebenkostenabrechnung 2025", 10, "",
     ["Betriebskostenabrechnung 2025", "Ihr Anteil 1.912,30 Euro, Vorauszahlung 1.800,00 Euro", "Nachzahlung 112,30 Euro"]),
    ("Steuer", "Finanzamt Musterstadt", "2026-06-03", "Einkommensteuerbescheid 2025", 11, "",
     ["Bescheid für 2025 über Einkommensteuer", "Steuernummer 123/456/78901", "Erstattung: 812,00 EUR."]),
    ("Gesundheit", "Praxis Dr. Beispiel", "2026-05-19", "Rechnung Zahnreinigung", 12, "",
     ["Rechnung für professionelle Zahnreinigung", "Betrag 96,00 Euro"]),
    ("Wohnen", "Stadt Musterstadt", "2026-04-11", "Grundsteuerbescheid 2026", 13, "",
     ["Grundsteuerbescheid 2026", "Grundstück Musterstraße 1", "Jahresbetrag 412,00 Euro"]),
    ("Familie & Schule", "Grundschule Musterstadt", "2026-02-06", "Halbjahresinformation", 14, "kaum Text",
     ["Halbjahresinformation Schuljahr 2025/26", "Klasse 3b"]),
    ("Energie & Nebenkosten", "Stadtwerke Musterstadt", "2025-12-15", "Abschlagsplan Gas 2026", 15, "",
     ["Abschlagsplan Gas 2026", "monatlicher Abschlag 96,00 Euro"]),
    ("Behörden & Ausweise", "Bürgerbüro Musterstadt", "2025-12-09", "Personalausweis abholbereit", 16, "",
     ["Ihr Personalausweis liegt zur Abholung bereit.", "Bitte bringen Sie den alten Ausweis mit."]),
]


def notizen(ids: dict) -> dict:
    """Erfundene Notizen – verlinken untereinander und auf die Dokumente oben."""
    d = lambda titel: f"[[dok:{ids[titel][0]}|{ids[titel][1]}]]"
    return {
        "Willkommen.md": (
            "Mein Notizbuch neben der Ablage. Startpunkte:\n\n"
            "- [[Steuer 2026]] – was für die Erklärung noch fehlt\n- [[Haus/Nebenkosten]] und [[Haus/Handwerker]]\n"
            "- [[Auto/Kfz]]\n- [[Ideen/Urlaub 2027]]\n\n#start\n"),
        "Steuer 2026.md": (
            "> [!note] Abgabe\n> Erklärung für 2026 bis Ende Juli 2027 abgeben.\n\n"
            f"## Belege\n\n- [x] Bescheid Vorjahr: {d('Einkommensteuerbescheid 2025')}\n"
            f"- [x] Lohnzettel {d('Gehaltsabrechnung Oktober 2026')}\n"
            f"- [ ] Handwerkerkosten aus {d('Nebenkostenabrechnung 2025')} heraussuchen\n"
            f"- [ ] Zahnarzt: {d('Rechnung Zahnreinigung')}\n\n"
            "Siehe auch [[Haus/Nebenkosten]].\n\n#steuer #finanzen\n"),
        "Haus/Nebenkosten.md": (
            "| Jahr | Vorauszahlung | Nachzahlung |\n|---|---|---|\n| 2024 | 1.750,00 € | 98,10 € |\n"
            "| 2025 | 1.800,00 € | 112,30 € |\n\n"
            f"- Abrechnung: {d('Nebenkostenabrechnung 2025')}\n- Strom: {d('Jahresabrechnung Strom 2025')}\n"
            f"- Gas: {d('Abschlagsplan Gas 2026')}\n- Grundsteuer: {d('Grundsteuerbescheid 2026')}\n\n#haus\n"),
        "Haus/Handwerker.md": (
            "- Heizung: Muster Haustechnik, Tel. 01234 567890\n- Elektro: Beispiel Elektro GmbH\n\n"
            "Rechnungen gehören zu [[Haus/Nebenkosten]] und in die [[Steuer 2026]].\n\n#haus\n"),
        "Auto/Kfz.md": (
            f"- Versicherung: {d('Kfz-Versicherung Beitragsrechnung')}\n- [ ] Winterreifen im Oktober\n"
            "- [ ] TÜV im März 2027\n\n#auto\n"),
        "Ideen/Urlaub 2027.md": (
            "- Ostsee im Juni oder Berge im September?\n- Ausweis gilt noch: "
            f"{d('Personalausweis abholbereit')}\n\nZurück zu [[Willkommen]].\n\n#urlaub\n"),
        "Ideen/Leseliste.md": "- [ ] Ein Buch über Gartenplanung\n- [x] Krimi für den Urlaub\n\n#ideen\n",
    }


def fuellen(basis: Path) -> None:
    import auth
    import ablage
    from beispiele import pdf
    from db import Db
    import config

    db = Db(config.DB_DATEI)
    if db.anzahl_dokumente_alle():
        return
    archiv, jetzt, ids = Path(os.environ["ARCHIV_DIR"]), time.time(), {}
    for art, absender, datum, titel, alter, grund, zeilen in DOKUMENTE:
        tag = date.fromisoformat(datum)
        inhalt = pdf([absender, "", *EMPF, f"Musterstadt, {tag:%d.%m.%Y}", "", titel, "", *zeilen])
        rel = ablage.zielpfad(art, absender, tag, titel, ".pdf")
        ziel = archiv / rel
        ziel.parent.mkdir(parents=True, exist_ok=True)
        ziel.write_bytes(inhalt)
        text = "\n".join([absender, *EMPF, titel, *zeilen])
        i = db.einfuegen(text=text, sha256=hashlib.sha256(inhalt).hexdigest(), rel_pfad=str(rel), art=art,
                         absender=absender, datum=datum, titel=titel, unsicher=1 if grund else 0, grund=grund,
                         erst_grund=grund, quelle="eingang", quelle_datei=f"Eingang/scan-{len(ids) + 1:03d}.pdf",
                         eingang_ts=jetzt - alter * 86400 - len(ids) * 600, sicherheit=0.62 if grund else 0.97,
                         ms=8000 + 300 * len(ids))
        ids[titel] = (i, Path(rel).stem)
    for rel, text in notizen(ids).items():
        p = Path(os.environ["NOTIZEN_DIR"]) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    if not auth.has_admin():
        auth.setup_admin(BENUTZER, PASSWORT)


# Schein-KI für die Probe (kein Modell): beantwortet Fragen mit einer festen, erfundenen Antwort, Stück für Stück
# wie llama.cpp. Die echte Einordnung läuft in der Demo nie (kein Arbeiter).
ANTWORT = ("Die Nebenkostenabrechnung 2025 der Hausverwaltung Beispiel endet mit einer **Nachzahlung von 112,30 €** "
           "[{dok}]. In deiner Notiz steht dieselbe Zahl, die Vorauszahlung lag bei 1.800,00 € [{notiz}].\n\n"
           "- Ihr Anteil: 1.912,30 €\n- Vorauszahlung: 1.800,00 €\n- Nachzahlung: 112,30 € [{dok}]")


def schein_ki() -> str:
    import json
    import re
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Ki(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(200 if self.path == "/health" else 404)
            self.end_headers()

        def do_POST(self):
            anfrage = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            prompt = anfrage.get("messages", [{}])[-1].get("content", "")
            nr = lambda muster: (re.search(r"\[(Q\d+)\] " + muster, prompt) or [None, "Q1"])[1]
            text = ANTWORT.format(dok=nr("Dokument „Nebenkostenabrechnung 2025“"), notiz=nr("Notiz „Nebenkosten“"))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for i in range(0, len(text), 12):
                stueck = {"choices": [{"delta": {"content": text[i:i + 12]}}]}
                self.wfile.write(f"data: {json.dumps(stueck)}\n\n".encode())
                self.wfile.flush()
                time.sleep(0.03)
            self.wfile.write(b"data: [DONE]\n\n")

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Ki)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_address[1]}"


def main() -> None:
    basis, port = Path(sys.argv[1]).resolve(), int(sys.argv[2])
    _umgebung(basis)
    os.environ["KI_URL"] = schein_ki()
    fuellen(basis)
    import uvicorn
    import server
    app = server.erstelle_app(start_worker=False)
    print(f"bereit http://127.0.0.1:{port}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()
