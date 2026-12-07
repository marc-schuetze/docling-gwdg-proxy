# Docling GWDG Proxy

FastAPI-Proxy, der die docling-serve-kompatible Schnittstelle von **Open WebUI**
auf die **GWDG-Docling-API** abbildet — Open WebUI bleibt unverändert, die
Konvertierung übernimmt der GWDG-Dienst.

```
Open WebUI ──POST /v1/convert/file (multipart, Feld files)──▶ Proxy
   ▲                                                            │ Bearer-Token
   │                                                            ▼
   └──────────── docling-serve-JSON (document.md_content) ── GWDG Docling API
```

## Herkunft

| Stufe | Repository |
|---|---|
| Original | [`scharc/docling-gwdg-proxy`](https://github.com/scharc/docling-gwdg-proxy) |
| Umzug | `marc-schuetze/docling-gwdg-proxy` |
| Dieser Fork | `Edukarl/docling-gwdg-proxy` |

Der Proxy stammt aus dem Original; die hier beschriebenen Korrekturen wurden in
diesem Fork ergänzt. Wie in der Upstream-Struktur unverändert dokumentiert: Das
Multipart-Feld heißt bereits dort `files` — die Implementierung wich davon ab.

## Was dieser Fork ändert

| Fehler | Auswirkung im Original | Korrektur im Fork |
|---|---|---|
| Env-Variable `GWDG_API_ KEY` (Leerzeichen im Namen) | Key wurde nie gelesen; jeder Aufruf endete mit HTTP 500 | Variable heißt `GWDG_API_KEY` |
| Default-URL ohne `/file` | Upstream defaultete auf `/v1/documents/convert`; dort wird nicht konvertiert | Default endet auf `/v1/documents/convert/file` |
| Antwortpfad `markdown` | GWDG liefert `document.md_content`; das Feld blieb leer | Antwort wird aus `document` gelesen |
| Multipart-Feld `document` | GWDG/docling-serve erwartet `files`; keine Datei gefunden | Feldname `files` |
| `response_type=markdown` als Query-Parameter | Bei GWDG undokumentiert, wirkungslos | entfernt |
| Timeouts, Logging | 180 s hartcodiert, `print` statt Log | `GWDG_TIMEOUT`, `LOG_LEVEL`, Logging auf stderr |
| Fehlerdetails | nur Statuscode im Log | Statuscode plus Response-Body-Auszug, Netzwerkfehler als 502 |

## Endpunkte

| Methode und Pfad | Zweck |
|---|---|
| `POST /v1/convert/file` | Datei-Upload zur Konvertierung. Multipart-Feld `files`; optionale Formularfelder werden nur bei gesetztem Wert an GWDG durchgereicht. Antwort im docling-serve-Format. |
| `GET /health` | Liveness-Check, unabhängig von der GWDG-API. |
| `GET /` | Selbstauskunft: Version, `gwdg_configured`, `upstream`. |

Der Proxy ist zustandslos und speichert keine Dateien dauerhaft.

## Installation

Zwei Wege — primär der native Betrieb, Docker als Alternative.

### Nativ in einem Debian-LXC (primärer Weg dieses Forks)

Betrieb in einem LXC mit Python 3.13.5: eigenes venv, systemd-Unit, Bindung an
`127.0.0.1:5001`. Kurzfassung: klonen, Systemnutzer `docling` anlegen, venv
erzeugen, `pip install -r requirements.txt`, `.env` aus `sample.env`,
`chmod 600`, Unit aktivieren.

Vollständige Befehle, Unit-Inhalt, Verifikationsleiter und Update-Ablauf stehen
in **[`deploy/README.md`](deploy/README.md)** — dort ist der native Betrieb
detailliert dokumentiert und wird hier nicht doppelt geführt.

### Docker Compose (Alternative)

```bash
cp sample.env .env
# GWDG_API_KEY in .env eintragen
docker compose up -d
```

Die Portbindung ist auf `127.0.0.1:5001:5001` gesetzt. Der Proxy hat keine
eigene Authentifizierung — eine Bindung an `0.0.0.0` macht Key und Kontingent
für jeden im erreichbaren Netz nutzbar.

## Konfiguration

| Variable | Pflicht | Default | Bedeutung |
|---|---|---|---|
| `GWDG_API_KEY` | ja | — | Bearer-Token für die GWDG-API. Ohne Key antwortet der Proxy mit 500. |
| `GWDG_API_URL` | nein | `https://chat-ai.academiccloud.de/v1/documents/convert/file` | Ziel-Endpunkt. Ein eigener Wert muss auf den `/file`-Pfad zeigen. |
| `GWDG_TIMEOUT` | nein | `180` | Timeout in Sekunden für den GWDG-Aufruf. Ungültige Werte fallen auf den Default zurück. |
| `LOG_LEVEL` | nein | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`. |
| `HOST` / `PORT` | nein | `127.0.0.1` / `5001` | Nur für den Direktstart (`python proxy.py`); im Compose-Betrieb auf `0.0.0.0` gesetzt. |

## Anbindung an Open WebUI

Über die Unit von Open WebUI:

```
Environment=CONTENT_EXTRACTION_ENGINE=docling
Environment=DOCLING_SERVER_URL=http://127.0.0.1:5001
```

`DOCLING_API_KEY` bewusst **nicht** setzen: Der Proxy erwartet keine
Authentifizierung, ein gesetzter Wert erzeugt einen zweiten
`Authorization`-Header. Alternativ über Admin-Panel → Einstellungen →
Dokumente, Engine `Docling`, URL `http://127.0.0.1:5001`.

Nach dem Umschalten müssen bereits ingestierte Dokumente neu hochgeladen werden
— die Engine wirkt nur bei der Ingestion.

## Grenzen und Risiken

- **Datenabfluss:** Jedes konvertierte Dokument geht vollständig an GWDG. Der Proxy hat keinen lokalen Modus; für vertrauliche Inhalte ist die Zulässigkeit vorab zu klären.
- **Kontingent:** Jede Anfrage aus Open WebUI verbraucht das SAIA-Kontingent des hinterlegten Keys. Ein erschöpftes Kontingent zeigt sich als Fehler in Open WebUI, nicht als Hinweis des Proxys.
- **Keine Authentifizierung:** Wer Port 5001 erreicht, kann konvertieren — auf Kosten des Keys. Loopback-Bindung ist zwingend, eine Netzbindung nur mit vorgelagertem Auth-Proxy vertretbar.
- **Timeout-Asymmetrie:** Der Proxy wartet bis `GWDG_TIMEOUT`. Bricht Open WebUI früher ab, läuft die Konvertierung weiter und verbraucht Kontingent, während der Client einen Fehler anzeigt.
- **Kein Fallback:** Ohne Erreichbarkeit von GWDG schlägt jeder Datei-Upload fehl. Für netzunabhängigen Betrieb ist eine lokale docling-serve-Instanz die passendere Wahl.
- **Timeout bei großen Dateien:** OCR auf Scans und Formel-/Code-Anreicherung skalieren mit der Seitenzahl; bis zu mehrere Minuten sind dokumentiert.

## Entwicklung

```bash
cd app
python3.13 -m venv ../venv
../venv/bin/pip install -r ../requirements.txt
GWDG_API_KEY=<key> ../venv/bin/python proxy.py
```

Ohne `reload=True`: Der Prozess läuft unter systemd; ein zusätzlicher Watcher
wäre reiner Overhead.

## Lizenz

BSD-2-Clause, wie in der Datei [`LICENSE`](LICENSE) hinterlegt und im Dateikopf
der Quelldateien wiedergegeben. Die frühere README nannte MIT; das war falsch
und ist hier korrigiert. Die GitHub-Angabe des Repositories (BSD-2-Clause)
stimmt mit der `LICENSE`-Datei überein.

Copyright (c) 2025, Marc Schütze / ZKM | Karlsruhe.

## Credits

- [Docling](https://github.com/docling-project/docling) — IBM Research, Engine der Konvertierung
- [GWDG](https://gwdg.de) — Betrieb der genutzten Docling-API
- [Open WebUI](https://github.com/open-webui/open-webui) — Client mit docling-serve-Schnittstelle
- Marc Schütze / ZKM | Karlsruhe — Autor des Upstream
