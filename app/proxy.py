#!/usr/bin/env python3
"""
Docling GWDG Proxy
Forwards file uploads from Open WebUI to GWDG docling API

Copyright (c) 2025 Marc Schütze / ZKM | Karlsruhe
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this
   list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
"""
import logging
import os
from typing import Dict, List, Optional

import httpx
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse

# FIX 2: Der Default zeigte auf /v1/documents/convert ohne /file. GWDG stellt die
# Dateikonvertierung ausschliesslich unter /v1/documents/convert/file bereit.
GWDG_API_URL = os.getenv(
    "GWDG_API_URL",
    "https://chat-ai.academiccloud.de/v1/documents/convert/file",
)

# FIX 1: Im Original stand "GWDG_API_ KEY" - mit Leerzeichen im Namen. Der Key
# wurde dadurch nie gelesen und jede Konvertierung endete mit HTTP 500.
GWDG_API_KEY = os.getenv("GWDG_API_KEY", "")


def _int_env(name: str, default: int) -> int:
    """Liest eine Ganzzahl aus der Umgebung und faellt bei Unsinn auf den Default zurueck."""
    raw = os.getenv(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        logging.getLogger("docling-gwdg-proxy").warning(
            "Ungueltiger Wert fuer %s (%r), verwende Default %s", name, raw, default
        )
        return default


GWDG_TIMEOUT = _int_env("GWDG_TIMEOUT", 180)

logging.basicConfig(
    level=getattr(logging, os.getenv("LOG_LEVEL", "INFO").upper(), logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("docling-gwdg-proxy")

if not GWDG_API_KEY:
    log.warning("GWDG_API_KEY not set - conversions will fail with HTTP 500")

app = FastAPI(title="Docling GWDG Proxy", version="0.2.0")


@app.get("/health")
async def health() -> Dict[str, str]:
    """Liveness-Check ohne Abhaengigkeit von der GWDG-API."""
    return {"status": "ok"}


@app.post("/v1/convert/file")
async def convert_file(
    files: List[UploadFile] = File(...),
    image_export_mode: Optional[str] = Form(None),
    include_images: Optional[str] = Form(None),
    pdf_backend: Optional[str] = Form(None),
    do_ocr: Optional[str] = Form(None),
    force_ocr: Optional[str] = Form(None),
    do_formula_enrichment: Optional[str] = Form(None),
    do_code_enrichment: Optional[str] = Form(None),
    code_formula_preset: Optional[str] = Form(None),
    table_mode: Optional[str] = Form(None),
    pipeline: Optional[str] = Form(None),
    do_picture_description: Optional[str] = Form(None),
    picture_description_api: Optional[str] = Form(None),
) -> JSONResponse:
    """Nimmt eine Datei im docling-serve-Format an und konvertiert sie ueber die GWDG-API."""
    if not GWDG_API_KEY:
        raise HTTPException(status_code=500, detail="GWDG_API_KEY not configured")

    # Optionale Formularfelder werden nur weitergereicht, wenn sie gesetzt sind.
    # Ein response_type-Parameter existiert bei GWDG nicht und entfaellt daher.
    forwarded: Dict[str, Optional[str]] = {
        "image_export_mode": image_export_mode,
        "include_images": include_images,
        "pdf_backend": pdf_backend,
        "do_ocr": do_ocr,
        "force_ocr": force_ocr,
        "do_formula_enrichment": do_formula_enrichment,
        "do_code_enrichment": do_code_enrichment,
        "code_formula_preset": code_formula_preset,
        "table_mode": table_mode,
        "pipeline": pipeline,
        "do_picture_description": do_picture_description,
        "picture_description_api": picture_description_api,
    }
    data = {key: value for key, value in forwarded.items() if value is not None}

    # FIX 4: Im Original hiess das Multipart-Feld "document". GWDG/docling-serve
    # erwartet "files" - sonst findet die Gegenstelle keine Datei.
    uploads: List[tuple] = []
    for upload in files:
        content = await upload.read()
        if not content:
            raise HTTPException(
                status_code=400, detail=f"Empty file: {upload.filename}"
            )
        uploads.append(
            (
                "files",
                (
                    upload.filename,
                    content,
                    upload.content_type or "application/octet-stream",
                ),
            )
        )
        log.info("Received %s (%s bytes)", upload.filename, len(content))

    headers = {
        "Authorization": f"Bearer {GWDG_API_KEY}",
        "accept": "application/json",
    }

    log.info("Forwarding %s file(s) to GWDG", len(uploads))

    try:
        async with httpx.AsyncClient(timeout=GWDG_TIMEOUT) as client:
            response = await client.post(
                GWDG_API_URL,
                files=uploads,
                data=data or None,
                headers=headers,
            )
            response.raise_for_status()
            payload = response.json()

    except httpx.HTTPStatusError as exc:
        body = (exc.response.text or "")[:500]
        log.error("GWDG API error %s: %s", exc.response.status_code, body)
        raise HTTPException(
            status_code=exc.response.status_code,
            detail=f"GWDG API error {exc.response.status_code}: {body}",
        ) from exc

    except httpx.RequestError as exc:
        # Netzwerk-, DNS- oder Timeoutproblem: nicht der Fehler der Gegenstelle.
        log.error("GWDG API not reachable: %s", exc)
        raise HTTPException(
            status_code=502, detail=f"GWDG API not reachable: {exc}"
        ) from exc

    except Exception as exc:  # noqa: BLE001 - letzte Instanz, Details ins Log
        log.exception("Unerwarteter Fehler bei der Konvertierung")
        raise HTTPException(status_code=500, detail=f"Error: {exc}") from exc

    log.info("Conversion succeeded")

    # FIX 3: GWDG liefert das Ergebnis in document.md_content, nicht in einem
    # flachen Feld "markdown". Ohne diese Anpassung blieb der Text leer.
    document = payload.get("document") or {}
    if not isinstance(document, dict):
        document = {}

    result = {
        "document": {
            "filename": document.get("filename") or "",
            "md_content": document.get("md_content") or "",
            "json_content": document.get("json_content") or {},
            "html_content": document.get("html_content") or "",
            "text_content": document.get("text_content") or "",
            "doctags_content": document.get("doctags_content") or "",
        },
        "status": payload.get("status", "success"),
        "processing_time": payload.get("processing_time", 0.0),
        "timings": payload.get("timings") or {},
        "errors": payload.get("errors") or [],
        "confidence": payload.get("confidence") or {},
    }
    return JSONResponse(content=result)


@app.get("/")
async def root() -> Dict[str, object]:
    """Selbstauskunft des Dienstes inklusive Ziel-Endpunkt."""
    return {
        "name": "Docling GWDG Proxy",
        "version": app.version,
        "status": "ready",
        "gwdg_configured": bool(GWDG_API_KEY),
        "upstream": GWDG_API_URL,
    }


if __name__ == "__main__":
    import uvicorn

    # Default bewusst Loopback: der Dienst hat keine eigene Authentifizierung.
    # Im Containerbetrieb wird HOST ueber die Umgebung auf 0.0.0.0 gesetzt.
    host = os.getenv("HOST", "127.0.0.1")
    port = _int_env("PORT", 5001)
    log.info("Starting on %s:%s (upstream=%s)", host, port, GWDG_API_URL)
    uvicorn.run("proxy:app", host=host, port=port)
