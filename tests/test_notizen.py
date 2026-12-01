# ============================================================================
# Erdacht und programmiert von Fabian Hammer.
# (c) 2026 Fabian Hammer - Alle Rechte vorbehalten. Geistiges Eigentum.
# ============================================================================
"""Notizen (2.0): Dateien, Links, Rückverweise, Umbenennen, Graph, Sicherung, Web-Schnittstelle."""
import os
import tarfile
import time
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import config
import ki
import notizen as nz
import sicherung
from db import Db
from extrakt import Ergebnis
from verarbeitung import Worker

ORIGIN = {"Origin": "http://testserver"}
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32


def _dok(db, archiv, titel="Rechnung", absender="Telekom", datum="2026-03-02"):
    rel = f"Rechnungen & Belege/{absender}/2026/{datum} {titel}.pdf"
    (archiv / rel).parent.mkdir(parents=True, exist_ok=True)
    (archiv / rel).write_bytes(b"%PDF-1")
    return db.einfuegen(sha256=titel + absender, rel_pfad=rel, art="Rechnungen & Belege", absender=absender, datum=datum,
                        titel=titel, unsicher=0, quelle="eingang", text=f"{titel} von {absender}")


@pytest.fixture
def tresor(tmp_path):
    db = Db(tmp_path / "ablage.sqlite")
    archiv = tmp_path / "archiv"
    archiv.mkdir()
    t = nz.Notizen(tmp_path / "notizen", tmp_path / "notizen.sqlite", dokumente_fn=db.alle_abgelegt)
    return {"t": t, "db": db, "archiv": archiv, "wurzel": tmp_path / "notizen"}


def _schreibe(u, rel, text):
    p = u["wurzel"] / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    u["t"].aktualisieren(sofort=True)


def test_pfade_bleiben_im_tresor(tresor, tmp_path):
    t = tresor["t"]
    t.aktualisieren(sofort=True)
    (tmp_path / "geheim.md").write_text("draußen")
    os.symlink(tmp_path / "geheim.md", tresor["wurzel"] / "link.md")
    for boese in ("../geheim.md", "/etc/passwd", ".papierkorb/x.md", "a/../../geheim.md", "a\\b.md", "link.md", ""):
        with pytest.raises(nz.NotizFehler):
            t.lesen(boese)
    with pytest.raises(nz.NotizFehler):
        t.neu("", "a/b")
    with pytest.raises(nz.NotizFehler):
        t.neu("", ".versteckt")
    assert "link.md" not in [n["pfad"] for n in t.namen()["notizen"]]   # Links werden nicht mitgelesen


def test_neu_lesen_speichern_und_konflikt(tresor):
    t = tresor["t"]
    n = t.neu("", "Hausbau", "# Hausbau\n")
    assert n["pfad"] == "Hausbau.md" and t.neu("", "Hausbau")["pfad"] == "Hausbau 1.md"
    assert t.neu("", "")["pfad"] == "Unbenannt.md"
    g = t.lesen("Hausbau.md")
    neu = t.speichern("Hausbau.md", "# Hausbau\nTermin Statiker", g["stand"])
    assert (tresor["wurzel"] / "Hausbau.md").read_text() == "# Hausbau\nTermin Statiker"
    with pytest.raises(nz.Konflikt):                      # alter Stand → jemand anderes hat inzwischen gespeichert
        t.speichern("Hausbau.md", "alt", g["stand"])
    time.sleep(0.01)
    (tresor["wurzel"] / "Hausbau.md").write_text("im Finder geändert")
    with pytest.raises(nz.Konflikt):
        t.speichern("Hausbau.md", "meins", neu["stand"])
    t.speichern("Hausbau.md", "meins", None, erzwingen=True)
    assert t.lesen("Hausbau.md")["text"] == "meins"


def test_links_rueckverweise_dokumente_und_tags(tresor):
    u, t = tresor, tresor["t"]
    dok = _dok(u["db"], u["archiv"])
    _schreibe(u, "Projekte/Bank.md", "Kredit für [[Hausbau#Kosten|das Haus]] #finanzen\n`[[nicht im Code]]`")
    _schreibe(u, "Hausbau.md", f"Angebot: [[dok:{dok}|2026-03-02 Rechnung]], siehe [[2026-03-02 Rechnung]] und [[Statiker]] #bau/plan")
    v = t.verweise(rel="Hausbau.md")
    assert [r["pfad"] for r in v["rueckverweise"]] == ["Projekte/Bank.md"]
    assert "das Haus" in v["rueckverweise"][0]["zeilen"][0]
    assert {(a["typ"], a["name"]) for a in v["ausgehend"]} == {("d", "Rechnung"), ("fehlt", "Statiker")}
    assert v["tags"] == ["bau/plan"]
    assert [r["pfad"] for r in t.verweise(dok_id=dok)["rueckverweise"]] == ["Hausbau.md"]
    assert t.verweise(rel="Projekte/Bank.md")["ausgehend"][0]["typ"] == "n"      # Code-Link zählt nicht
    assert [x["pfad"] for x in t.suchen("statiker")] == ["Hausbau.md"]
    assert [x["pfad"] for x in t.suchen("#finanzen")] == ["Projekte/Bank.md"]
    assert t.zahlen()["notizen"] == 2


