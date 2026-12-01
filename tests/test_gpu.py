# ============================================================================
# Erdacht und programmiert von Fabian Hammer.
# (c) 2026 Fabian Hammer - Alle Rechte vorbehalten. Geistiges Eigentum.
# ============================================================================
"""Einordnen über den GPU-PC (2.3): Wahl mit Spielschutz, Rückfall aufs NAS, Arbeiter, Einstellungen."""
from datetime import date
from pathlib import Path

import httpx
import pytest

import fragen
import gpu
import ki
from config import STANDARD_ARTEN
from db import Db
from extrakt import Ergebnis
from verarbeitung import Worker

GPU = {"gpu_ki_url": "http://192.168.1.50:8093", "gpu_ki_schluessel": "k", "gpu_einordnen": True}


class Uhr:
    def __init__(self):
        self.t = 1_800_000_000.0

    def __call__(self):
        return self.t


# ── Wache ────────────────────────────────────────────────────────────────
def test_wache_url_ist_port_plus_eins():
    assert gpu.wache_url("http://192.168.1.50:8093") == "http://192.168.1.50:8094"
    assert gpu.wache_url("http://pc.example.com") == "http://pc.example.com:81"
    assert gpu.wache_url("http://[fd00::5]:8093") == "http://[fd00::5]:8094"


def _wache(antwort=None, status=200, merke=None):
    def h(req):
        if merke is not None:
            merke.append(req)
        if isinstance(antwort, Exception):
            raise antwort
        return httpx.Response(status, json=antwort)
    return httpx.MockTransport(h)


def test_wache_fragen_liest_nur_gueltige_antworten():
    r = fragen.gpu_rechner(GPU)
    merke = []
    w = gpu.wache_fragen(r, transport=_wache({"frei": True, "auslastung": 8, "frei_mib": 13727}, merke=merke))
    assert w == {"frei": True, "auslastung": 8, "frei_mib": 13727}
    assert str(merke[0].url) == "http://192.168.1.50:8094/frei" and merke[0].headers["Authorization"] == "Bearer k"
    assert gpu.wache_fragen(r, transport=_wache({"fehler": "schluessel"}, status=401)) is None
    assert gpu.wache_fragen(r, transport=_wache({"frei": "ja"})) is None
    assert gpu.wache_fragen(r, transport=_wache(["frei"])) is None
    assert gpu.wache_fragen(r, transport=_wache(httpx.ConnectError("aus"))) is None
    assert gpu.wache_fragen(r, transport=_wache({"frei": False, "auslastung": "viel"}))["auslastung"] is None


def test_wache_meldung():
    assert gpu.wache_meldung(None)[0] is False and "einrichten.ps1" in gpu.wache_meldung(None)[1]
    ok, text = gpu.wache_meldung({"frei": False, "auslastung": 73, "frei_mib": 4000})
    assert ok and "belegt (73 % ausgelastet)" in text and "NAS" in text
    assert "frei (8 %" in gpu.wache_meldung({"frei": True, "auslastung": 8, "frei_mib": 9000})[1]


NEUE_WACHE = {"frei": False, "grund": "stream,programm,kaputt", "auslastung": 12, "frei_mib": 9000, "gesamt": 12,
              "eigen": 0, "stream": 1, "steam": 0, "programm": "Roblox<Player>", "programm_last": 14}


def test_wache_ab_2_3_1_nennt_gruende_und_einzelwerte():
    w = gpu.wache_fragen(fragen.gpu_rechner(GPU), transport=_wache(NEUE_WACHE))
    assert w["gruende"] == ["stream", "programm"]          # unbekannte Stichwörter fallen weg
    assert w["programm"] == "RobloxPlayer" and w["programm_last"] == 14 and w["stream"] == 1 and w["steam"] == 0
    ok, text = gpu.wache_meldung(w)
    assert ok and "belegt: ein Spiel-Stream läuft" in text and "„RobloxPlayer“ nutzt sie zu 14 %" in text and "NAS" in text
    frei = gpu.wache_fragen(fragen.gpu_rechner(GPU), transport=_wache(
        {**NEUE_WACHE, "frei": True, "grund": "", "stream": 0, "programm": "", "programm_last": 0, "auslastung": 8}))
    assert frei["gruende"] == [] and "frei (8 % ausgelastet), kein Spiel und kein Stream erkannt" in gpu.wache_meldung(frei)[1]
    steam = {**NEUE_WACHE, "grund": "steam,auslastung,speicher", "auslastung": 40, "frei_mib": 2100}
    text = gpu.wache_meldung(gpu.wache_fragen(fragen.gpu_rechner(GPU), transport=_wache(steam)))[1]
    assert "ein Steam-Spiel läuft" in text and "zu 40 % ausgelastet" in text and "nur 2100 MB Grafikspeicher frei" in text


