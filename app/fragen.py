# ============================================================================
# Erdacht und programmiert von Fabian Hammer.
# (c) 2026 Fabian Hammer - Alle Rechte vorbehalten. Geistiges Eigentum.
# ============================================================================
"""KI-Fragen an Notizen und Dokumente (seit 2.1) – nur mit lokaler KI, nichts geht ins Internet.

Ablauf: Stichwörter aus der Frage → Volltextsuche (ein Treffer genügt, sortiert nach Rang) in den Notizen und in
der Ablage → die passendsten Stellen als nummerierte Quellen [Q1] … an das Sprachmodell → die Antwort kommt
Stück für Stück zurück und verweist auf die Quellen.

Gerechnet wird auf dem NAS (2 Kerne, Minuten) oder – seit 2.2, wenn in den Einstellungen eingetragen und erreichbar –
auf einem PC mit Grafikkarte im Heimnetz (Sekunden). Der PC bekommt mehr und längere Quellen, weil er sie in
Sekunden liest; antwortet er nicht, rechnet wie bisher das NAS.

Logs nur Zahlen (Anzahl Quellen, Längen, ms) – nie Frage, Antwort oder Inhalte.
"""
import json
import re
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from itertools import zip_longest
from datetime import date

import httpx

from ki import KiFehler, KiNichtErreichbar

MAX_FRAGE = 500
MAX_NOTIZEN = 3
MAX_DOKUMENTE = 3
MAX_JE_QUELLE = 1000          # Zeichen je Quelle
MAX_QUELLEN_ZEICHEN = 4000    # alle Quellen zusammen: 1100–1800 Token (Briefe mit vielen Zahlen brauchen mehr)
# Gemessen am NAS 30.11.2026 (2 Kerne): Einlesen ~12 Token/s, Schreiben ~2 Token/s → 4000 Zeichen ≈ 1,5–2,5 min bis zum
# ersten Wort, dazu 1–2 min Antwort. Mit 6000 Zeichen waren es 3–4 min bis zum ersten Wort.
MAX_ANTWORT_TOKEN = 300
STUECK = 350                  # Ausschnitte werden aus Stücken dieser Länge gewählt


@dataclass(frozen=True)
class Rechner:
    """Wo die KI rechnet und wie viel Quellen-Text sie dort in vertretbarer Zeit liest."""
    name: str                        # "nas" | "gpu"
    url: str
    schluessel: str = field(default="", repr=False)
    max_notizen: int = MAX_NOTIZEN
    max_dokumente: int = MAX_DOKUMENTE
    max_je_quelle: int = MAX_JE_QUELLE
    max_gesamt: int = MAX_QUELLEN_ZEICHEN
    max_antwort: int = MAX_ANTWORT_TOKEN
    timeout: float = 600             # bis zum ersten Wort und zwischen zwei Stücken


def nas_rechner(url: str) -> Rechner:
    return Rechner("nas", url)


# GPU-PC (llama.cpp mit CUDA, dasselbe Modell): liest Tausende Token je Sekunde → 3× so viel Quellen-Text, längere
# Antworten. 12 000 Zeichen ≈ 4 000–5 000 Token, passt mit Antwort in den Kontext von 12 288 Token (tools/gpu-pc).
GPU_NOTIZEN, GPU_DOKUMENTE, GPU_JE_QUELLE, GPU_GESAMT, GPU_ANTWORT = 5, 5, 2500, 12000, 600
GPU_TIMEOUT = 120                    # inkl. Modell neu laden, wenn der PC den Grafikspeicher freigegeben hatte
URL_MUSTER = re.compile(r"^https?://[A-Za-z0-9.\-\[\]:]+$")


def gpu_url_pruefen(roh: str) -> str | None:
    """Adresse aus den Einstellungen: nur http(s)://Rechner[:Port], ohne Pfad. "" = aus, None = ungültig."""
    u = (roh or "").strip().rstrip("/")
    if not u:
        return ""
    if "://" not in u:
        u = "http://" + u
    return u if URL_MUSTER.match(u) and len(u) <= 120 else None


def gpu_rechner(einstellungen: dict) -> Rechner | None:
    url = gpu_url_pruefen(str(einstellungen.get("gpu_ki_url") or ""))
    if not url:
        return None
    return Rechner("gpu", url, str(einstellungen.get("gpu_ki_schluessel") or ""), GPU_NOTIZEN, GPU_DOKUMENTE,
                   GPU_JE_QUELLE, GPU_GESAMT, GPU_ANTWORT, GPU_TIMEOUT)