def test_aenderung_im_finder_wird_erkannt(tresor):
    u, t = tresor, tresor["t"]
    _schreibe(u, "A.md", "nichts")
    assert t.verweise(rel="A.md")["ausgehend"] == []
    time.sleep(0.01)
    (u["wurzel"] / "A.md").write_text("jetzt [[B]]")
    (u["wurzel"] / "B.md").write_text("neu")
    t.aktualisieren(sofort=True)
    assert [a["typ"] for a in t.verweise(rel="A.md")["ausgehend"]] == ["n"]
    (u["wurzel"] / "B.md").unlink()
    t.aktualisieren(sofort=True)
    assert [n["pfad"] for n in t.namen()["notizen"]] == ["A.md"]


def test_umbenennen_zieht_links_mit(tresor):
    u, t = tresor, tresor["t"]
    _schreibe(u, "Hausbau.md", "x")
    _schreibe(u, "Bank.md", "[[Hausbau]] und [[hausbau#Kosten|Kosten]] und ![[Hausbau]] und [[Anderes]]")
    _schreibe(u, "Projekte/Plan.md", "[[Projekte/Plan]] [[Hausbau]]")
    e = t.umbenennen("Hausbau.md", "Archiv/Haus")
    assert e == {"pfad": "Archiv/Haus.md", "geaendert": 2}
    assert (u["wurzel"] / "Bank.md").read_text() == "[[Haus]] und [[Haus#Kosten|Kosten]] und ![[Haus]] und [[Anderes]]"
    # Ordner umbenennen: Links mit Pfad ziehen mit, auch in der verschobenen Notiz selbst
    e = t.umbenennen("Projekte", "Vorhaben")
    assert e["pfad"] == "Vorhaben"
    assert (u["wurzel"] / "Vorhaben/Plan.md").read_text() == "[[Plan]] [[Haus]]"
    with pytest.raises(nz.NotizFehler):
        t.umbenennen("Bank.md", "Vorhaben/Plan")              # gibt es schon
    with pytest.raises(nz.NotizFehler):
        t.umbenennen("Vorhaben", "Vorhaben/Unter")            # in sich selbst


def test_doppelte_namen_bekommen_den_pfad(tresor):
    u, t = tresor, tresor["t"]
    _schreibe(u, "A/Notiz.md", "a")
    _schreibe(u, "B/X.md", "b")
    _schreibe(u, "Verweis.md", "[[X]]")
    t.umbenennen("B/X.md", "B/Notiz")
    assert (u["wurzel"] / "Verweis.md").read_text() == "[[B/Notiz]]"     # „Notiz“ allein wäre jetzt A/Notiz


def test_loeschen_in_den_papierkorb(tresor):
    u, t = tresor, tresor["t"]
    _schreibe(u, "Weg.md", "tschüss")
    t.loeschen("Weg.md")
    assert not (u["wurzel"] / "Weg.md").exists()
    korb = list((u["wurzel"] / nz.PAPIERKORB).iterdir())
    assert len(korb) == 1 and korb[0].read_text() == "tschüss"
    assert t.namen()["notizen"] == []


def test_anhang_nur_echte_bilder(tresor):
    t = tresor["t"]
    with pytest.raises(nz.NotizFehler):
        t.anhang("x.svg", b"<svg/>")
    with pytest.raises(nz.NotizFehler):
        t.anhang("x.png", b"<html>")
    a = t.anhang("image.png", PNG)
    assert a["pfad"].startswith(nz.ANHAENGE + "/Bild ") and a["pfad"].endswith(".png")
    t.aktualisieren(sofort=True)
    assert t.anhang_datei(a["pfad"])[1] == "image/png"
    _schreibe(tresor, "Mit Bild.md", f"![[{a['name']}]]")
    assert [r["pfad"] for r in t.verweise(rel=a["pfad"])["rueckverweise"]] == ["Mit Bild.md"]


def test_graph(tresor):
    u, t = tresor, tresor["t"]
    d1 = _dok(u["db"], u["archiv"])
    _dok(u["db"], u["archiv"], titel="Vertrag", absender="Telekom", datum="2025-01-01")
    _schreibe(u, "A.md", f"[[B]] [[dok:{d1}]] [[Fehlt]]")
    _schreibe(u, "B.md", "[[A]]")
    g = t.graph()
    ids = {k["id"] for k in g["knoten"]}
    assert ids == {"n:A.md", "n:B.md", f"d:{d1}", "f:fehlt"}
    assert ["n:A.md", "n:B.md"] in g["kanten"] and ["n:B.md", "n:A.md"] in g["kanten"]
    g = t.graph(alle_dokumente=True, fehlende=False)
    typen = sorted(k["typ"] for k in g["knoten"])
    assert typen == ["absender", "dok", "dok", "notiz", "notiz"]


def test_sicherung_mit_notizen(tresor, tmp_path):
    u = tresor
    _dok(u["db"], u["archiv"])
    _schreibe(u, "Ordner/Notiz.md", "Inhalt")
    u["t"].anhang("foto.png", PNG)
    (u["wurzel"] / nz.PAPIERKORB).mkdir(exist_ok=True)
    (u["wurzel"] / nz.PAPIERKORB / "alt.md").write_text("weg")
    (tmp_path / "daten").mkdir()
    p = sicherung.erstellen(u["db"], u["archiv"], tmp_path / "daten", tmp_path / "sich", {}, notizen=u["wurzel"])
    with tarfile.open(p) as tar:
        namen = set(tar.getnames())
    assert {"notizen/Ordner/Notiz.md", f"notizen/{nz.ANHAENGE}/foto.png"} <= namen
    assert not any(nz.PAPIERKORB in n for n in namen)
    neu = tmp_path / "neu"
    for n in ("archiv", "daten", "notizen"):
        (neu / n).mkdir(parents=True)
    db2 = Db(neu / "daten" / "ablage.sqlite")
    e = sicherung.wiederherstellen(p, db2, neu / "archiv", neu / "daten", lambda e: None, notizen=neu / "notizen")
    assert e["notizen"] == 2 and e["dokumente"] == 1
    assert (neu / "notizen/Ordner/Notiz.md").read_text() == "Inhalt"


