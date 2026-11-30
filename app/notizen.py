# ============================================================================
# Erdacht und programmiert von Fabian Hammer.
# (c) 2026 Fabian Hammer - Alle Rechte vorbehalten. Geistiges Eigentum.
# ============================================================================
"""Notizen: Markdown-Dateien in einem Ordner auf dem NAS – ein Notiz-Tresor wie in Obsidian.

Die Dateien sind die Wahrheit. notizen.sqlite ist nur ein Verzeichnis (Namen, Links, Volltext),
das jederzeit aus den Dateien neu entsteht – auch wenn jemand im Finder etwas ändert.

Links:  [[Name]]  [[Ordner/Name]]  [[Name#Abschnitt|Anzeigetext]]  ![[Anhänge/Bild.png]]
        [[dok:123|2026-03-02 Rechnung]]  → Dokument aus der Ablage (über die ID, übersteht Umbenennen)
"""
import os
import re
import sqlite3
import stat
import tempfile
import threading
import time
import unicodedata
from pathlib import Path

import volltext
from volltext import oder_anfrage

ENDUNG = ".md"
PAPIERKORB = ".papierkorb"
ANHAENGE = "Anhänge"
MAX_TEXT = 5 * 1024 * 1024
MAX_ANHANG = 25 * 1024 * 1024
MAX_NAME = 120
SCAN_PAUSE = 2.0
# Was in der Notiz-Ansicht direkt gezeigt werden darf (alles andere gibt es nicht).
ANHANG_TYPEN = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
                ".webp": "image/webp", ".pdf": "application/pdf"}
_MAGIE = {".png": (b"\x89PNG",), ".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",),
          ".gif": (b"GIF87a", b"GIF89a"), ".webp": (b"RIFF",), ".pdf": (b"%PDF",)}
