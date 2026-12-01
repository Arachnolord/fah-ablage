# ============================================================================
# Erdacht und programmiert von Fabian Hammer.
# (c) 2026 Fabian Hammer - Alle Rechte vorbehalten. Geistiges Eigentum.
# ============================================================================
"""Einordnen über den GPU-PC (seit 2.3) – mit Spielschutz, sonst wie bisher auf dem NAS.

Der PC (tools/gpu-pc) ist zugleich ein Spiele-PC. Fragen an die KI sind kurz und vom Nutzer gewollt; das Einordnen
läuft im Hintergrund und eilt nicht. Deshalb ordnet der Arbeiter ein Dokument nur dann auf dem PC ein, wenn
- unter Einstellungen die Adresse eingetragen und „Auch Dokumente über den GPU-PC einordnen“ an ist,
- der KI-Dienst antwortet (GET /health) und
- die Wache auf dem PC (tools/gpu-pc/wache.ps1, Port der KI + 1) meldet: Grafikkarte frei – kein Spiel, kein anderes
  KI-Programm (z. B. FAH-Musik), genug Grafikspeicher.
Antwortet die Wache nicht oder meldet sie „belegt“, ordnet das NAS ein. Fällt der PC mitten im Einordnen aus, rechnet
dasselbe Dokument sofort das NAS, und der PC wird einige Minuten nicht mehr gefragt.

Seit 2.3.1 nennt die Wache auch den Grund (Stream zum Fernseher, Steam-Spiel, ein Programm auf der Grafikkarte,
Auslastung, Speicher) – auch leichte Spiele, die die Karte kaum auslasten, gelten so als „belegt“. Jede Entscheidung
steht als Zahlenzeile im Log („gpu_wahl …“), die Wache schreibt dazu auf dem PC wache.log.

Logs nur Zahlen und Stichwörter – nie Text, Dateinamen oder Absender.
"""
import dataclasses
import logging
import re
import threading
import time
from urllib.parse import urlsplit, urlunsplit

import httpx

import fragen

EINORDNEN_TIMEOUT = 120      # s, inkl. Modell neu laden, wenn der PC den Grafikspeicher freigegeben hatte
GILT_FREI = 20.0             # s: so lange gilt ein „frei“ der Wache (ein Import fragt sonst vor jedem Dokument)
GILT_BELEGT = 60.0           # s: so lange nach „belegt“/„nicht erreichbar“ nicht erneut fragen
AUSFALL_PAUSE = 300.0        # s: nach einem Ausfall mitten im Einordnen den PC so lange in Ruhe lassen
LOG_SPAETESTENS = 600.0      # s: gleiche Entscheidung trotzdem wieder ins Log (sonst nur bei Änderung)

# Gründe der Wache für „belegt“ (wache.ps1) – andere Wörter werden nicht übernommen.
GRUENDE = ("stream", "steam", "programm", "auslastung", "speicher")

log = logging.getLogger("ablage")


def wache_url(ki_url: str) -> str | None:
    """Die Wache lauscht auf dem Port nach dem KI-Dienst (8093 → 8094)."""
    try:
        teile = urlsplit(ki_url)
        port = teile.port or (443 if teile.scheme == "https" else 80)
        host = teile.hostname
    except ValueError:
        return None
    if not host or port >= 65535:
        return None
    host = f"[{host}]" if ":" in host else host
    return urlunsplit((teile.scheme, f"{host}:{port + 1}", "", "", ""))


def wache_fragen(r: fragen.Rechner, transport=None) -> dict | None:
    """{"frei": bool, "auslastung": %, "frei_mib": MiB} von der Wache – None, wenn sie nicht (richtig) antwortet."""
    url = wache_url(r.url)
    if not url:
        return None
    try:
        with httpx.Client(timeout=httpx.Timeout(5, connect=1.5), transport=transport) as c:
            a = c.get(url + "/frei", headers={"Authorization": f"Bearer {r.schluessel}"} if r.schluessel else {})
        if a.status_code != 200:
            return None
        d = a.json()
    except (httpx.HTTPError, ValueError):
        return None
    if not isinstance(d, dict) or not isinstance(d.get("frei"), bool):
        return None
    def zahl(k):
        v = d.get(k)
        return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    w = {"frei": d["frei"], "auslastung": zahl("auslastung"), "frei_mib": zahl("frei_mib")}
    if isinstance(d.get("grund"), str):                 # Wache ab 2.3.1: mit Grund und Einzelwerten
        w["gruende"] = [g for g in d["grund"].split(",") if g in GRUENDE]
        programm = d.get("programm") if isinstance(d.get("programm"), str) else ""
        w["programm"] = re.sub(r"[^\w .+-]", "", programm)[:40].strip()
        for k in ("programm_last", "stream", "steam", "gesamt", "eigen"):
            w[k] = zahl(k)
    return w