# ── Weboberfläche ─────────────────────────────────────────────────────────
@pytest.fixture
def web(tmp_path, monkeypatch):
    d = {n: tmp_path / n for n in ("eingang", "archiv", "daten", "notizen")}
    for p in d.values():
        p.mkdir()
    monkeypatch.setattr(config, "DATA_DIR", d["daten"])
    monkeypatch.setattr(config, "USERS_FILE", d["daten"] / "users.json")
    monkeypatch.setattr(config, "SECRET_FILE", d["daten"] / "secret.key")
    monkeypatch.setattr(config, "EINSTELLUNGEN_DATEI", d["daten"] / "einstellungen.json")
    import auth
    monkeypatch.setattr(auth, "_serializer", None)
    db = Db(d["daten"] / "t.sqlite")

    def ki_fn(text, dateiname, arten, absender_bekannt, url, timeout=300, hinweise=None):
        return ki.Einordnung("Versicherungen", "TK", date(2026, 11, 12), "Bescheid", 0.95)
    w = Worker(db, config.lade_einstellungen, ki_fn=ki_fn, lies_fn=lambda p, a: Ergebnis("x", Path(p), "pdf"),
               eingang=d["eingang"], archiv=d["archiv"], quellen=tmp_path, daten=d["daten"], ki_url="http://ki",
               ki_ok_fn=lambda: True)
    import server
    app = server.erstelle_app(db=db, worker=w, start_worker=False, archiv=d["archiv"], eingang=d["eingang"],
                              notizen_dir=d["notizen"])
    server._fehlversuche.clear()
    c = TestClient(app, follow_redirects=False)
    c.post("/einrichten", data={"benutzer": "fabian", "passwort": "geheim123"}, headers=ORIGIN)
    assert c.get("/api/notizen/baum").status_code == 401             # ohne Anmeldung nichts
    c.post("/anmelden", data={"benutzer": "fabian", "passwort": "geheim123"}, headers=ORIGIN)
    d.update(c=c, db=db)
    return d


def test_web_ablauf(web):
    c = web["c"]
    seite = c.get("/notizen")
    assert seite.status_code == 200 and "notizen.js" in seite.text
    assert c.post("/api/notizen/neu", json={"name": "Hallo"}).status_code == 403          # fremde Herkunft
    n = c.post("/api/notizen/neu", json={"name": "Hallo", "text": "Erste [[Zweite]]"}, headers=ORIGIN).json()
    g = c.get("/api/notizen/notiz", params={"pfad": n["pfad"]}).json()
    assert g["text"] == "Erste [[Zweite]]" and g["ausgehend"][0]["typ"] == "fehlt"
    r = c.post("/api/notizen/speichern", json={"pfad": n["pfad"], "text": "neu", "stand": g["stand"]}, headers=ORIGIN)
    assert r.status_code == 200
    r = c.post("/api/notizen/speichern", json={"pfad": n["pfad"], "text": "alt", "stand": g["stand"]}, headers=ORIGIN)
    assert r.status_code == 409 and "geändert" in r.json()["fehler"]
    assert c.get("/api/notizen/notiz", params={"pfad": "../daten/users.json"}).status_code == 400
    b = c.post("/api/notizen/anhang", files={"datei": ("a.png", PNG, "image/png")}, headers=ORIGIN).json()
    bild = c.get("/api/notizen/datei", params={"pfad": b["pfad"]})
    assert bild.status_code == 200 and "sandbox" in bild.headers["content-security-policy"]
    assert c.get("/api/notizen/datei", params={"pfad": n["pfad"]}).status_code == 404     # .md nie als Datei
    namen = c.get("/api/notizen/namen").json()
    assert [x["pfad"] for x in namen["notizen"]] == ["Hallo.md"] and namen["anhaenge"] == [b["pfad"]]
    assert c.get("/").status_code == 200 and "Notizen" in c.get("/").text                 # Kachel auf der Übersicht
    assert c.get("/api/notizen/graph").json()["knoten"][0]["id"] == "n:Hallo.md"


def test_umbenennen_lenkt_keine_fremden_links_um(tresor):
    """Prüfbefund: A → B, obwohl es Ordner/B gibt – [[B]] muss weiter auf Ordner/B zeigen."""
    u, t = tresor, tresor["t"]
    _schreibe(u, "Ordner/B.md", "b")
    _schreibe(u, "A.md", "a")
    _schreibe(u, "X.md", "[[B]] [[A]] `[[A]]`\n```\n[[A]]\n```")
    t.umbenennen("A.md", "B")
    assert (u["wurzel"] / "X.md").read_text() == "[[Ordner/B]] [[B]] `[[A]]`\n```\n[[A]]\n```"
    ziele = {a["roh"]: a.get("pfad") for a in t.verweise(rel="X.md")["ausgehend"]}
    assert ziele == {"Ordner/B": "Ordner/B.md", "B": "B.md"}


