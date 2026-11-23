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
    (u["wurzel"] / nz.PAPIERKORB).mkdir()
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