def test_wache_logzeile_nur_zahlen_und_stichwoerter():
    w = gpu.wache_fragen(fragen.gpu_rechner(GPU), transport=_wache(NEUE_WACHE))
    zeile = gpu.wache_logzeile(w)
    assert zeile == "wache=belegt grund=stream,programm auslastung=12 frei_mib=9000 stream=1 steam=0 programm_last=14"
    assert "Roblox" not in zeile
    assert gpu.wache_logzeile(None) == "wache=-"
    assert gpu.wache_logzeile({"frei": True, "auslastung": 8, "frei_mib": 9000}).startswith("wache=frei grund=- auslastung=8")


# ── Wahl ─────────────────────────────────────────────────────────────────
class Pc:
    def __init__(self, an=True, frei=True):
        self.an, self.frei, self.bereit_n, self.wache_n = an, frei, 0, 0

    def bereit(self, r, **kw):
        self.bereit_n += 1
        return self.an

    def wache(self, r, **kw):
        self.wache_n += 1
        return None if self.frei is None else {"frei": self.frei, "auslastung": 5, "frei_mib": 9000}


def _wahl(e, pc, uhr):
    return gpu.Wahl(lambda: dict(e), uhr=uhr, bereit_fn=pc.bereit, wache_fn=pc.wache)


def test_wahl_nur_wenn_an_frei_und_eingeschaltet():
    uhr = Uhr()
    assert _wahl({}, Pc(), uhr).rechner() is None                                   # keine Adresse
    assert _wahl({**GPU, "gpu_einordnen": False}, Pc(), uhr).rechner() is None      # abgeschaltet
    assert _wahl(GPU, Pc(an=False), uhr).rechner() is None                          # PC aus
    assert _wahl(GPU, Pc(frei=False), uhr).rechner() is None                        # Spiel läuft
    assert _wahl(GPU, Pc(frei=None), uhr).rechner() is None                         # Wache fehlt → NAS
    r = _wahl(GPU, Pc(), uhr).rechner()
    assert r.url == "http://192.168.1.50:8093" and r.schluessel == "k" and r.timeout == gpu.EINORDNEN_TIMEOUT


def test_wahl_merkt_sich_das_ergebnis_eine_weile():
    uhr, pc = Uhr(), Pc()
    w = _wahl(GPU, pc, uhr)
    assert w.rechner() and w.rechner() and pc.wache_n == 1
    uhr.t += gpu.GILT_FREI + 1
    pc.frei = False                                     # jetzt wird gespielt
    assert w.rechner() is None and pc.wache_n == 2
    uhr.t += gpu.GILT_BELEGT - 5
    pc.frei = True
    assert w.rechner() is None and pc.wache_n == 2      # noch nicht wieder fragen
    uhr.t += 10
    assert w.rechner() is not None and pc.wache_n == 3


def test_wahl_schreibt_entscheidung_ins_log_nur_bei_aenderung(caplog):
    uhr, pc = Uhr(), Pc()
    w = _wahl(GPU, pc, uhr)
    with caplog.at_level("INFO", logger="ablage"):
        w.rechner()
        uhr.t += gpu.GILT_FREI + 1
        w.rechner()                                     # gleiche Entscheidung: keine neue Zeile
        uhr.t += gpu.GILT_FREI + 1
        pc.frei = False
        w.rechner()
        uhr.t += gpu.GILT_BELEGT + 1
        pc.an = False
        w.rechner()
    zeilen = [r.getMessage() for r in caplog.records if r.getMessage().startswith("gpu_wahl")]
    assert zeilen == ["gpu_wahl rechner=gpu ki=1 wache=frei grund=- auslastung=5 frei_mib=9000 stream=- steam=0 programm_last=-",
                      "gpu_wahl rechner=nas ki=1 wache=belegt grund=- auslastung=5 frei_mib=9000 stream=- steam=0 programm_last=-",
                      "gpu_wahl rechner=nas ki=0 wache=-"]
    assert pc.wache_n == 3                              # PC aus → Wache gar nicht erst fragen