def test_dokument_link_ueber_dateinamen_bleibt_beim_dokument(tresor):
    u, t = tresor, tresor["t"]
    d = _dok(u["db"], u["archiv"])
    _schreibe(u, "Vorher.md", "x")
    _schreibe(u, "Y.md", "[[2026-03-02 Rechnung]]")
    t.umbenennen("Vorher.md", "2026-03-02 Rechnung")          # Notiz würde den Dokument-Link verschlucken
    assert (u["wurzel"] / "Y.md").read_text() == f"[[dok:{d}|2026-03-02 Rechnung]]"


def test_latin1_notiz_behaelt_umlaute(tresor):
    u, t = tresor, tresor["t"]
    (u["wurzel"]).mkdir(exist_ok=True)
    (u["wurzel"] / "Alt.md").write_bytes("Grüße aus München".encode("latin-1"))
    g = t.lesen("Alt.md")
    assert g["text"] == "Grüße aus München" and "UTF-8" in g["hinweis"]
    t.speichern("Alt.md", g["text"] + "!", g["stand"])
    assert (u["wurzel"] / "Alt.md").read_text(encoding="utf-8") == "Grüße aus München!"


def test_speichern_behaelt_rechte_und_folgt_keinem_link(tresor, tmp_path):
    u, t = tresor, tresor["t"]
    _schreibe(u, "R.md", "x")
    os.chmod(u["wurzel"] / "R.md", 0o664)
    geheim = tmp_path / "geheim.txt"
    geheim.write_text("bleibt")
    for pid in range(5):                                       # alte, vorhersagbare Zwischennamen als Falle
        os.symlink(geheim, u["wurzel"] / f".R.md.{os.getpid() + pid}.teil")
    t.speichern("R.md", "neu", t.lesen("R.md")["stand"])
    assert (u["wurzel"] / "R.md").read_text() == "neu" and geheim.read_text() == "bleibt"
    assert oct(os.stat(u["wurzel"] / "R.md").st_mode & 0o777) == oct(0o664)
    with pytest.raises(nz.NotizFehler):
        t.neu("", "Riesig", "x" * (nz.MAX_TEXT + 1))


def test_ordner_nie_ganz_leer(tresor):
    """Die FAH-Sicherung bricht bei einer leeren Quelle ab – der versteckte Papierkorb hält den Ordner nie leer."""
    u, t = tresor, tresor["t"]
    t.aktualisieren(sofort=True)
    assert [p.name for p in u["wurzel"].iterdir()] == [nz.PAPIERKORB]
    assert t.baum()["ordner"] == [] and t.baum()["dateien"] == []          # im Baum unsichtbar
    # Wiederherstellen in eine frische Ablage bleibt möglich: der Papierkorb zählt nicht als Notiz
    assert sicherung._sichtbare_dateien(u["wurzel"]) == []


def test_ordner_schon_beim_start_nie_leer(web):
    """Schon beim Start der App, ohne dass jemand /notizen öffnet."""
    assert (web["notizen"] / nz.PAPIERKORB).is_dir()


# ── Fragen an die KI (2.1) ────────────────────────────────────────────────
import json as _json  # noqa: E402

import httpx  # noqa: E402

import fragen  # noqa: E402


def test_stichwoerter_und_ausschnitt():
    assert fragen.stichwoerter("Wie hoch war die Nachzahlung der Nebenkosten 2025?") == ["nachzahlung", "nebenkosten", "2025"]
    assert fragen.stichwoerter("was ist das?") == []
    # Fragewörter sind keine Suchwörter (live 30.11.: „hoch“ allein traf 70 Briefe)
    assert fragen.stichwoerter("Wann kam der letzte Steuerbescheid?") == ["steuerbescheid"]
    assert fragen.will_neueste("Was steht in meiner letzten Gehaltsabrechnung?")
    assert fragen.will_neueste("Wie hoch ist der aktuelle Abschlag?") and fragen.will_neueste("Was kam zuletzt vom Finanzamt?")
    assert not fragen.will_neueste("Wie hoch war die Nebenkostenabrechnung 2023?")
    text = ("Vorspann " * 200) + "Die Nachzahlung beträgt 112,30 Euro. " + ("Nachspann " * 200)
    a = fragen.ausschnitt(text, ["nachzahlung"], 400)
    assert "Nachzahlung beträgt 112,30" in a and len(a) <= 420 and a.startswith(" …")
    assert fragen.ausschnitt("kurz", ["x"], 400) == "kurz"