def _grund_text(g: str, w: dict) -> str:
    if g == "stream":
        return "ein Spiel-Stream läuft (Apollo/Moonlight)"
    if g == "steam":
        return "ein Steam-Spiel läuft"
    if g == "programm":
        name = f"„{w['programm']}“" if w.get("programm") else "ein Programm"
        last = f" zu {w['programm_last']} %" if w.get("programm_last") is not None else ""
        return f"{name} nutzt sie{last}"
    if g == "auslastung":
        return f"sie ist zu {w['auslastung']} % ausgelastet" if w.get("auslastung") is not None else "sie ist ausgelastet"
    if g == "speicher":
        return f"nur {w['frei_mib']} MB Grafikspeicher frei" if w.get("frei_mib") is not None else "zu wenig Grafikspeicher frei"
    return g


def wache_meldung(w: dict | None) -> tuple[bool, str]:
    """Für den Knopf „Verbindung prüfen“ in den Einstellungen."""
    if w is None:
        return False, ("Spielschutz nicht erreichbar – Dokumente ordnet weiter das NAS ein. Auf dem PC "
                       "tools/gpu-pc/einrichten.ps1 aus der Release-ZIP neu ausführen (richtet die Wache mit ein).")
    zahl = f" ({w['auslastung']} % ausgelastet)" if w.get("auslastung") is not None else ""
    if "gruende" in w:                                   # Wache ab 2.3.1
        if w["frei"]:
            return True, (f"Spielschutz bereit – die Grafikkarte ist gerade frei{zahl}, kein Spiel und kein Stream "
                          "erkannt. Dokumente ordnet der GPU-PC ein.")
        gruende = "; ".join(_grund_text(g, w) for g in w["gruende"]) or "belegt"
        return True, (f"Spielschutz bereit – die Grafikkarte ist gerade belegt: {gruende}. "
                      "Solange ordnet das NAS die Dokumente ein.")
    if w["frei"]:
        return True, f"Spielschutz bereit – die Grafikkarte ist gerade frei{zahl}, Dokumente ordnet der GPU-PC ein."
    return True, (f"Spielschutz bereit – die Grafikkarte ist gerade belegt{zahl}, z. B. durch ein Spiel. "
                  "Solange ordnet das NAS die Dokumente ein.")


def wache_logzeile(w: dict | None) -> str:
    """Nur Zahlen und Stichwörter (kein Programmname) – für das Docker-Log."""
    if w is None:
        return "wache=-"
    def z(k):
        v = w.get(k)
        return "-" if v is None else str(v)
    return (f"wache={'frei' if w['frei'] else 'belegt'} grund={','.join(w.get('gruende') or []) or '-'} "
            f"auslastung={z('auslastung')} frei_mib={z('frei_mib')} stream={z('stream')} steam={int(bool(w.get('steam')))} "
            f"programm_last={z('programm_last')}")


class Wahl:
    """Wo das nächste Dokument eingeordnet wird: Rechner des GPU-PCs oder None (= NAS)."""

    def __init__(self, einstellungen_fn, uhr=time.monotonic, bereit_fn=None, wache_fn=None):
        self.einstellungen = einstellungen_fn
        self.uhr = uhr
        self.bereit_fn = bereit_fn or fragen.gpu_bereit
        self.wache_fn = wache_fn or wache_fragen
        self._lock = threading.Lock()
        self._fuer, self._bis, self._frei = None, 0.0, False
        self._geloggt, self._geloggt_um = None, 0.0

    def _gpu_rechner(self) -> fragen.Rechner | None:
        e = self.einstellungen()
        if not e.get("gpu_einordnen", True):
            return None
        return fragen.gpu_rechner(e)

    def eingerichtet(self) -> bool:
        """GPU-PC eingetragen und „Auch Dokumente über den GPU-PC einordnen“ an (ob er gerade frei ist, egal)."""
        return self._gpu_rechner() is not None

    def rechner(self) -> fragen.Rechner | None:
        r = self._gpu_rechner()
        if r is None:
            return None
        r = dataclasses.replace(r, timeout=EINORDNEN_TIMEOUT)
        schluessel = (r.url, r.schluessel)
        with self._lock:
            if self._fuer == schluessel and self.uhr() < self._bis:
                return r if self._frei else None
        bereit = bool(self.bereit_fn(r))
        w = self.wache_fn(r) if bereit else None
        frei = bool(w and w["frei"])
        with self._lock:
            self._fuer, self._frei = schluessel, frei
            self._bis = self.uhr() + (GILT_FREI if frei else GILT_BELEGT)
        self._loggen(bereit, w, frei)
        return r if frei else None

    def _loggen(self, bereit: bool, w: dict | None, frei: bool) -> None:
        """Entscheidung als Zahlenzeile – bei Änderung sofort, sonst höchstens alle LOG_SPAETESTENS Sekunden."""
        stand = (frei, bereit, None if w is None else (w["frei"], tuple(w.get("gruende") or ())))
        jetzt = self.uhr()
        if stand == self._geloggt and jetzt - self._geloggt_um < LOG_SPAETESTENS:
            return
        self._geloggt, self._geloggt_um = stand, jetzt
        log.info("gpu_wahl rechner=%s ki=%d %s", "gpu" if frei else "nas", int(bereit), wache_logzeile(w))

    def ausfall(self) -> None:
        """Der PC hat mitten im Einordnen nicht geantwortet oder den Schlüssel abgelehnt."""
        with self._lock:
            self._frei, self._bis = False, self.uhr() + AUSFALL_PAUSE
