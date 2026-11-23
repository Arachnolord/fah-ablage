# ============================================================================
# Erdacht und programmiert von Fabian Hammer.
# (c) 2026 Fabian Hammer - Alle Rechte vorbehalten. Geistiges Eigentum.
# ============================================================================
"""Notizen in der Weboberfläche: Seite /notizen und die JSON-Schnittstelle dahinter."""
import logging
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel

import notizen as nz

log = logging.getLogger("ablage.notizen")


class _Speichern(BaseModel):
    pfad: str
    text: str
    stand: str | None = None
    erzwingen: bool = False


class _Neu(BaseModel):
    ordner: str = ""
    name: str = ""
    text: str = ""


class _Umbenennen(BaseModel):
    alt: str
    neu: str


class _Pfad(BaseModel):
    pfad: str


def einbinden(app: FastAPI, seite, db, notizen: nz.Notizen, anzeige_pfad: str) -> None:
    def fehler(e: nz.NotizFehler) -> JSONResponse:
        return JSONResponse({"fehler": str(e)}, status_code=e.status)

    def os_fehler(e: OSError, was: str) -> JSONResponse:
        log.warning("notizen %s fehler=%s", was, type(e).__name__)
        return JSONResponse({"fehler": "Der Notizen-Ordner auf dem NAS ist gerade nicht beschreibbar."},
                            status_code=503)

    def dok_kurz(d: dict) -> dict:
        return {"id": d["id"], "titel": d["titel"], "datum": d["datum"], "absender": d["absender"],
                "art": d["art"], "stamm": Path(d["rel_pfad"]).stem,
                "endung": Path(d["rel_pfad"]).suffix.lower().lstrip(".")}

    @app.get("/notizen")
    def notizen_seite(request: Request):
        return seite(request, "notizen.html", anzeige=anzeige_pfad)

    @app.get("/api/notizen/baum")
    def baum():
        try:
            return notizen.baum()
        except OSError as e:
            return os_fehler(e, "baum")

    @app.get("/api/notizen/namen")
    def namen():
        """Alles, was ein [[Link]] treffen kann: Notizen, Anhänge und die Dokumente der Ablage."""
        try:
            n = notizen.namen()
        except OSError as e:
            return os_fehler(e, "namen")
        n["dokumente"] = [dok_kurz(d) for d in db.alle_abgelegt()]
        return n

    @app.get("/api/notizen/notiz")
    def notiz(pfad: str = "", nur_stand: int = 0):
        if nur_stand:
            return {"pfad": pfad, "stand": notizen.stand(pfad)}
        try:
            n = notizen.lesen(pfad)
            return {**n, **notizen.verweise(rel=n["pfad"])}
        except nz.NotizFehler as e:
            return fehler(e)
        except OSError as e:
            return os_fehler(e, "lesen")

    @app.get("/api/notizen/verweise")
    def verweise(pfad: str = "", dok: int = 0):
        try:
            return notizen.verweise(rel=pfad or None, dok_id=dok if not pfad else None)
        except nz.NotizFehler as e:
            return fehler(e)

    @app.get("/api/notizen/dokument/{dok_id}")
    def dokument(dok_id: int):
        d = db.hole(dok_id)
        if not d or d["status"] != "abgelegt":
            return JSONResponse({"fehler": "Dieses Dokument gibt es in der Ablage nicht (mehr)."}, status_code=404)
        return {**dok_kurz(d), **notizen.verweise(dok_id=dok_id)}

    @app.post("/api/notizen/speichern")
    def speichern(e: _Speichern):
        try:
            return notizen.speichern(e.pfad, e.text, e.stand, e.erzwingen)
        except nz.NotizFehler as f:
            return fehler(f)
        except OSError as f:
            return os_fehler(f, "speichern")

    @app.post("/api/notizen/neu")
    def neu(e: _Neu):
        try:
            return notizen.neu(e.ordner, e.name, e.text)
        except nz.NotizFehler as f:
            return fehler(f)
        except OSError as f:
            return os_fehler(f, "neu")

    @app.post("/api/notizen/ordner")
    def ordner(e: _Neu):
        try:
            return notizen.ordner_neu(e.ordner, e.name)
        except nz.NotizFehler as f:
            return fehler(f)
        except OSError as f:
            return os_fehler(f, "ordner")

    @app.post("/api/notizen/umbenennen")
    def umbenennen(e: _Umbenennen):
        try:
            return notizen.umbenennen(e.alt, e.neu)
        except nz.NotizFehler as f:
            return fehler(f)
        except OSError as f:
            return os_fehler(f, "umbenennen")

    @app.post("/api/notizen/loeschen")
    def loeschen(e: _Pfad):
        try:
            return notizen.loeschen(e.pfad)
        except nz.NotizFehler as f:
            return fehler(f)
        except OSError as f:
            return os_fehler(f, "loeschen")

    @app.post("/api/notizen/anhang")
    async def anhang(datei: UploadFile):
        daten = await datei.read(nz.MAX_ANHANG + 1)
        try:
            return notizen.anhang(datei.filename or "", daten)
        except nz.NotizFehler as f:
            return fehler(f)
        except OSError as f:
            return os_fehler(f, "anhang")

    @app.get("/api/notizen/suche")
    def suche(q: str = ""):
        aus = {"notizen": notizen.suchen(q)}
        doks, _ = db.suche(text=q, limit=20) if q.strip() and not q.strip().startswith("#") else ([], 0)
        aus["dokumente"] = [dok_kurz(d) for d in doks]
        return aus

    @app.get("/api/notizen/graph")
    def graph(alle: int = 0, fehlende: int = 1):
        return notizen.graph(alle_dokumente=bool(alle), fehlende=bool(fehlende))

    @app.get("/api/notizen/datei")
    def datei(pfad: str = ""):
        """Bilder und PDFs aus dem Notizen-Ordner – nur diese Typen, abgeschottet wie die Ablage-Dateien."""
        try:
            p, typ = notizen.anhang_datei(pfad)
        except nz.NotizFehler:
            return Response(status_code=404)
        kopf = {"Content-Disposition": f"inline; filename*=UTF-8''{quote(p.name)}",
                "Cache-Control": "private, max-age=300"}
        if typ != "application/pdf":
            kopf["Content-Security-Policy"] = "default-src 'none'; sandbox"
        return FileResponse(p, media_type=typ, headers=kopf)