def test_quellen_aus_notizen_und_dokumenten(tresor):
    u, t = tresor, tresor["t"]
    _schreibe(u, "Haus/Nebenkosten.md", "Nachzahlung 2025: 112,30 Euro an die Hausverwaltung.")
    _schreibe(u, "Urlaub.md", "Ostsee im Juni")
    i = _dok(u["db"], u["archiv"], titel="Nebenkostenabrechnung 2025", absender="Hausverwaltung Beispiel")
    _dok(u["db"], u["archiv"], titel="Rechnung", absender="Telekom")
    qs = fragen.quellen_suchen("Wie hoch war die Nachzahlung der Nebenkosten?", t, u["db"])
    assert [(q.nr, q.typ, q.ziel) for q in qs] == [(1, "notiz", "Haus/Nebenkosten.md"), (2, "dok", str(i))]
    assert "112,30" in qs[0].text and qs[1].info == "Hausverwaltung Beispiel · 02.03.2026"
    m = fragen.nachrichten("Wie hoch?", qs)[1]["content"]
    assert "[Q1] Notiz „Nebenkosten“" in m and "[Q2] Dokument „Nebenkostenabrechnung 2025“" in m
    assert fragen.quellen_suchen("Wer bist du?", t, u["db"]) == []
    # nur die Jahreszahl getroffen: keine Quelle, wenn die Frage mehr hergibt
    _schreibe(u, "Reise 2025.md", "Ostsee 2025")
    assert all(q.titel != "Reise 2025" for q in fragen.quellen_suchen("Nachzahlung Nebenkosten 2025", t, u["db"]))
    assert [q.titel for q in fragen.quellen_suchen("2025", t, u["db"]) if q.typ == "notiz"][:1] == ["Reise 2025"]


def _sse(*stuecke):
    zeilen = [f"data: {_json.dumps({'choices': [{'delta': {'content': s}}]})}\n\n" for s in stuecke]
    return "".join(zeilen) + "data: [DONE]\n\n"


def test_antworten_streamt_stueck_fuer_stueck():
    gesehen = {}

    def antwort(request):
        gesehen.update(_json.loads(request.content))
        return httpx.Response(200, text=_sse("Die Nachzahlung ", "war 112,30 € [Q1]."),
                              headers={"Content-Type": "text/event-stream"})
    q = [fragen.Quelle(1, "notiz", "N.md", "N", "", "Nachzahlung 112,30")]
    teile = list(fragen.antworten("Wie hoch?", q, "http://ki", transport=httpx.MockTransport(antwort)))
    assert "".join(teile) == "Die Nachzahlung war 112,30 € [Q1]." and len(teile) == 2
    assert gesehen["stream"] is True and gesehen["messages"][0]["role"] == "system"
    kaputt = httpx.MockTransport(lambda r: httpx.Response(503))
    with pytest.raises(ki.KiNichtErreichbar):
        list(fragen.antworten("x", q, "http://ki", transport=kaputt))


def test_belegung_einmal_und_verwaist():
    jetzt = [0.0]
    b = fragen.Belegung(max_s=900, uhr=lambda: jetzt[0])
    a = b.belegen()
    assert a is not None and b.belegen() is None
    jetzt[0] = 1000.0                                # verwaiste Frage: gibt sich selbst frei
    neu = b.belegen()
    assert neu is not None
    b.freigeben(a)                                   # die alte gibt die neue nicht frei
    assert b.belegen() is None
    b.freigeben(neu)
    assert b.belegen() is not None


def _zeilen(r):
    return [_json.loads(z) for z in r.text.splitlines() if z.strip()]


def test_web_frage(web, monkeypatch):
    c = web["c"]
    (web["notizen"] / "Nebenkosten.md").write_text("Nachzahlung 2025: 112,30 Euro", encoding="utf-8")
    gefragt = []

    def ki_antwort(frage, quellen, url, **kw):
        gefragt.append((frage, [q.nr for q in quellen]))
        yield "112,30 Euro "
        yield "[Q1]"
    monkeypatch.setattr(fragen, "antworten", ki_antwort)
    monkeypatch.setattr(fragen, "belegung", fragen.Belegung())
    assert c.post("/api/notizen/frage", json={"frage": "Wie hoch war die Nachzahlung?"}).status_code == 403   # fremde Herkunft
    assert c.post("/api/notizen/frage", json={"frage": " "}, headers=ORIGIN).status_code == 400
    r = c.post("/api/notizen/frage", json={"frage": "Wie hoch war die Nachzahlung?"}, headers=ORIGIN)
    z = _zeilen(r)
    assert r.headers["content-type"].startswith("application/x-ndjson")
    assert z[0]["quellen"][0]["ziel"] == "Nebenkosten.md" and "text" not in z[0]["quellen"][0]
    assert "".join(x.get("t", "") for x in z) == "112,30 Euro [Q1]" and z[-1]["fertig"] is True
    assert gefragt == [("Wie hoch war die Nachzahlung?", [1])] and web["db"].zaehler("fragen") == 1
    # nichts gefunden: keine KI, ehrliche Antwort
    z = _zeilen(c.post("/api/notizen/frage", json={"frage": "Wo liegt Atlantis?"}, headers=ORIGIN))
    assert z[0]["quellen"] == [] and "nichts gefunden" in z[1]["t"] and len(gefragt) == 1
    # läuft schon eine Frage: Meldung statt zweiter KI-Last
    marke = fragen.belegung.belegen()
    z = _zeilen(c.post("/api/notizen/frage", json={"frage": "Wie hoch war die Nachzahlung?"}, headers=ORIGIN))
    assert "läuft schon" in z[0]["fehler"] and len(gefragt) == 1
    fragen.belegung.freigeben(marke)

    def weg(*a, **kw):
        raise ki.KiNichtErreichbar("weg")
        yield ""
    monkeypatch.setattr(fragen, "antworten", weg)
    z = _zeilen(c.post("/api/notizen/frage", json={"frage": "Wie hoch war die Nachzahlung?"}, headers=ORIGIN))
    assert "nicht erreichbar" in z[-1]["fehler"]
    assert fragen.belegung.belegen() is not None    # nach dem Fehler wieder frei
    assert "Fragen an die KI" in c.get("/").text


