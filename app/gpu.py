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

Logs nur Zahlen – nie Text, Dateinamen oder Absender.
"""
import dataclasses
import threading
import time
from urllib.parse import urlsplit, urlunsplit

import httpx

import fragen

EINORDNEN_TIMEOUT = 120      # s, inkl. Modell neu laden, wenn der PC den Grafikspeicher freigegeben hatte
GILT_FREI = 20.0             # s: so lange gilt ein „frei“ der Wache (ein Import fragt sonst vor jedem Dokument)
GILT_BELEGT = 60.0           # s: so lange nach „belegt“/„nicht erreichbar“ nicht erneut fragen
AUSFALL_PAUSE = 300.0        # s: nach einem Ausfall mitten im Einordnen den PC so lange in Ruhe lassen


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
    return {"frei": d["frei"], "auslastung": zahl("auslastung"), "frei_mib": zahl("frei_mib")}


def wache_meldung(w: dict | None) -> tuple[bool, str]:
    """Für den Knopf „Verbindung prüfen“ in den Einstellungen."""
    if w is None:
        return False, ("Spielschutz nicht erreichbar – Dokumente ordnet weiter das NAS ein. Auf dem PC "
                       "tools/gpu-pc/einrichten.ps1 aus der Release-ZIP neu ausführen (richtet die Wache mit ein).")
    zahl = f" ({w['auslastung']} % ausgelastet)" if w.get("auslastung") is not None else ""
    if w["frei"]:
        return True, f"Spielschutz bereit – die Grafikkarte ist gerade frei{zahl}, Dokumente ordnet der GPU-PC ein."
    return True, (f"Spielschutz bereit – die Grafikkarte ist gerade belegt{zahl}, z. B. durch ein Spiel. "
                  "Solange ordnet das NAS die Dokumente ein.")


class Wahl:
    """Wo das nächste Dokument eingeordnet wird: Rechner des GPU-PCs oder None (= NAS)."""

    def __init__(self, einstellungen_fn, uhr=time.monotonic, bereit_fn=None, wache_fn=None):
        self.einstellungen = einstellungen_fn
        self.uhr = uhr
        self.bereit_fn = bereit_fn or fragen.gpu_bereit
        self.wache_fn = wache_fn or wache_fragen
        self._lock = threading.Lock()
        self._fuer, self._bis, self._frei = None, 0.0, False

    def rechner(self) -> fragen.Rechner | None:
        e = self.einstellungen()
        if not e.get("gpu_einordnen", True):
            return None
        r = fragen.gpu_rechner(e)
        if r is None:
            return None
        r = dataclasses.replace(r, timeout=EINORDNEN_TIMEOUT)
        schluessel = (r.url, r.schluessel)
        with self._lock:
            if self._fuer == schluessel and self.uhr() < self._bis:
                return r if self._frei else None
        frei = bool(self.bereit_fn(r)) and bool((w := self.wache_fn(r)) and w["frei"])
        with self._lock:
            self._fuer, self._frei = schluessel, frei
            self._bis = self.uhr() + (GILT_FREI if frei else GILT_BELEGT)
        return r if frei else None

    def ausfall(self) -> None:
        """Der PC hat mitten im Einordnen nicht geantwortet oder den Schlüssel abgelehnt."""
        with self._lock:
            self._frei, self._bis = False, self.uhr() + AUSFALL_PAUSE