def _kopf(r: Rechner) -> dict:
    return {"Authorization": f"Bearer {r.schluessel}"} if r.schluessel else {}


def gpu_bereit(r: Rechner, transport=None) -> bool:
    """Schnelle Probe vor jeder Frage: Ist der PC an und der Dienst da? Höchstens ~2 s – sonst gleich das NAS."""
    try:
        with httpx.Client(timeout=httpx.Timeout(2, connect=1.5), transport=transport) as c:
            return c.get(r.url + "/health").status_code == 200
    except httpx.HTTPError:
        return False


def gpu_pruefen(r: Rechner, transport=None) -> tuple[bool, str]:
    """Für den Knopf in den Einstellungen: erreichbar UND Schlüssel richtig? (ok, Meldung für den Nutzer)"""
    try:
        with httpx.Client(timeout=httpx.Timeout(5, connect=3), transport=transport) as c:
            if c.get(r.url + "/health").status_code != 200:
                return False, "Der Dienst antwortet, ist aber noch nicht bereit. In einer Minute noch einmal prüfen."
            a = c.get(r.url + "/v1/models", headers=_kopf(r))
    except httpx.HTTPError:
        return False, ("Nicht erreichbar. Ist der PC an, die Adresse richtig und der Dienst eingerichtet "
                       "(tools/gpu-pc/einrichten.ps1)?")
    if a.status_code == 401:
        return False, "Erreichbar, aber der Schlüssel passt nicht. Schlüssel aus schluessel.txt auf dem PC eintragen."
    if a.status_code != 200:
        return False, f"Erreichbar, aber der Dienst meldet HTTP {a.status_code}."
    return True, "Verbunden – Fragen rechnet jetzt der GPU-PC, solange er an ist."


class Belegung:
    """Eine Frage nach der anderen: die KI rechnet auf 2 Kernen, zwei gleichzeitig würden beide nur langsamer.
    Bricht der Browser mitten in einer Antwort ab, gibt sich die Belegung spätestens nach `max_s` selbst frei."""

    def __init__(self, max_s: float = 900, uhr=time.monotonic):
        self._lock, self._wer, self._seit, self.max_s, self.uhr = threading.Lock(), None, 0.0, max_s, uhr

    def belegen(self) -> object | None:
        """Marke bei Erfolg, sonst None (eine andere Frage läuft)."""
        with self._lock:
            if self._wer is not None and self.uhr() - self._seit < self.max_s:
                return None
            self._wer, self._seit = object(), self.uhr()
            return self._wer

    def freigeben(self, marke) -> None:
        with self._lock:
            if self._wer is marke:                 # eine verwaiste alte Frage gibt nie die neue frei
                self._wer = None


belegung = Belegung()


class KiAbgelehnt(KiFehler):
    """Der GPU-PC lehnt den Schlüssel ab (401/403) – Einstellung falsch, nicht die Frage."""

STOPPWOERTER = set("""
aber alle allem allen aller alles als also am an ans auch auf aus bei beim bin bis bist bitte da dabei damit dann
das dass dem den denn der des dessen die dies diese diesem diesen dieser dieses doch dort du durch ein eine einem
einen einer eines er es etwa euch euer für gab gibt hab habe haben hat hatte hatten hier hin ich ihm ihn ihnen
ihr ihre im in ins ist ja jetzt kann kannst kein keine können man mein meine meinem meinen meiner meines mich mir
mit muss musste nach nicht noch nun nur ob oder ohne sein seine sich sie sind so soll sollte steht über um und uns
unser unter viel vom von vor war waren warum was weil welche welcher welches wenn wer werden wie wieviel wieviele
viele wird wo woher wohin wurde wurden zu zum zur zwischen sag sage zeig zeige finde gefunden steht stehen
denn eigentlich genau gerade schon sehr letzte letzten letzter letztes nächste nächsten
hoch hohe hoher hohen hohes wann kam kamen kommt groß große großer gross lang lange teuer wem wen wessen wieso weshalb
welchem welchen weiß weiss fürs vorm übers neueste neuesten neuester neuestes aktuell aktuelle aktuellen aktueller
aktuelles jüngste jüngsten jüngster zuletzt zuletzte erste ersten erster bekam bekommen bekomme
""".split())
# „die letzte Gehaltsabrechnung“ heißt die neueste – nicht die mit dem besten Suchrang (live 30.11.2026: 138 Lohnzettel über
# 9 Jahre, der neueste stand nach Rang auf Platz 115; die KI am NAS liest 3)
NEUESTE = set("""
letzte letzten letzter letztes neueste neuesten neuester neuestes aktuell aktuelle aktuellen aktueller aktuelles
jüngste jüngsten jüngster zuletzt
""".split())