def test_quellen_budget_und_abwechselnd(tresor):
    u, t = tresor, tresor["t"]
    for i in range(4):
        _schreibe(u, f"Strom {i}.md", "Stromzähler " * 300)
        _dok(u["db"], u["archiv"], titel=f"Strom Abrechnung {i}", absender=f"Stadtwerke {i}")
    qs = fragen.quellen_suchen("Stromzähler Strom", t, u["db"])
    assert sum(len(q.text) for q in qs) <= fragen.MAX_QUELLEN_ZEICHEN
    assert [q.typ for q in qs][:2] == ["notiz", "dok"] and len({q.nr for q in qs}) == len(qs)



# ── 2.2.1: Praxistest – „letzte“ heißt die neueste, zusammengesetzte Wörter werden gefunden ───────────────────────

def test_letzte_heisst_neueste(tresor):
    """Live 30.11.: 138 Lohnzettel über 9 Jahre, der neueste stand nach Rang auf Platz 115 – die KI am NAS liest 3."""
    u, t = tresor, tresor["t"]
    for monat, tag in [("Mai", "2019-05-28"), ("Oktober", "2026-10-28"), ("Juni", "2021-06-28"), ("August", "2026-08-28"),
                       ("Januar", "2018-01-29"), ("September", "2026-09-28"), ("März", "2020-03-27")]:
        _dok(u["db"], u["archiv"], titel=f"Gehaltsabrechnung {monat} {tag[:4]}", absender="Musterfirma GmbH", datum=tag)
    qs = fragen.quellen_suchen("Was steht in meiner letzten Gehaltsabrechnung?", t, u["db"])
    assert [q.titel for q in qs] == ["Gehaltsabrechnung Oktober 2026", "Gehaltsabrechnung September 2026",
                                     "Gehaltsabrechnung August 2026"]
    # ohne „letzte“: wer mehr Wörter der Frage trifft, kommt zuerst
    qs = fragen.quellen_suchen("Gehaltsabrechnung März 2020", t, u["db"])
    assert qs[0].titel == "Gehaltsabrechnung März 2020"


def test_zusammengesetzte_woerter(tresor):
    """Live 30.11.: „Krankenkassenbeitrag“, „Mobilfunkvertrag“ fanden 0 Briefe – die Briefe schreiben die Wörter anders."""
    u, t = tresor, tresor["t"]
    steuer = _dok(u["db"], u["archiv"], titel="Einkommensteuerbescheid 2025", absender="Finanzamt Musterstadt")
    funk = _dok(u["db"], u["archiv"], titel="Vertragsbestätigung Mobilfunk", absender="Beispiel Mobilfunk GmbH")
    _dok(u["db"], u["archiv"], titel="Mietvertrag Wohnung", absender="Hausverwaltung Beispiel")
    kasse = _dok(u["db"], u["archiv"], titel="Beitragsbescheid 2027", absender="Musterkasse Krankenkasse")
    _dok(u["db"], u["archiv"], titel="Rechnung", absender="Telekom")
    finde = lambda frage: [q.ziel for q in fragen.quellen_suchen(frage, t, u["db"]) if q.typ == "dok"]
    assert finde("Wann kam der letzte Steuerbescheid?") == [str(steuer)]          # Einkommen|steuerbescheid
    assert finde("Was kostet der Mobilfunkvertrag im Monat?")[:1] == [str(funk)]  # Mobilfunk + Vertrag vor Mietvertrag
    assert finde("Wie hoch ist mein Krankenkassenbeitrag ab 2027?")[:1] == [str(kasse)]
    assert finde("Was weiß der Wetterbericht?") == []                              # unbekannt bleibt unbekannt
    # Links in Notizen gehen als Klartext an die KI
    assert fragen.klartext(f"Zur [[dok:{steuer}|2026-06-03 Einkommensteuerbescheid 2025]] und [[Haus/Heizung#Wartung]], "
                           f"![[foto.png]] [[dok:{funk}]]") == ("Zur 2026-06-03 Einkommensteuerbescheid 2025 und Haus/Heizung, "
                                                               "foto.png Dokument")
    # auch in den Notizen
    _schreibe(u, "Auto.md", "Kfz-Versicherung: Beitrag 389,40 Euro im Jahr")
    _schreibe(u, "Urlaub.md", "Ostsee im Juni")
    assert [q.ziel for q in fragen.quellen_suchen("Wie hoch ist der Versicherungsbeitrag?", t, u["db"])
            if q.typ == "notiz"] == ["Auto.md"]                                     # Versicherung(s) + Beitrag


# ── 2.2: schneller über den GPU-PC ───────────────────────────────────────────────────────────────────────────────

def test_gpu_adresse_und_rechner():
    assert fragen.gpu_url_pruefen("") == "" and fragen.gpu_url_pruefen("  ") == ""
    assert fragen.gpu_url_pruefen("192.168.1.50:8093") == "http://192.168.1.50:8093"
    assert fragen.gpu_url_pruefen("http://pc.example.com:8093/") == "http://pc.example.com:8093"
    for schlecht in ("http://pc:8093/v1", "ftp://pc", "http://pc:8093?x=1", "javascript:alert(1)", "http://a b"):
        assert fragen.gpu_url_pruefen(schlecht) is None, schlecht
    assert fragen.gpu_rechner({"gpu_ki_url": ""}) is None and fragen.gpu_rechner({}) is None
    r = fragen.gpu_rechner({"gpu_ki_url": "http://192.168.1.50:8093", "gpu_ki_schluessel": "abc"})
    assert r.name == "gpu" and r.schluessel == "abc" and r.max_gesamt > fragen.MAX_QUELLEN_ZEICHEN
    assert "abc" not in repr(r)                      # Schlüssel nie in Logs/Fehlertexten


