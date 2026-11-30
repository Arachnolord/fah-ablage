# ============================================================================
# Erdacht und programmiert von Fabian Hammer.
# (c) 2026 Fabian Hammer - Alle Rechte vorbehalten. Geistiges Eigentum.
# ============================================================================
"""KI-Fragen an Notizen und Dokumente (seit 2.1) – nur mit der lokalen KI, nichts verlässt das NAS.

Ablauf: Stichwörter aus der Frage → Volltextsuche (ein Treffer genügt, sortiert nach Rang) in den Notizen und in
der Ablage → die passendsten Stellen als nummerierte Quellen [Q1] … an das Sprachmodell → die Antwort kommt
Stück für Stück zurück und verweist auf die Quellen.

Logs nur Zahlen (Anzahl Quellen, Längen, ms) – nie Frage, Antwort oder Inhalte.
"""
import json
import re
import threading
import time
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

STOPPWOERTER = set("""
aber alle allem allen aller alles als also am an ans auch auf aus bei beim bin bis bist bitte da dabei damit dann
das dass dem den denn der des dessen die dies diese diesem diesen dieser dieses doch dort du durch ein eine einem
einen einer eines er es etwa euch euer für gab gibt hab habe haben hat hatte hatten hier hin ich ihm ihn ihnen
ihr ihre im in ins ist ja jetzt kann kannst kein keine können man mein meine meinem meinen meiner meines mich mir
mit muss musste nach nicht noch nun nur ob oder ohne sein seine sich sie sind so soll sollte steht über um und uns
unser unter viel vom von vor war waren warum was weil welche welcher welches wenn wer werden wie wieviel wieviele
viele wird wo woher wohin wurde wurden zu zum zur zwischen sag sage zeig zeige finde gefunden steht stehen
denn eigentlich genau gerade schon sehr letzte letzten letzter letztes nächste nächsten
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
    klein = [s.lower() for s in stuecke]
    wertung = [sum(k.count(w) for w in woerter) for k in klein]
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


def _trifft(woerter: list[str], *texte: str) -> bool:
    """Trifft eine Quelle ein inhaltliches Stichwort? Nur eine Jahreszahl reicht nicht, wenn die Frage mehr hergibt –
    sonst kämen zu „Nebenkosten 2025“ alle Briefe aus 2025 mit (langsamer und ablenkend für die KI)."""
    inhalt = [w for w in woerter if not w.isdigit()]
    if not inhalt:
        return True
    klein = " ".join(texte).lower()
    return any(w in klein for w in inhalt)


def quellen_suchen(frage: str, notizen, db) -> list[Quelle]:
    """Die passendsten Notizen und Dokumente zur Frage, mit Ausschnitt, gekürzt auf das Zeichen-Budget."""
    woerter = stichwoerter(frage)
    if not woerter:
        return []
    notizen_q: list[Quelle] = []
    notiz_treffer = [n for n in notizen.volltext_rang(woerter, MAX_NOTIZEN * 4) if _trifft(woerter, n["name"], n["text"])]
    for n in notiz_treffer[:MAX_NOTIZEN]:
        notizen_q.append(Quelle(0, "notiz", n["pfad"], n["name"], "", ausschnitt(n["text"], woerter)))
    dok_treffer = [d for d in db.volltext_rang(woerter, MAX_DOKUMENTE * 4)
                   if _trifft(woerter, d.get("titel") or "", d.get("absender") or "", d.get("text") or "")]
    dok_q: list[Quelle] = []
    for d in dok_treffer[:MAX_DOKUMENTE]:
        tag = d.get("datum") or ""
        info = " · ".join(x for x in (d.get("absender") or "", _datum_de(tag)) if x)
        dok_q.append(Quelle(0, "dok", str(d["id"]), d.get("titel") or "Dokument", info, ausschnitt(d.get("text") or "", woerter)))
    # abwechselnd Notiz und Dokument – sonst bliebe bei knappem Budget für die Briefe nichts übrig
    funde = [q for paar in zip_longest(notizen_q, dok_q) for q in paar if q]
    aus, summe = [], 0
    for q in funde:
        rest = MAX_QUELLEN_ZEICHEN - summe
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


def antworten(frage: str, quellen: list[Quelle], url: str, timeout: float = 600, transport=None):
    """Antwort der lokalen KI Stück für Stück (Generator). Wirft KiNichtErreichbar/KiFehler."""
    body = {"model": "lokal", "messages": nachrichten(frage, quellen), "temperature": 0.2,
            "max_tokens": MAX_ANTWORT_TOKEN, "stream": True}
    # Bis das erste Wort kommt, kann es dauern: Die KI liest erst alle Quellen (oder legt gerade ein Dokument ab).
    zeit = httpx.Timeout(timeout, connect=10)
    try:
        with httpx.Client(timeout=zeit, transport=transport) as c:
            with c.stream("POST", url.rstrip("/") + "/v1/chat/completions", json=body) as r:
                if r.status_code >= 500:
                    raise KiNichtErreichbar(f"KI antwortet mit HTTP {r.status_code}")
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
