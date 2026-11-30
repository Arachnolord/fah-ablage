# ============================================================================
# Erdacht und programmiert von Fabian Hammer.
# (c) 2026 Fabian Hammer - Alle Rechte vorbehalten. Geistiges Eigentum.
# ============================================================================
"""Wortschatz eines FTS5-Volltextindex (seit 2.2.1) – damit KI-Fragen zusammengesetzte Wörter finden.

„Steuerbescheid“ soll den „Einkommensteuerbescheid“ finden, „Mobilfunkvertrag“ den Brief mit „Mobilfunk“ und
„Vertrag“. Die Volltextsuche kennt nur Wortanfänge; der Wortschatz (fts5vocab) sagt, welche Wörter es im Bestand gibt.
Die Tabelle lebt nur in der Verbindung (temp) – in der Datenbankdatei wird nichts angelegt.
Wörter kommen gefaltet an (klein, ohne Akzente: „märz“ → „marz“), so wie der Index sie speichert.
"""
import re

VOK = "temp.volltext_vok"
ENDE = "\U0010ffff"


def _vok(c) -> None:
    c.execute(f"CREATE VIRTUAL TABLE IF NOT EXISTS {VOK} USING fts5vocab(main, volltext, row)")


def kennt_praefix(c, praefix: str) -> bool:
    """Gibt es im Index ein Wort, das so anfängt? (Bereichsabfrage, ~0,2 ms)"""
    _vok(c)
    return c.execute(f"SELECT 1 FROM {VOK} WHERE term >= ? AND term < ? LIMIT 1", (praefix, praefix + ENDE)).fetchone() is not None


def endend_auf(c, wort: str, n: int = 10) -> list[str]:
    """Längere Wörter des Index, die auf `wort` enden (die häufigsten zuerst). Liest den ganzen Wortschatz:
    live 30.11.2026 bei 40 885 Wörtern ~50 ms."""
    _vok(c)
    muster = "%" + wort.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return [r[0] for r in c.execute(f"SELECT term FROM {VOK} WHERE term LIKE ? ESCAPE '\\' AND term <> ? "
                                    "ORDER BY doc DESC LIMIT ?", (muster, wort, int(n)))]


def oder_anfrage(woerter: list[str]) -> str:
    """KI-Fragen: Treffer, wenn IRGENDEIN Wort (als Wortanfang) vorkommt. Bis 40 Wörter (2.1: 12), weil zusammengesetzte
    Wörter der Frage um ihre Teile und um längere Wörter des Bestands ergänzt werden."""
    woerter = list(dict.fromkeys(w for w in woerter if re.fullmatch(r"\w+", w or "")))[:40]
    return " OR ".join(f'"{w}"*' for w in woerter)