def test_gpu_bekommt_mehr_quellen(tresor):
    u, t = tresor, tresor["t"]
    for i in range(6):
        _schreibe(u, f"Strom {i}.md", "Stromzähler " * 400)
        _dok(u["db"], u["archiv"], titel=f"Strom Abrechnung {i}", absender=f"Stadtwerke {i}")
    nas = fragen.quellen_suchen("Stromzähler Strom", t, u["db"])
    gpu = fragen.quellen_suchen("Stromzähler Strom", t, u["db"], fragen.gpu_rechner({"gpu_ki_url": "http://pc:8093"}))
    assert sum(len(q.text) for q in nas) <= fragen.MAX_QUELLEN_ZEICHEN
    assert fragen.MAX_QUELLEN_ZEICHEN < sum(len(q.text) for q in gpu) <= fragen.GPU_GESAMT and len(gpu) > len(nas)


def test_antworten_gpu_mit_schluessel():
    gesehen = {}

    def antwort(request):
        gesehen["kopf"] = request.headers.get("authorization")
        gesehen["body"] = _json.loads(request.content)
        if gesehen["kopf"] != "Bearer richtig":
            return httpx.Response(401)
        return httpx.Response(200, text=_sse("Ja [Q1]."), headers={"Content-Type": "text/event-stream"})
    q = [fragen.Quelle(1, "notiz", "N.md", "N", "", "x")]
    r = fragen.gpu_rechner({"gpu_ki_url": "http://pc:8093", "gpu_ki_schluessel": "richtig"})
    assert "".join(fragen.antworten("Wie?", q, r, transport=httpx.MockTransport(antwort))) == "Ja [Q1]."
    assert gesehen["kopf"] == "Bearer richtig" and gesehen["body"]["max_tokens"] == fragen.GPU_ANTWORT
    falsch = fragen.gpu_rechner({"gpu_ki_url": "http://pc:8093", "gpu_ki_schluessel": "falsch"})
    with pytest.raises(fragen.KiAbgelehnt):
        list(fragen.antworten("Wie?", q, falsch, transport=httpx.MockTransport(antwort)))
    # das NAS bekommt keinen Schlüssel-Kopf
    with pytest.raises(fragen.KiAbgelehnt):
        list(fragen.antworten("Wie?", q, "http://ki", transport=httpx.MockTransport(antwort)))
    assert gesehen["kopf"] is None and gesehen["body"]["max_tokens"] == fragen.MAX_ANTWORT_TOKEN


def test_gpu_bereit_und_pruefen():
    r = fragen.gpu_rechner({"gpu_ki_url": "http://pc:8093", "gpu_ki_schluessel": "k"})

    def pc(schluessel_ok=True, gesund=200):
        def f(request):
            if request.url.path == "/health":
                return httpx.Response(gesund, json={"status": "ok"})
            ok = request.headers.get("authorization") == "Bearer k" and schluessel_ok
            return httpx.Response(200 if ok else 401, json={"data": []})
        return httpx.MockTransport(f)

    def weg(request):
        raise httpx.ConnectError("aus")
    assert fragen.gpu_bereit(r, transport=pc()) is True
    assert fragen.gpu_bereit(r, transport=httpx.MockTransport(weg)) is False
    assert fragen.gpu_pruefen(r, transport=pc())[0] is True
    ok, meldung = fragen.gpu_pruefen(r, transport=pc(schluessel_ok=False))
    assert not ok and "Schlüssel" in meldung
    ok, meldung = fragen.gpu_pruefen(r, transport=httpx.MockTransport(weg))
    assert not ok and "Nicht erreichbar" in meldung


def test_web_frage_gpu_und_rueckfall_aufs_nas(web, monkeypatch):
    c = web["c"]
    (web["notizen"] / "Nebenkosten.md").write_text("Nachzahlung 2025: 112,30 Euro", encoding="utf-8")
    e = config.lade_einstellungen()
    e.update(gpu_ki_url="http://192.168.1.50:8093", gpu_ki_schluessel="k")
    config.speichere_einstellungen(e)
    monkeypatch.setattr(fragen, "belegung", fragen.Belegung())
    monkeypatch.setattr(fragen, "gpu_bereit", lambda r, **kw: True)
    gefragt = []

    def ki_antwort(frage, quellen, rechner, **kw):
        gefragt.append(rechner.name)
        if rechner.name == "gpu" and ausfall[0]:
            raise ausfall[0]("weg")
        yield "112,30 Euro [Q1]"
    ausfall = [None]
    monkeypatch.setattr(fragen, "antworten", ki_antwort)
    z = _zeilen(c.post("/api/notizen/frage", json={"frage": "Wie hoch war die Nachzahlung?"}, headers=ORIGIN))
    assert z[0]["rechner"] == "gpu" and z[-1]["fertig"] and z[-1]["rechner"] == "gpu" and gefragt == ["gpu"]
    assert 'data-gpu="1"' in c.get("/notizen").text
    # PC fällt vor dem ersten Wort aus → Hinweis, neue Quellen fürs NAS, Antwort vom NAS
    for fehler, text in ((ki.KiNichtErreichbar, "antwortet gerade nicht"), (fragen.KiAbgelehnt, "Schlüssel")):
        gefragt.clear()
        ausfall[0] = fehler
        z = _zeilen(c.post("/api/notizen/frage", json={"frage": "Wie hoch war die Nachzahlung?"}, headers=ORIGIN))
        assert gefragt == ["gpu", "nas"]
        assert [k for x in z for k in x if k in ("quellen", "wechsel")] == ["quellen", "wechsel", "quellen"]
        assert text in z[1]["wechsel"] and z[2]["rechner"] == "nas"
        assert "".join(x.get("t", "") for x in z) == "112,30 Euro [Q1]" and z[-1]["rechner"] == "nas"
    # PC aus (Probe schlägt fehl) → gleich das NAS, ohne Wechsel-Hinweis
    gefragt.clear()
    monkeypatch.setattr(fragen, "gpu_bereit", lambda r, **kw: False)
    z = _zeilen(c.post("/api/notizen/frage", json={"frage": "Wie hoch war die Nachzahlung?"}, headers=ORIGIN))
    assert gefragt == ["nas"] and z[0]["rechner"] == "nas" and not any("wechsel" in x for x in z)