SYSTEM = ("Du beantwortest Fragen zu den privaten Notizen und Dokumenten des Nutzers. Nutze ausschließlich die "
          "mitgegebenen Quellen. Steht die Antwort nicht darin, sag das ehrlich in einem Satz. Antworte kurz, sachlich "
          "und auf Deutsch, ohne Einleitung. Belege jede Aussage mit ihrer Quelle in eckigen Klammern, z. B. [Q2].")


def stichwoerter(frage: str) -> list[str]:
    """Suchwörter aus einer Frage in Alltagssprache: ohne Füllwörter, Zahlen bleiben (Jahre, Beträge)."""
    aus = []
    for w in re.findall(r"\w+", (frage or "").lower(), flags=re.UNICODE):
        if w in STOPPWOERTER or w in aus:
            continue
        if len(w) < 3 and not (w.isdigit() and len(w) >= 2):
            continue
        aus.append(w)
    return aus[:10]


def will_neueste(frage: str) -> bool:
    """Fragt die Frage nach dem neuesten Brief („letzte“, „aktuelle“, „zuletzt“ …)?"""
    return any(w in NEUESTE for w in re.findall(r"\w+", (frage or "").lower(), flags=re.UNICODE))


def falten(s: str) -> str:
    """So, wie der Volltextindex Wörter speichert: klein, ohne Akzente („März“ → „marz“)."""
    return "".join(c for c in unicodedata.normalize("NFKD", (s or "").lower()) if not unicodedata.combining(c))


@dataclass
class Gruppe:
    """Was im Index für EIN Wort der Frage zählt: das Wort selbst (als Wortanfang), längere Wörter des Bestands, die
    darauf enden („steuerbescheid“ → „einkommensteuerbescheid“) – oder, wenn es das Wort so nicht gibt, ein Teil davon
    („mobilfunkvertrag“ → „mobilfunk“ + „vertrag“, dann je mit halbem Gewicht)."""
    begriffe: list[str]
    gewicht: float = 1.0
    zahl: bool = False


MIN_ZERLEGEN, MIN_KOPF, MIN_VORN = 8, 4, 3


def _vorderteil(vorn: str, index) -> str | None:
    """„krankenkassen“ → „krankenkasse“: das Bestimmungswort, auch ohne Fugen-s/-n/-en/-es/-e."""
    kandidaten = [vorn]
    if vorn[-1:] in ("s", "n", "e"):
        kandidaten.append(vorn[:-1])
    if vorn[-2:] in ("en", "es"):
        kandidaten.append(vorn[:-2])
    return next((k for k in kandidaten if len(k) >= MIN_VORN and index.kennt_praefix(k)), None)


def suchgruppen(woerter: list[str], index) -> list[Gruppe]:
    """Wörter der Frage → Suchgruppen für einen Index (Notizen oder Ablage, je eigener Wortschatz)."""
    aus = []
    for roh in woerter:
        w = falten(roh)
        if w.isdigit():
            aus.append(Gruppe([w], 1.0, True))
            continue
        begriffe = [w]
        if len(w) >= 6:
            begriffe += index.endend_auf(w, 10)
        if len(begriffe) > 1 or len(w) < MIN_ZERLEGEN or index.kennt_praefix(w):
            aus.append(Gruppe(begriffe))
            continue
        # Das Wort gibt es so nicht: das längste bekannte Grundwort hinten, dazu das Bestimmungswort vorn
        for i in range(MIN_VORN, len(w) - MIN_KOPF + 1):
            kopf = w[i:]
            if index.kennt_praefix(kopf):
                vorn = _vorderteil(w[:i], index)
                aus.append(Gruppe([kopf], 0.5))
                if vorn:
                    aus.append(Gruppe([vorn], 0.5))
                break
        else:
            aus.append(Gruppe(begriffe))          # nichts Bekanntes: findet eben nichts
    return aus


_LINK_ANZEIGE = re.compile(r"!?\[\[[^\]|\n]*\|([^\]\n]*)\]\]")
_LINK = re.compile(r"!?\[\[([^\]\n]*)\]\]")