def test_eingerichtet_heisst_adresse_und_haekchen():
    uhr = Uhr()
    assert _wahl(GPU, Pc(an=False), uhr).eingerichtet()
    assert not _wahl({**GPU, "gpu_einordnen": False}, Pc(), uhr).eingerichtet()
    assert not _wahl({}, Pc(), uhr).eingerichtet()


def test_wahl_nach_ausfall_ruhe_und_neue_adresse_fragt_sofort():
    uhr, pc = Uhr(), Pc()
    e = dict(GPU)
    w = gpu.Wahl(lambda: e, uhr=uhr, bereit_fn=pc.bereit, wache_fn=pc.wache)
    assert w.rechner()
    w.ausfall()
    uhr.t += gpu.AUSFALL_PAUSE - 1
    assert w.rechner() is None
    e["gpu_ki_url"] = "http://192.168.1.51:8093"         # andere Adresse eingetragen → gleich neu prüfen
    assert w.rechner().url == "http://192.168.1.51:8093"


# ── Arbeiter ─────────────────────────────────────────────────────────────
class FesteWahl:
    def __init__(self, r):
        self.r, self.ausfaelle = r, 0

    def rechner(self):
        return None if self.ausfaelle else self.r

    def eingerichtet(self):
        return self.r is not None

    def ausfall(self):
        self.ausfaelle += 1


def lies_fake(pfad, arbeit):
    return Ergebnis(text="Musterkasse Musterstadt, 12.11.2026 Beitragsbescheid", ablage_datei=Path(pfad), endung="pdf")


def ki_mit_protokoll(gpu_fehler=None):
    aufrufe = []

    def f(text, dateiname, arten, absender_bekannt, url, timeout=300, hinweise=None, zweiter_blick=None,
          schluessel=""):
        aufrufe.append({"url": url, "timeout": timeout, "schluessel": schluessel, "blick": zweiter_blick is not None})
        if gpu_fehler and "8093" in url:
            raise gpu_fehler
        return ki.Einordnung("Versicherungen", "Musterkasse", date(2026, 11, 12), "Beitragsbescheid", 0.95)
    f.aufrufe = aufrufe
    return f


@pytest.fixture
def umgebung(tmp_path):
    d = {n: tmp_path / n for n in ("eingang", "archiv", "daten")}
    for p in d.values():
        p.mkdir()
    d["db"] = Db(d["daten"] / "t.sqlite")
    d["uhr"] = Uhr()
    return d


def _worker(u, ki_fn, wahl, ki_ok=True):
    return Worker(u["db"], lambda: {"arten": STANDARD_ARTEN, "unsicher_schwelle": 0.75},
                  ki_fn=ki_fn, lies_fn=lies_fake, eingang=u["eingang"], archiv=u["archiv"], quellen=u["eingang"].parent,
                  daten=u["daten"], ki_url="http://nas-ki:8080", uhr=u["uhr"], heute=lambda: date(2026, 11, 12),
                  ki_ok_fn=lambda: ki_ok, gpu_wahl=wahl)


def _ein_dokument(w, u):
    (u["eingang"] / "scan.pdf").write_bytes(b"%PDF-1\n%%EOF\n")
    w.scan_eingang()
    u["uhr"].t += 60
    w.scan_eingang()


def _gpu_rechner():
    return gpu.Wahl(lambda: GPU, bereit_fn=lambda r: True, wache_fn=lambda r: {"frei": True}).rechner()


def test_arbeiter_ordnet_auf_dem_gpu_pc_ein(umgebung):
    u, kf = umgebung, ki_mit_protokoll()
    w = _worker(u, kf, FesteWahl(_gpu_rechner()))
    _ein_dokument(w, u)
    assert w.schritt() is True
    assert kf.aufrufe == [{"url": "http://192.168.1.50:8093", "timeout": gpu.EINORDNEN_TIMEOUT, "schluessel": "k",
                           "blick": False}]
    assert u["db"].zahlen()["abgelegt"] == 1
    st = w.status()
    assert st["ki_rechner"] == "gpu" and st["gpu_eingeordnet"] == 1