def test_web_gpu_einstellungen(web, monkeypatch, caplog):
    c = web["c"]
    assert "Aus – Fragen und Einordnen rechnet die KI auf dem NAS" in c.get("/einstellungen").text
    assert config.lade_einstellungen()["gpu_einordnen"] is True             # Standard: an (wirkt erst mit Adresse)
    assert c.post("/einstellungen/gpu", data={"gpu_url": "http://pc:8093"}).status_code == 403   # fremde Herkunft
    r = c.post("/einstellungen/gpu", data={"gpu_url": "http://pc:8093/pfad"}, headers=ORIGIN)
    assert r.status_code == 400 and "ohne Pfad" in r.text
    r = c.post("/einstellungen/gpu", data={"gpu_url": "192.168.1.50:8093", "gpu_schluessel": "geheim-schluessel"},
               headers=ORIGIN)
    assert r.status_code == 303
    e = config.lade_einstellungen()
    assert e["gpu_ki_url"] == "http://192.168.1.50:8093" and e["gpu_ki_schluessel"] == "geheim-schluessel"
    seite = c.get("/einstellungen").text
    assert "http://192.168.1.50:8093" in seite and "Schlüssel gespeichert" in seite and "geheim-schluessel" not in seite
    # leerer Schlüssel = behalten
    c.post("/einstellungen/gpu", data={"gpu_url": "http://192.168.1.51:8093", "gpu_schluessel": ""}, headers=ORIGIN)
    assert config.lade_einstellungen()["gpu_ki_schluessel"] == "geheim-schluessel"
    monkeypatch.setattr(fragen, "gpu_pruefen", lambda r, **kw: (True, "Verbunden – Test"))
    import gpu
    wache = []
    monkeypatch.setattr(gpu, "wache_fragen", lambda r, **kw: wache.append(r.url) or {"frei": False, "auslastung": 73})
    # ohne Häkchen: nur Fragen, die Wache wird nicht gefragt
    assert config.lade_einstellungen()["gpu_einordnen"] is False
    seite = c.post("/einstellungen/gpu/pruefen", headers=ORIGIN).text
    assert "Verbunden – Test" in seite and "Spielschutz bereit" not in seite and wache == []
    assert 'name="gpu_einordnen" value="1" >' in seite
    # mit Häkchen: Einordnen über den PC, „Verbindung prüfen“ fragt auch den Spielschutz
    c.post("/einstellungen/gpu", data={"gpu_url": "http://192.168.1.51:8093", "gpu_einordnen": "1"}, headers=ORIGIN)
    e = config.lade_einstellungen()
    assert e["gpu_einordnen"] is True and e["gpu_ki_schluessel"] == "geheim-schluessel"
    with caplog.at_level("INFO", logger="ablage"):
        seite = c.post("/einstellungen/gpu/pruefen", headers=ORIGIN).text
    assert "belegt (73 % ausgelastet)" in seite and wache == ["http://192.168.1.51:8093"]
    assert "Fragen und das Einordnen neuer Dokumente rechnet der PC" in seite and "bisher 0 Dokumente" in seite
    assert "auf dem NAS, weil" not in seite
    assert any(r.getMessage().startswith("gpu_pruefen ki=1 einordnen=1 wache=belegt grund=- auslastung=73")
               for r in caplog.records)
    # Dokumente, die das NAS statt des PCs eingeordnet hat (PC aus oder belegt), stehen mit in der Karte
    web["db"].zaehle("einordnen_gpu")
    web["db"].zaehle("einordnen_nas")
    web["db"].zaehle("einordnen_nas")
    seite = c.get("/einstellungen").text
    assert "bisher 1 Dokument dort eingeordnet, 2 auf dem NAS, weil der PC aus oder belegt war" in seite
    assert "Spiel-Stream zum Fernseher" in seite
    assert 'name="gpu_einordnen" value="1" checked' in seite
    # Adresse leer = aus, Schlüssel weg
    c.post("/einstellungen/gpu", data={"gpu_url": ""}, headers=ORIGIN)
    e = config.lade_einstellungen()
    assert e["gpu_ki_url"] == "" and e["gpu_ki_schluessel"] == ""
    assert 'data-gpu="0"' in c.get("/notizen").text