def klartext(text: str) -> str:
    """Notiz-Links für die KI lesbar: [[dok:12|2026-06-20 Nebenkosten]] → „2026-06-20 Nebenkosten“, [[Haus#Heizung]] → „Haus“.
    Sonst schreibt die KI womöglich „dok:12“ in die Antwort."""
    text = _LINK_ANZEIGE.sub(lambda m: m[1].strip(), text or "")
    return _LINK.sub(lambda m: "Dokument" if re.fullmatch(r"dok:\d+", m[1].strip()) else m[1].split("#")[0].strip(), text)


def _alle_begriffe(gruppen: list[Gruppe]) -> list[str]:
    return list(dict.fromkeys(b for g in gruppen for b in g.begriffe))


def _ordnen(kandidaten: list[dict], schluessel, gruppen: list[Gruppe], ids_fn, neueste: bool = False) -> list[dict]:
    """Kandidaten (nach Suchrang) neu ordnen: wer mehr Wörter der Frage trifft, zuerst; bei gleich vielen auf Wunsch
    („letzte“) der neueste Brief, sonst der Suchrang. Nur eine Jahreszahl getroffen zählt nicht, wenn die Frage mehr
    hergibt – sonst kämen zu „Nebenkosten 2025“ alle Briefe aus 2025 mit (langsamer und ablenkend für die KI)."""
    punkte: dict = {}
    inhalt: set = set()
    for g in gruppen:
        for k in ids_fn(g.begriffe):
            punkte[k] = punkte.get(k, 0.0) + g.gewicht
            if not g.zahl:
                inhalt.add(k)
    mit_inhalt = any(not g.zahl for g in gruppen)
    aus = [k for k in kandidaten if not mit_inhalt or schluessel(k) in inhalt]
    if neueste:
        aus.sort(key=lambda k: k.get("datum") or "", reverse=True)     # stabil: bei gleichem Datum bleibt der Rang
    aus.sort(key=lambda k: -punkte.get(schluessel(k), 0.0))
    return aus


def ausschnitt(text: str, woerter: list[str], max_zeichen: int = MAX_JE_QUELLE) -> str:
    """Die Stellen eines Textes mit den meisten Stichwörtern, in ursprünglicher Reihenfolge, höchstens max_zeichen."""
    text = (text or "").strip()
    if len(text) <= max_zeichen:
        return text
    stuecke, rest = [], text
    while rest:
        if len(rest) <= STUECK:
            stuecke.append(rest)
            break
        schnitt = max(rest.rfind("\n", 0, STUECK), rest.rfind(" ", 0, STUECK))
        schnitt = schnitt if schnitt > STUECK // 2 else STUECK
        stuecke.append(rest[:schnitt])
        rest = rest[schnitt:]
    klein = [falten(s) for s in stuecke]
    gefaltet = [falten(w) for w in woerter]
    wertung = [sum(k.count(w) for w in gefaltet) for k in klein]
    reihenfolge = sorted(range(len(stuecke)), key=lambda i: (-wertung[i], i))
    gewaehlt, laenge = [], 0
    for i in reihenfolge:
        if laenge + len(stuecke[i]) > max_zeichen:
            continue
        gewaehlt.append(i)
        laenge += len(stuecke[i])
    gewaehlt.sort()
    aus, vorher = [], -1
    for i in gewaehlt:
        if vorher >= 0 and i != vorher + 1:
            aus.append(" … ")
        aus.append(stuecke[i].strip())
        vorher = i
    return (" … " if gewaehlt and gewaehlt[0] > 0 else "") + " ".join(aus).strip()


@dataclass
class Quelle:
    nr: int
    typ: str                 # "notiz" | "dok"
    ziel: str                # Notiz: Pfad (…/Name.md), Dokument: ID
    titel: str
    info: str = ""           # Dokument: Absender · Datum
    text: str = field(default="", repr=False)

    def fuer_web(self) -> dict:
        return {"nr": self.nr, "typ": self.typ, "ziel": self.ziel, "titel": self.titel, "info": self.info}


