# Deployment im LXC 108 (`openwebui`)

Nativer Betrieb: Python 3.13.5 im venv, Start über systemd, Bindung an
`127.0.0.1:5001`. Kein Docker, weil der LXC bereits ohne Docker läuft
(Open WebUI selbst ist dort ebenfalls nativ installiert).

Nebenbelegung im selben Container: `homelab-mcpo.service` auf Port 8000,
Open WebUI auf Port 8080. Port 5001 bleibt für den Proxy.

## Voraussetzungen

- Python 3.13 (`python3.13 --version`), `python3.13-venv` installiert
- Port 5001 frei: `ss -tlnp | grep ':5001'` liefert keine Zeile
- Ausgehendes HTTPS zu `chat-ai.academiccloud.de:443` erlaubt
- GWDG-API-Key aus dem KISSKI-LLM-Service-Formular, beantragt mit der
  Academic-Cloud-Mailadresse

## Installation

```bash
# 1. Repository nach /opt klonen (Default-Branch enthaelt die Patches nach Merge;
#    vor dem Merge stattdessen --branch clean/lxc108-native angeben)
git clone https://github.com/Edukarl/docling-gwdg-proxy.git /opt/docling-gwdg-proxy

# 2. Systemnutzer ohne Login-Shell
useradd --system --home /opt/docling-gwdg-proxy \
  --shell /usr/sbin/nologin docling

# 3. Besitz uebergeben - VOR dem venv. Sonst schlaegt Schritt 4 als Nutzer
#    docling mit "Permission denied" fehl, weil das Klonverzeichnis root gehoert.
chown -R docling:docling /opt/docling-gwdg-proxy

# 4. venv mit Python 3.13.5
sudo -u docling python3.13 -m venv /opt/docling-gwdg-proxy/venv

# 5. Abhaengigkeiten
sudo -u docling /opt/docling-gwdg-proxy/venv/bin/pip install \
  --upgrade pip -r /opt/docling-gwdg-proxy/requirements.txt

# 6. Konfiguration
sudo -u docling cp /opt/docling-gwdg-proxy/sample.env /opt/docling-gwdg-proxy/.env
# Key eintragen (nicht in die Shell-History schreiben):
sudo -u docling sed -i 's|^GWDG_API_KEY=.*|GWDG_API_KEY=<key>|' \
  /opt/docling-gwdg-proxy/.env

# 7. Rechte auf die Konfiguration
chmod 600 /opt/docling-gwdg-proxy/.env
chown docling:docling /opt/docling-gwdg-proxy/.env
```

## Dienst aktivieren

```bash
install -m 644 /opt/docling-gwdg-proxy/deploy/docling-proxy.service \
  /etc/systemd/system/docling-proxy.service
systemctl daemon-reload
systemctl enable --now docling-proxy
systemctl status docling-proxy
journalctl -u docling-proxy -f
```

Bei Problemen zuerst `journalctl -u docling-proxy -n 50 --no-pager` prüfen.
Typische Ursachen: fehlender Key (Zeile `GWDG_API_KEY not set`), falsche
Rechte auf `.env` (Dienstnutzer kann Datei nicht lesen), Port belegt
(`address already in use`).

Meldet das Journal `httpx.RequestError` mit `Temporary failure in name
resolution`, blockiert `RestrictAddressFamilies` die Namensauflösung. Ursache
ist dann ein Resolver, der über `systemd-resolved` per Unix-Socket arbeitet.
In diesem Fall die Zeile in der Unit ergänzen — und nur dann, weil jede
zusätzliche Adressfamilie die Härtung abschwächt:

```
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
```

## Verifikation in Stufen

Jede Stufe prüft genau eine Schicht. Erst weiterschalten, wenn die vorige grün ist.

| # | Befehl | Erwartung | Aussagekraft bei Fehlschlag |
|---|---|---|---|
| 1 | `curl -X POST https://chat-ai.academiccloud.de/v1/documents/convert/file -H "Authorization: Bearer <key>" -H "accept: application/json" -F files=@test.pdf` | JSON mit gefülltem `document.md_content` | Key ungültig, `/file` im Pfad fehlt oder Feldname nicht `files` — Proxy wäre dann nicht die Ursache |
| 2 | `curl http://127.0.0.1:5001/health` | `{"status":"ok"}` | Prozess läuft nicht oder lauscht nicht auf Loopback |
| 3 | `curl http://127.0.0.1:5001/` | `"gwdg_configured": true`, `upstream` endet auf `/file` | `.env` wird nicht gelesen (Rechte, `EnvironmentFile`) |
| 4 | `curl -X POST http://127.0.0.1:5001/v1/convert/file -F files=@test.pdf \| jq -r '.document.md_content'` | Markdown-Text | Bei grüner Stufe 1: Fehler in der Antworttransformation oder im Feldnamen |

## Anbindung in Open WebUI

Über die Unit von Open WebUI (dauerhaft, update-fest):

```
Environment=CONTENT_EXTRACTION_ENGINE=docling
Environment=DOCLING_SERVER_URL=http://127.0.0.1:5001
```

`DOCLING_API_KEY` bewusst **nicht** setzen: Der Proxy erwartet keine
Authentifizierung, ein gesetzter Wert erzeugt einen zweiten
`Authorization`-Header und lässt die Anfrage scheitern.

Alternativ über die Oberfläche: Admin-Panel → Einstellungen → Dokumente,
Engine `Docling`, URL `http://127.0.0.1:5001`. Wirkt identisch, ist aber bei
einem Update von Open WebUI nicht garantiert persistent.

Nach dem Neustart von Open WebUI (`systemctl restart <open-webui-dienst>`)
**bereits ingestierte Dokumente neu hochladen**: Die Engine greift nur bei der
Ingestion, alter Text in der Vektor-Datenbank bleibt unverändert.

## Betriebsrisiken

- **Datenabfluss:** Jedes konvertierte Dokument geht vollständig an GWDG.
  Für Paperless- und Nextcloud-Inhalte vorab datenschutzrechtlich bewerten.
- **Kontingent:** Jede Konvertierung verbraucht das SAIA-Kontingent des Keys;
  OCR und Formel-Anreicherung sind langsam und teuer.
- **Timeout-Asymmetrie:** Der Proxy wartet `GWDG_TIMEOUT` (180 s). Bricht Open
  WebUI früher ab, läuft die Konvertierung trotzdem weiter und verbraucht
  Kontingent, während der Client einen Fehler zeigt.
- **Kein Fallback:** Ohne Erreichbarkeit von GWDG schlägt jeder Datei-Upload
  fehl; eine lokale Docling-Instanz existiert nicht.
- **Kein Auth am Proxy:** Loopback-Bindung ist zwingend. Eine Freigabe ins
  NetBird-VPN würde den Key für alle Peers nutzbar machen.

## Updates

Alle Schritte als Nutzer `docling` ausführen. Root würde an Git scheitern
(`detected dubious ownership in repository`), weil `/opt/docling-gwdg-proxy`
dem Dienstnutzer gehört.

```bash
cd /opt/docling-gwdg-proxy
sudo -u docling git pull --rebase
sudo -u docling venv/bin/pip install -r requirements.txt
systemctl restart docling-proxy
```

Lokale Änderungen an `app/proxy.py` gehen bei `git pull --rebase` als Konflikt
auf. Deshalb gehören Anpassungen in den Fork (Branch + PR), nicht in die
laufende Installation.