_VERBOTEN = set('\\/:*?"<>|#^[]')
WIKILINK = re.compile(r"(!?)\[\[([^\[\]\n]+?)\]\]")
_TAG = re.compile(r"(?<![\w/#&])#([^\W\d_][\w/-]*|\d+[^\W\d_][\w/-]*)", re.UNICODE)
_CODEBLOCK = re.compile(r"^(```|~~~).*?^\1[^\n]*$", re.S | re.M)
_INLINECODE = re.compile(r"`[^`\n]*`")
_DOK = re.compile(r"^dok:(\d{1,9})$")
_CODE = re.compile(_CODEBLOCK.pattern + "|" + _INLINECODE.pattern, re.S | re.M)
_UMASK = os.umask(0o022)
os.umask(_UMASK)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS notizen(pfad TEXT PRIMARY KEY, name TEXT NOT NULL, mtime_ns INTEGER NOT NULL,
    groesse INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS links(von TEXT NOT NULL, ziel TEXT NOT NULL, roh TEXT NOT NULL, einbettung INTEGER NOT NULL,
    zeile TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_links_von ON links(von);
CREATE INDEX IF NOT EXISTS ix_links_ziel ON links(ziel);
CREATE TABLE IF NOT EXISTS tags(von TEXT NOT NULL, tag TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_tags_von ON tags(von);
CREATE VIRTUAL TABLE IF NOT EXISTS volltext USING fts5(pfad UNINDEXED, name, text,
    tokenize='unicode61 remove_diacritics 2');
"""


class NotizFehler(ValueError):
    """Verständliche Meldung für die Oberfläche."""

    def __init__(self, meldung: str, status: int = 400):
        super().__init__(meldung)
        self.status = status


class Konflikt(NotizFehler):
    def __init__(self):
        super().__init__("Die Datei wurde inzwischen woanders geändert (z. B. im Finder).", 409)


def sortschluessel(s: str):
    return [int(t) if t.isdigit() else t.casefold() for t in re.split(r"(\d+)", s)]


def ziel_teile(innen: str) -> tuple[str, str, str]:
    """Inhalt von [[…]] → (Ziel, Abschnitt, Anzeigetext)."""
    ziel, _, anzeige = innen.partition("|")
    ziel, _, abschnitt = ziel.partition("#")
    return ziel.strip(), abschnitt.strip(), anzeige.strip()


def falten(s: str) -> str:
    """Vergleichsform: Groß/Klein egal, ß = ss, Umlaute einheitlich (Finder schreibt sie mitunter zerlegt)."""
    return unicodedata.normalize("NFC", s).casefold()


def ziel_normal(ziel: str) -> str:
    z = ziel.strip().replace("\\", "/").strip("/")
    if z.lower().endswith(ENDUNG):
        z = z[:-len(ENDUNG)]
    return falten(z)


def ohne_code(text: str) -> str:
    """Links und Tags in Code-Blöcken zählen nicht – Zeilen bleiben erhalten (für die Zeilenangabe)."""
    text = _CODEBLOCK.sub(lambda m: "\n" * m.group(0).count("\n"), text)
    return _INLINECODE.sub(lambda m: " " * len(m.group(0)), text)


def dekodieren(roh: bytes) -> tuple[str, bool]:
    """UTF-8; ältere Dateien (Windows/Latin-1) werden ohne Verlust gelesen und beim Speichern UTF-8."""
    try:
        return roh.decode("utf-8"), True
    except UnicodeDecodeError:
        pass
    try:
        return roh.decode("cp1252"), False
    except UnicodeDecodeError:
        return roh.decode("latin-1"), False


def ausser_code(text: str, fn) -> str:
    """fn auf alles außerhalb von Code-Blöcken und Inline-Code anwenden."""
    aus, pos = [], 0
    for m in _CODE.finditer(text):
        aus.append(fn(text[pos:m.start()]))
        aus.append(m.group(0))
        pos = m.end()
    aus.append(fn(text[pos:]))
    return "".join(aus)


def links_aus(text: str) -> list[dict]:
    aus, zeilen = [], text.split("\n")
    for nr, zeile in enumerate(ohne_code(text).split("\n")):
        for m in WIKILINK.finditer(zeile):
            ziel, _, _ = ziel_teile(m.group(2))
            if ziel:
                aus.append({"ziel": ziel_normal(ziel), "roh": ziel, "einbettung": int(bool(m.group(1))),
                            "zeile": zeilen[nr].strip()[:200]})
    return aus


def tags_aus(text: str) -> list[str]:
    sauber = ohne_code(text)
    if sauber.startswith("---\n"):                    # Eigenschaften oben: tags: [a, b]
        ende = sauber.find("\n---", 4)
        if ende > 0:
            kopf = sauber[4:ende]
            sauber = sauber[ende + 4:]
            m = re.search(r"^tags:\s*\[?([^\]\n]*)\]?\s*$", kopf, re.M)
            extra = [t.strip(" #'\"") for t in m.group(1).split(",")] if m else []
            return sorted({t for t in extra if t} | {t for t in _TAG.findall(sauber)}, key=str.casefold)
    return sorted(set(_TAG.findall(sauber)), key=str.casefold)


def name_pruefen(name: str) -> str:
    """Name für neue Dateien/Ordner: erlaubt alles außer den Zeichen, die Links oder das NAS stören."""
    n = " ".join((name or "").split())
    if not n or n in (".", ".."):
        raise NotizFehler("Bitte einen Namen angeben.")
    if n.startswith("."):
        raise NotizFehler("Namen dürfen nicht mit einem Punkt beginnen.")
    if any(c in _VERBOTEN or ord(c) < 32 for c in n):
        raise NotizFehler('Diese Zeichen gehen in Namen nicht: \\ / : * ? " < > | # ^ [ ]')
    if len(n) > MAX_NAME:
        raise NotizFehler(f"Der Name ist zu lang (höchstens {MAX_NAME} Zeichen).")
    return n.rstrip(". ") or "Unbenannt"


class Notizen:
    def __init__(self, wurzel: Path, index_datei: Path, dokumente_fn=None, uhr=time.time):
        self.wurzel = Path(wurzel)
        self.dokumente_fn = dokumente_fn or (lambda: [])
        self.uhr = uhr
        self._lock = threading.RLock()
        Path(index_datei).parent.mkdir(parents=True, exist_ok=True)
        self._c = sqlite3.connect(str(index_datei), check_same_thread=False, timeout=30)
        self._c.row_factory = sqlite3.Row
        with self._lock:
            self._c.execute("PRAGMA journal_mode=WAL")
            self._c.executescript(_SCHEMA)
            self._c.commit()
        self._letzter_scan = 0.0
        self._baum: dict = {"ordner": [], "dateien": []}
        self._anhaenge: list[str] = []

    # ── Pfade ────────────────────────────────────────────────────────────
    def pfad(self, rel: str, *, muss_da_sein: bool = False) -> Path:
        """Relativer Pfad → Datei im Tresor. Nie außerhalb, nie versteckt, nie über einen Link."""
        rel = (rel or "").strip().strip("/")
        if not rel or "\\" in rel or "\x00" in rel:
            raise NotizFehler("Ungültiger Pfad.")
        teile = rel.split("/")
        if any(not t or t in (".", "..") or t.startswith(".") for t in teile):
            raise NotizFehler("Ungültiger Pfad.")
        p, wurzel = self.wurzel, self.wurzel.resolve()
        for t in teile:
            p = p / t
            if p.is_symlink():
                raise NotizFehler("Verknüpfungen werden nicht geöffnet.")
        try:
            if wurzel not in p.resolve().parents:
                raise NotizFehler("Ungültiger Pfad.")
        except OSError:
            raise NotizFehler("Ungültiger Pfad.") from None
        if muss_da_sein and not p.exists():
            raise NotizFehler("Diese Datei gibt es nicht (mehr).", 404)
        return p

    def rel(self, p: Path) -> str:
        return p.relative_to(self.wurzel).as_posix()

    # ── Verzeichnis aktuell halten ───────────────────────────────────────
    def aktualisieren(self, sofort: bool = False) -> None:
        with self._lock:
            if not sofort and self.uhr() - self._letzter_scan < SCAN_PAUSE:
                return
            self._scan()
            self._letzter_scan = self.uhr()

    def grundordner(self) -> None:
        """Tresor und Papierkorb anlegen. Der (versteckte) Papierkorb hält den Ordner nie ganz leer – die FAH-Sicherung
        bricht bei einer leeren Quelle ab (Schutz vor nicht eingehängten Freigaben), seit 2.0 jeden Tag bis zur ersten Notiz."""
        self.wurzel.mkdir(parents=True, exist_ok=True)
        korb = self.wurzel / PAPIERKORB
        if not korb.is_symlink():
            korb.mkdir(exist_ok=True)

    def _scan(self) -> None:
        self.grundordner()
        bekannt = {r["pfad"]: (r["mtime_ns"], r["groesse"])
                   for r in self._c.execute("SELECT pfad, mtime_ns, groesse FROM notizen")}
        gesehen, anhaenge = set(), []

        def ordner_lesen(p: Path) -> dict:
            knoten = {"name": p.name, "pfad": self.rel(p) if p != self.wurzel else "", "ordner": [], "dateien": []}
            try:
                eintraege = sorted(os.scandir(p), key=lambda e: sortschluessel(e.name))
            except OSError:
                return knoten
            for e in eintraege:
                if e.name.startswith(".") or e.is_symlink():
                    continue
                try:
                    e.name.encode("utf-8")
                except UnicodeEncodeError:          # kaputter Dateiname (nicht UTF-8) – nicht anzeigen
                    continue
                kind = Path(e.path)
                if e.is_dir(follow_symlinks=False):
                    knoten["ordner"].append(ordner_lesen(kind))
                    continue
                if not e.is_file(follow_symlinks=False):
                    continue
                endung = kind.suffix.lower()
                rel = self.rel(kind)
                if endung == ENDUNG:
                    gesehen.add(rel)
                    st = e.stat(follow_symlinks=False)
                    if bekannt.get(rel) != (st.st_mtime_ns, st.st_size):
                        self._einlesen(rel, kind, st)
                    knoten["dateien"].append({"name": kind.stem, "pfad": rel, "art": "notiz"})
                elif endung in ANHANG_TYPEN:
                    anhaenge.append(rel)
                    knoten["dateien"].append({"name": kind.name, "pfad": rel,
                                              "art": "pdf" if endung == ".pdf" else "bild"})
            return knoten

        baum = ordner_lesen(self.wurzel)
        for weg in set(bekannt) - gesehen:
            self._entfernen(weg)
        self._c.commit()
        self._baum, self._anhaenge = baum, anhaenge

    def _einlesen(self, rel: str, p: Path, st) -> None:
        try:
            with open(p, "rb") as f:
                roh = f.read(MAX_TEXT)
            text = dekodieren(roh)[0]
        except OSError:
            text = ""
        self._entfernen(rel)
        self._c.execute("INSERT INTO notizen(pfad,name,mtime_ns,groesse) VALUES(?,?,?,?)",
                        (rel, p.stem, st.st_mtime_ns, st.st_size))
        self._c.executemany("INSERT INTO links(von,ziel,roh,einbettung,zeile) VALUES(?,?,?,?,?)",
                            [(rel, l["ziel"], l["roh"], l["einbettung"], l["zeile"]) for l in links_aus(text)])
        self._c.executemany("INSERT INTO tags(von,tag) VALUES(?,?)", [(rel, t) for t in tags_aus(text)])
        self._c.execute("INSERT INTO volltext(pfad,name,text) VALUES(?,?,?)", (rel, p.stem, text))

    def _entfernen(self, rel: str) -> None:
        for tab in ("notizen", "volltext"):
            self._c.execute(f"DELETE FROM {tab} WHERE pfad=?", (rel,))
        self._c.execute("DELETE FROM links WHERE von=?", (rel,))
        self._c.execute("DELETE FROM tags WHERE von=?", (rel,))

    def _nach_aenderung(self, *rels: str) -> None:
        """Gerade selbst geschriebene Dateien sofort ins Verzeichnis (ohne ganzen Scan)."""
        for rel in rels:
            p = self.wurzel / rel
            if p.is_file() and p.suffix.lower() == ENDUNG:
                self._einlesen(rel, p, p.stat())
            else:
                self._entfernen(rel)
        self._c.commit()
        self._letzter_scan = 0.0          # Baum beim nächsten Abruf neu lesen

    # ── Auflösen von Links ───────────────────────────────────────────────
    def _alle_notizen(self) -> list[dict]:
        return [dict(r) for r in self._c.execute("SELECT pfad, name, mtime_ns FROM notizen")]

    def _aufloeser(self, dokumente: list[dict] | None = None):
        """Funktion ziel_normal → ('n', pfad) | ('d', id) | ('a', pfad) | None, wie Obsidian es auflöst."""
        nach_name, nach_pfad = {}, {}
        for n in sorted(self._alle_notizen(), key=lambda n: (n["pfad"].count("/"), len(n["pfad"]), n["pfad"])):
            nach_name.setdefault(falten(n["name"]), n["pfad"])
            nach_pfad[falten(n["pfad"][:-len(ENDUNG)])] = n["pfad"]
        anhang_name, anhang_pfad = {}, {}
        for a in sorted(self._anhaenge, key=lambda a: (a.count("/"), len(a), a)):
            anhang_name.setdefault(falten(Path(a).name), a)
            anhang_pfad[falten(a)] = a
        doks = dokumente if dokumente is not None else self.dokumente_fn()
        dok_ids = {int(d["id"]) for d in doks}
        dok_stamm = {}
        for d in doks:
            dok_stamm.setdefault(falten(Path(d["rel_pfad"]).stem), int(d["id"]))

        def aufloesen(z: str):
            m = _DOK.match(z)
            if m:
                return ("d", int(m.group(1))) if int(m.group(1)) in dok_ids else None
            if z in nach_pfad:
                return ("n", nach_pfad[z])
            if "/" not in z and z in nach_name:
                return ("n", nach_name[z])
            if z + ENDUNG in nach_pfad:   # Ziel hieß „x.md.md“ – kommt praktisch nie vor
                return ("n", nach_pfad[z + ENDUNG])
            if z in anhang_pfad:
                return ("a", anhang_pfad[z])
            if "/" not in z and z in anhang_name:
                return ("a", anhang_name[z])
            if "/" not in z and z in dok_stamm:
                return ("d", dok_stamm[z])
            return None
        return aufloesen

    # ── Lesen ────────────────────────────────────────────────────────────
    def baum(self) -> dict:
        self.aktualisieren()
        with self._lock:
            return self._baum

    def namen(self) -> dict:
        self.aktualisieren()
        with self._lock:
            notizen = sorted(({"pfad": n["pfad"], "name": n["name"], "geaendert": n["mtime_ns"] / 1e9}
                              for n in self._alle_notizen()), key=lambda n: sortschluessel(n["pfad"]))
            return {"notizen": notizen, "anhaenge": list(self._anhaenge)}

    def lesen(self, rel: str) -> dict:
        p = self.pfad(rel, muss_da_sein=True)
        if p.suffix.lower() != ENDUNG or not p.is_file():
            raise NotizFehler("Das ist keine Notiz.")
        st = p.stat()
        if st.st_size > MAX_TEXT:
            raise NotizFehler("Diese Notiz ist zu groß für den Editor (über 5 MB).")
        text, utf8 = dekodieren(p.read_bytes())
        aus = {"pfad": self.rel(p), "name": p.stem, "text": text, "stand": str(st.st_mtime_ns), "geaendert": st.st_mtime}
        if not utf8:
            aus["hinweis"] = "Diese Datei war nicht als UTF-8 gespeichert. Beim nächsten Speichern wird sie in UTF-8 umgewandelt."
        return aus

    def stand(self, rel: str) -> str | None:
        try:
            p = self.pfad(rel)
            return str(p.stat().st_mtime_ns) if p.is_file() else None
        except (NotizFehler, OSError):
            return None

    def verweise(self, rel: str | None = None, dok_id: int | None = None) -> dict:
        """Rückverweise (wer zeigt hierher) und – für Notizen – ausgehende Links und Tags."""
        self.aktualisieren()
        with self._lock:
            doks = self.dokumente_fn()
            aufl = self._aufloeser(doks)
            ziel = ("n", rel) if rel else ("d", int(dok_id))
            if rel and Path(rel).suffix.lower() != ENDUNG:
                ziel = ("a", rel)
            zurueck = {}
            for r in self._c.execute("SELECT von, ziel, zeile FROM links ORDER BY von"):
                if r["von"] != rel and aufl(r["ziel"]) == ziel:
                    e = zurueck.setdefault(r["von"], {"pfad": r["von"], "name": Path(r["von"]).stem, "zeilen": []})
                    if r["zeile"] and r["zeile"] not in e["zeilen"] and len(e["zeilen"]) < 3:
                        e["zeilen"].append(r["zeile"])
            aus = {"rueckverweise": sorted(zurueck.values(), key=lambda e: sortschluessel(e["name"]))}
            if rel and ziel[0] == "n":
                titel = {int(d["id"]): d for d in doks}
                ausgehend, gesehen = [], set()
                for r in self._c.execute("SELECT ziel, roh FROM links WHERE von=? AND einbettung=0", (rel,)):
                    if r["ziel"] in gesehen:
                        continue
                    gesehen.add(r["ziel"])
                    t = aufl(r["ziel"])
                    eintrag = {"roh": r["roh"], "typ": t[0] if t else "fehlt"}
                    if t and t[0] == "n":
                        eintrag.update(pfad=t[1], name=Path(t[1]).stem)
                    elif t and t[0] == "d":
                        d = titel.get(t[1], {})
                        eintrag.update(id=t[1], name=d.get("titel", r["roh"]))
                    elif t:
                        eintrag.update(pfad=t[1], name=Path(t[1]).name)
                    else:
                        eintrag["name"] = r["roh"]
                    ausgehend.append(eintrag)
                aus["ausgehend"] = ausgehend
                aus["tags"] = [r["tag"] for r in self._c.execute("SELECT tag FROM tags WHERE von=?", (rel,))]
            return aus

    def suchen(self, q: str, limit: int = 40) -> list[dict]:
        self.aktualisieren()
        woerter = re.findall(r"\w+", q or "", flags=re.UNICODE)[:12]
        if not woerter:
            return []
        if q.strip().startswith("#") and len(woerter) == 1:            # Tag-Suche
            with self._lock:
                rows = self._c.execute("SELECT DISTINCT von FROM tags WHERE tag=? COLLATE NOCASE OR tag LIKE ? "
                                       "ORDER BY von LIMIT ?", (woerter[0], woerter[0] + "/%", limit)).fetchall()
            return [{"pfad": r["von"], "name": Path(r["von"]).stem, "ausschnitt": "#" + woerter[0]} for r in rows]
        anfrage = " AND ".join(f'"{w}"*' for w in woerter)
        with self._lock:
            rows = self._c.execute(
                "SELECT pfad, name, snippet(volltext, 2, char(1), char(2), '…', 14) AS a FROM volltext "
                "WHERE volltext MATCH ? ORDER BY bm25(volltext, 0, 8, 1) LIMIT ?", (anfrage, limit)).fetchall()
        return [{"pfad": r["pfad"], "name": r["name"], "ausschnitt": r["a"]} for r in rows]

    def volltext_rang(self, woerter: list[str], limit: int = 3) -> list[dict]:
        """Für KI-Fragen (2.1): Notizen, die IRGENDEIN Stichwort enthalten, nach Rang (bm25) – mit Text."""
        self.aktualisieren()
        q = oder_anfrage(woerter)
        if not q:
            return []
        with self._lock:
            rows = self._c.execute("SELECT pfad, name, text FROM volltext WHERE volltext MATCH ? "
                                   "ORDER BY bm25(volltext, 0, 8, 1) LIMIT ?", (q, int(limit))).fetchall()
        return [{"pfad": r["pfad"], "name": r["name"], "text": r["text"] or ""} for r in rows]

    def volltext_ids(self, woerter: list[str]) -> set[str]:
        """Pfade der Notizen mit einem der Wörter (Wortanfang) – zum Zählen, wie viel einer Frage trifft (2.2.1)."""
        q = oder_anfrage(woerter)
        if not q:
            return set()
        with self._lock:
            return {r["pfad"] for r in self._c.execute("SELECT pfad FROM volltext WHERE volltext MATCH ?", (q,))}

    def kennt_praefix(self, praefix: str) -> bool:
        self.aktualisieren()
        with self._lock:
            return volltext.kennt_praefix(self._c, praefix)

    def endend_auf(self, wort: str, n: int = 10) -> list[str]:
        self.aktualisieren()
        with self._lock:
            return volltext.endend_auf(self._c, wort, n)

    def zahlen(self) -> dict:
        self.aktualisieren()
        with self._lock:
            n = self._c.execute("SELECT COUNT(*) FROM notizen").fetchone()[0]
            zuletzt = [{"pfad": r["pfad"], "name": r["name"]} for r in
                       self._c.execute("SELECT pfad, name FROM notizen ORDER BY mtime_ns DESC LIMIT 5")]
            links = self._c.execute("SELECT COUNT(*) FROM links WHERE einbettung=0").fetchone()[0]
        return {"notizen": n, "links": links, "zuletzt": zuletzt}

    def graph(self, alle_dokumente: bool = False, fehlende: bool = True) -> dict:
        self.aktualisieren()
        with self._lock:
            doks = self.dokumente_fn()
            aufl = self._aufloeser(doks)
            knoten, kanten = {}, set()
            for n in self._alle_notizen():
                knoten["n:" + n["pfad"]] = {"id": "n:" + n["pfad"], "name": n["name"], "typ": "notiz", "pfad": n["pfad"]}
            nach_id = {int(d["id"]): d for d in doks}

            def dok_knoten(i: int) -> str:
                d = nach_id[i]
                k = "d:" + str(i)
                knoten.setdefault(k, {"id": k, "name": d["titel"], "typ": "dok", "dok": i,
                                      "absender": d["absender"], "datum": d["datum"]})
                return k
            for r in self._c.execute("SELECT von, ziel, roh FROM links"):
                t = aufl(r["ziel"])
                von = "n:" + r["von"]
                if t and t[0] == "n":
                    ziel = "n:" + t[1]
                elif t and t[0] == "d":
                    ziel = dok_knoten(t[1])
                elif t:
                    continue                       # Bilder/Anhänge zeigt der Graph nicht
                elif fehlende:
                    ziel = "f:" + r["ziel"]
                    knoten.setdefault(ziel, {"id": ziel, "name": r["roh"], "typ": "fehlt"})
                else:
                    continue
                if ziel != von:
                    kanten.add((von, ziel))
            if alle_dokumente:
                for i, d in nach_id.items():
                    k = dok_knoten(i)
                    if d["absender"]:
                        a = "a:" + d["absender"]
                        knoten.setdefault(a, {"id": a, "name": d["absender"], "typ": "absender"})
                        kanten.add((k, a))
            return {"knoten": list(knoten.values()), "kanten": [list(k) for k in sorted(kanten)]}

    def anhang_datei(self, rel: str) -> tuple[Path, str]:
        p = self.pfad(rel, muss_da_sein=True)
        typ = ANHANG_TYPEN.get(p.suffix.lower())
        if not typ or not p.is_file():
            raise NotizFehler("Diese Datei kann hier nicht gezeigt werden.", 404)
        return p, typ

    # ── Schreiben ────────────────────────────────────────────────────────
    def _schreiben(self, p: Path, daten: bytes) -> None:
        p.parent.mkdir(parents=True, exist_ok=True)
        try:
            alt = os.stat(p, follow_symlinks=False)
        except FileNotFoundError:
            alt = None
        fd, name = tempfile.mkstemp(dir=p.parent, prefix=f".{p.name}.", suffix=".teil")   # O_EXCL: nie über einen Link
        teil = Path(name)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(daten)
                f.flush()
                os.fsync(f.fileno())
            os.chmod(teil, stat.S_IMODE(alt.st_mode) if alt else 0o666 & ~_UMASK)
            if alt:
                try:
                    os.chown(teil, -1, alt.st_gid)
                except OSError:
                    pass
            os.replace(teil, p)
        finally:
            teil.unlink(missing_ok=True)

    def speichern(self, rel: str, text: str, stand: str | None, erzwingen: bool = False) -> dict:
        daten = (text or "").replace("\r\n", "\n").encode("utf-8")
        if len(daten) > MAX_TEXT:
            raise NotizFehler("Die Notiz ist zu groß (höchstens 5 MB).")
        with self._lock:
            p = self.pfad(rel)
            if p.suffix.lower() != ENDUNG:
                raise NotizFehler("Das ist keine Notiz.")
            if not p.is_file():
                raise NotizFehler("Diese Notiz gibt es nicht mehr – vielleicht im Finder gelöscht oder verschoben.", 404)
            if not erzwingen and str(p.stat().st_mtime_ns) != str(stand or ""):
                raise Konflikt()
            self._schreiben(p, daten)
            self._nach_aenderung(rel)
            return {"pfad": rel, "stand": str(p.stat().st_mtime_ns)}

    def _frei(self, ordner: Path, name: str, endung: str) -> Path:
        p = ordner / f"{name}{endung}"
        n = 1
        while p.exists() or p.is_symlink():
            p = ordner / f"{name} {n}{endung}"
            n += 1
        return p

    def _ordner(self, rel: str) -> Path:
        if not (rel or "").strip("/"):
            self.wurzel.mkdir(parents=True, exist_ok=True)
            return self.wurzel
        p = self.pfad(rel, muss_da_sein=True)
        if not p.is_dir():
            raise NotizFehler("Diesen Ordner gibt es nicht (mehr).", 404)
        return p

    def neu(self, ordner: str = "", name: str = "", text: str = "") -> dict:
        if len((text or "").encode("utf-8")) > MAX_TEXT:
            raise NotizFehler("Die Notiz ist zu groß (höchstens 5 MB).")
        with self._lock:
            o = self._ordner(ordner)
            n = name_pruefen(name) if (name or "").strip() else "Unbenannt"
            p = self._frei(o, n, ENDUNG)
            self._schreiben(p, (text or "").encode("utf-8"))
            rel = self.rel(p)
            self._nach_aenderung(rel)
            return {"pfad": rel, "name": p.stem, "stand": str(p.stat().st_mtime_ns)}

    def ordner_neu(self, ordner: str = "", name: str = "") -> dict:
        with self._lock:
            o = self._ordner(ordner)
            p = self._frei(o, name_pruefen(name or "Neuer Ordner"), "")
            p.mkdir()
            self._letzter_scan = 0.0
            return {"pfad": self.rel(p)}

    def anhang(self, name: str, daten: bytes) -> dict:
        endung = Path(name or "").suffix.lower()
        if endung not in ANHANG_TYPEN:
            raise NotizFehler("Nur Bilder (PNG, JPG, GIF, WebP) und PDF können angehängt werden.")
        if not daten or len(daten) > MAX_ANHANG:
            raise NotizFehler("Die Datei ist leer oder größer als 25 MB.")
        if not daten.startswith(_MAGIE[endung]) or (endung == ".webp" and daten[8:12] != b"WEBP"):
            raise NotizFehler("Der Inhalt passt nicht zur Dateiendung.")
        stamm = Path(name).stem
        try:
            stamm = name_pruefen(stamm)
        except NotizFehler:
            stamm = ""
        if not stamm or stamm.lower() in ("image", "bild", "unbenannt"):
            stamm = "Bild " + time.strftime("%Y-%m-%d %H%M%S", time.localtime(self.uhr()))
        with self._lock:
            o = self.wurzel / ANHAENGE
            if o.is_symlink():
                raise NotizFehler("Verknüpfungen werden nicht geöffnet.")
            o.mkdir(parents=True, exist_ok=True)
            p = self._frei(o, stamm, endung)
            self._schreiben(p, daten)
            self._letzter_scan = 0.0
            return {"pfad": self.rel(p), "name": p.name}

    def _verweis_text(self, neu_rel: str) -> str:
        """Wie ein Link auf die verschobene Notiz heißen soll: Name, wenn eindeutig – sonst mit Ordner."""
        name = Path(neu_rel).stem
        gleich = [n for n in self._alle_notizen() if falten(n["name"]) == falten(name)]
        return name if len(gleich) <= 1 else neu_rel[:-len(ENDUNG)]

    def umbenennen(self, alt: str, neu: str) -> dict:
        """Datei oder Ordner umbenennen/verschieben – Links in allen Notizen ziehen mit (wie in Obsidian)."""
        with self._lock:
            self._scan()
            q = self.pfad(alt, muss_da_sein=True)
            neu = (neu or "").strip().strip("/")
            teile = neu.split("/")
            teile[-1] = name_pruefen(teile[-1] if q.is_dir() or q.suffix.lower() != ENDUNG
                                     else re.sub(r"\.md$", "", teile[-1], flags=re.I))
            if q.is_file() and q.suffix.lower() == ENDUNG:
                teile[-1] += ENDUNG
            elif q.is_file() and Path(teile[-1]).suffix.lower() != q.suffix.lower():
                teile[-1] += q.suffix                     # Bilder behalten ihre Endung
            for t in teile[:-1]:
                name_pruefen(t)
            z = self.pfad("/".join(teile))
            if z == q:
                return {"pfad": self.rel(q), "geaendert": 0}
            if (z.exists() or z.is_symlink()) and not os.path.samefile(z, q):   # nur Groß/Klein ändern ist erlaubt
                raise NotizFehler("Dort gibt es schon etwas mit diesem Namen.", 409)
            if q.is_dir() and (z == q or q in z.parents):
                raise NotizFehler("Ein Ordner kann nicht in sich selbst verschoben werden.")
            alt_rel, neu_rel = self.rel(q), self.rel(z)
            # Welche Notizen/Anhänge wandern mit – und welche Link-Ziele zeigten bisher auf sie?
            if q.is_dir():
                paare = [(n["pfad"], neu_rel + n["pfad"][len(alt_rel):]) for n in self._alle_notizen()
                         if n["pfad"].startswith(alt_rel + "/")]
                paare += [(a, neu_rel + a[len(alt_rel):]) for a in self._anhaenge if a.startswith(alt_rel + "/")]
            else:
                paare = [(alt_rel, neu_rel)]
            # Vorher: worauf zeigt jeder Link? Nachher muss er auf dasselbe zeigen (verschobene Datei → neuer Ort).
            # So lenkt ein neuer Name auch keine fremden Links um (z. B. [[B]] auf Ordner/B, wenn A zu B wird).
            aufl = self._aufloeser()
            vorher = {}
            for r in self._c.execute("SELECT DISTINCT ziel FROM links"):
                t = aufl(r["ziel"])
                if t is not None:
                    vorher[r["ziel"]] = t
            wohin = dict(paare)
            z.parent.mkdir(parents=True, exist_ok=True)
            os.rename(q, z)
            self._scan()
            aufl = self._aufloeser()
            umschreiben: dict[str, tuple] = {}         # ziel_normal → Ziel, auf das der Link zeigen muss
            for ziel, t in vorher.items():
                soll = (t[0], wohin[t[1]]) if t[0] in ("n", "a") and t[1] in wohin else t
                if aufl(ziel) != soll:
                    umschreiben[ziel] = soll
            betroffen = sorted({r["von"] for r in self._c.execute("SELECT von, ziel FROM links")
                                if r["ziel"] in umschreiben})

            def neuer_name(soll: tuple, alt_ziel: str) -> str:
                if soll[0] == "d":
                    return f"dok:{soll[1]}"
                if soll[0] == "n":
                    kurz = self._verweis_text(soll[1])
                    return kurz if aufl(ziel_normal(kurz)) == soll else soll[1][:-len(ENDUNG)]
                kurz = Path(soll[1]).name
                return kurz if "/" not in alt_ziel and aufl(ziel_normal(kurz)) == soll else soll[1]

            def ersetzen(m):
                ziel, abschnitt, anzeige = ziel_teile(m.group(2))
                soll = umschreiben.get(ziel_normal(ziel))
                if soll is None:
                    return m.group(0)
                if soll[0] == "d" and not anzeige:
                    anzeige = ziel                        # Anzeige bleibt wie bisher
                return (m.group(1) + "[[" + neuer_name(soll, ziel) + ("#" + abschnitt if abschnitt else "")
                        + ("|" + anzeige if anzeige else "") + "]]")
            geaendert = 0
            for von in betroffen:
                datei = self.wurzel / von
                try:
                    text = dekodieren(datei.read_bytes())[0]
                except OSError:
                    continue
                neu_text = ausser_code(text, lambda stueck: WIKILINK.sub(ersetzen, stueck))
                if neu_text != text:
                    self._schreiben(datei, neu_text.encode("utf-8"))
                    geaendert += 1
            self._scan()
            return {"pfad": neu_rel, "geaendert": geaendert}

    def loeschen(self, rel: str) -> dict:
        """In den Papierkorb des Tresors (.papierkorb) – im Finder bei Bedarf wiederzuholen."""
        with self._lock:
            p = self.pfad(rel, muss_da_sein=True)
            korb = self.wurzel / PAPIERKORB
            if korb.is_symlink():
                raise NotizFehler("Verknüpfungen werden nicht geöffnet.")
            korb.mkdir(exist_ok=True)
            stempel = time.strftime("%Y-%m-%d %H%M%S", time.localtime(self.uhr()))
            ziel = self._frei(korb, f"{stempel} {p.stem if p.is_file() else p.name}", p.suffix if p.is_file() else "")
            os.rename(p, ziel)
            self._scan()
            return {"pfad": rel}