def quellen_suchen(frage: str, notizen, db, rechner: Rechner | None = None) -> list[Quelle]:
    """Die passendsten Notizen und Dokumente zur Frage, mit Ausschnitt, gekürzt auf das Zeichen-Budget des Rechners."""
    r = rechner or nas_rechner("")
    woerter = stichwoerter(frage)
    if not woerter:
        return []
    neueste = will_neueste(frage)
    notizen_q: list[Quelle] = []
    gruppen = suchgruppen(woerter, notizen)
    begriffe = _alle_begriffe(gruppen)
    treffer = _ordnen(notizen.volltext_rang(begriffe, 200), lambda n: n["pfad"], gruppen, notizen.volltext_ids)
    for n in treffer[:r.max_notizen]:
        notizen_q.append(Quelle(0, "notiz", n["pfad"], n["name"], "", ausschnitt(klartext(n["text"]), woerter + begriffe, r.max_je_quelle)))
    gruppen = suchgruppen(woerter, db)
    begriffe = _alle_begriffe(gruppen)
    treffer = _ordnen(db.volltext_rang(begriffe, 1000, mit_text=False), lambda d: d["id"], gruppen, db.volltext_ids, neueste)
    dok_q: list[Quelle] = []
    for d in treffer[:r.max_dokumente]:
        tag = d.get("datum") or ""
        info = " · ".join(x for x in (d.get("absender") or "", _datum_de(tag)) if x)
        dok_q.append(Quelle(0, "dok", str(d["id"]), d.get("titel") or "Dokument", info,
                            ausschnitt(db.text(d["id"]) or "", woerter + begriffe, r.max_je_quelle)))
    # abwechselnd Notiz und Dokument – sonst bliebe bei knappem Budget für die Briefe nichts übrig
    funde = [q for paar in zip_longest(notizen_q, dok_q) for q in paar if q]
    aus, summe = [], 0
    for q in funde:
        rest = r.max_gesamt - summe
        if rest < 200:                    # ein paar Wörter helfen der KI nicht, kosten aber Zeit
            break
        q.text = q.text[:rest]
        summe += len(q.text)
        q.nr = len(aus) + 1
        aus.append(q)
    return aus


def _datum_de(iso: str) -> str:
    m = re.match(r"^(\d{4})-(\d\d)-(\d\d)", iso or "")
    return f"{m[3]}.{m[2]}.{m[1]}" if m else ""


def nachrichten(frage: str, quellen: list[Quelle], heute: date | None = None) -> list[dict]:
    heute = heute or date.today()
    teile = []
    for q in quellen:
        kopf = f"[Q{q.nr}] Notiz „{q.titel}“" if q.typ == "notiz" else f"[Q{q.nr}] Dokument „{q.titel}“ – {q.info}"
        teile.append(f"{kopf}\n{q.text or '(kein Text)'}")
    nutzer = (f"Heute ist der {heute:%d.%m.%Y}.\n\nQuellen:\n\n" + "\n\n".join(teile)
              + f"\n\nFrage: {frage.strip()}")
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": nutzer}]


def antworten(frage: str, quellen: list[Quelle], rechner: Rechner | str, transport=None):
    """Antwort der lokalen KI Stück für Stück (Generator). Wirft KiNichtErreichbar/KiFehler.
    `rechner`: ein Rechner oder (wie bis 2.1) nur die Adresse der KI auf dem NAS."""
    rech = rechner if isinstance(rechner, Rechner) else nas_rechner(rechner)
    body = {"model": "lokal", "messages": nachrichten(frage, quellen), "temperature": 0.2,
            "max_tokens": rech.max_antwort, "stream": True}
    # Bis das erste Wort kommt, kann es dauern: Die KI liest erst alle Quellen (oder legt gerade ein Dokument ab).
    zeit = httpx.Timeout(rech.timeout, connect=10 if rech.name == "nas" else 3)
    try:
        with httpx.Client(timeout=zeit, transport=transport) as c:
            with c.stream("POST", rech.url.rstrip("/") + "/v1/chat/completions", json=body, headers=_kopf(rech)) as r:
                if r.status_code >= 500:
                    raise KiNichtErreichbar(f"KI antwortet mit HTTP {r.status_code}")
                if r.status_code in (401, 403):
                    raise KiAbgelehnt(f"KI lehnt den Schlüssel ab (HTTP {r.status_code})")
                if r.status_code != 200:
                    raise KiFehler(f"KI antwortet mit HTTP {r.status_code}")
                for zeile in r.iter_lines():
                    if not zeile.startswith("data:"):
                        continue
                    daten = zeile[5:].strip()
                    if daten == "[DONE]":
                        return
                    try:
                        stueck = json.loads(daten)["choices"][0].get("delta", {}).get("content") or ""
                    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
                        continue
                    if stueck:
                        yield stueck
    except httpx.HTTPError as e:
        raise KiNichtErreichbar(f"KI nicht erreichbar ({type(e).__name__})") from None