@pytest.mark.parametrize("fehler", [ki.KiNichtErreichbar("aus"), ki.KiAbgelehnt("401")])
def test_arbeiter_faellt_sofort_aufs_nas_zurueck(umgebung, fehler):
    u, kf = umgebung, ki_mit_protokoll(gpu_fehler=fehler)
    wahl = FesteWahl(_gpu_rechner())
    w = _worker(u, kf, wahl)
    _ein_dokument(w, u)
    assert w.schritt() is True
    assert [a["url"] for a in kf.aufrufe] == ["http://192.168.1.50:8093", "http://nas-ki:8080"]
    assert kf.aufrufe[1]["schluessel"] == "" and wahl.ausfaelle == 1
    assert u["db"].zahlen()["abgelegt"] == 1
    st = w.status()
    assert st["ki_rechner"] == "nas" and st["gpu_eingeordnet"] == 0 and st["nas_statt_gpu"] == 1


def test_unbrauchbare_gpu_antwort_zaehlt_als_versuch_wie_bisher(umgebung):
    u, kf = umgebung, ki_mit_protokoll(gpu_fehler=ki.KiFehler("kaputt"))
    wahl = FesteWahl(_gpu_rechner())
    w = _worker(u, kf, wahl)
    _ein_dokument(w, u)
    w.schritt()
    assert len(kf.aufrufe) == 1 and wahl.ausfaelle == 0 and u["db"].zahlen()["abgelegt"] == 0
    assert u["db"].naechster(jetzt=10**12)["versuche"] == 1


def test_ohne_gpu_wie_bisher_nas_und_nas_aus_heisst_pause(umgebung):
    u, kf = umgebung, ki_mit_protokoll()
    w = _worker(u, kf, FesteWahl(None), ki_ok=False)
    _ein_dokument(w, u)
    assert w.schritt() is False and kf.aufrufe == [] and w.status()["ki_pause"]


def test_gpu_frei_genuegt_auch_wenn_die_nas_ki_gerade_startet(umgebung):
    u, kf = umgebung, ki_mit_protokoll()
    w = _worker(u, kf, FesteWahl(_gpu_rechner()), ki_ok=False)
    _ein_dokument(w, u)
    assert w.schritt() is True and kf.aufrufe[0]["url"].endswith(":8093")


def test_zweiter_blick_rechnet_auch_auf_dem_gpu_pc(umgebung):
    u = umgebung
    kf = ki_mit_protokoll()
    erst = _worker(u, lambda *a, **k: ki.Einordnung("Sonstiges", "Musterkasse", date(2026, 11, 12), "Brief", 0.2),
                   FesteWahl(None))
    _ein_dokument(erst, u)
    erst.schritt()
    dok = u["db"].suche()[0][0]
    assert dok["unsicher"] == 1
    w = _worker(u, kf, FesteWahl(_gpu_rechner()))
    w.blick_ki(dok["id"])
    assert kf.aufrufe and kf.aufrufe[0]["blick"] and kf.aufrufe[0]["url"].endswith(":8093")


def test_standard_wahl_ohne_gpu_eintrag_fragt_niemanden(umgebung):
    u, kf = umgebung, ki_mit_protokoll()
    w = Worker(u["db"], lambda: {"arten": STANDARD_ARTEN, "unsicher_schwelle": 0.75}, ki_fn=kf, lies_fn=lies_fake,
               eingang=u["eingang"], archiv=u["archiv"], quellen=u["eingang"].parent, daten=u["daten"],
               ki_url="http://nas-ki:8080", uhr=u["uhr"], heute=lambda: date(2026, 11, 12), ki_ok_fn=lambda: True)
    _ein_dokument(w, u)
    assert w.schritt() is True and kf.aufrufe[0]["url"] == "http://nas-ki:8080"
    assert w.status()["nas_statt_gpu"] == 0           # kein GPU-PC eingetragen: kein „statt“
