# Technik und Sicherheitsmodell

## Echtheit und Kompatibilität

Die signierten Manifestbytes werden exakt mit RSASSA-PKCS1-v1_5/SHA-256 (RSA 2048, Exponent 65537, RFC 8017) geprüft. Der Pico besitzt nur den öffentlichen Schlüssel. Geprüft werden Repository, fortlaufende Buildnummer, Version, Pico 2 W/RP2350, Mindest-MicroPython-Version und die konkrete Zielkennung `pico2w-rc-lcd13-gp0-4-1-pwm22-28-rx27-v1`.

Das signierte Manifest enthält SHA-256 und Größe aller Dateien sowie des Gesamtpakets. Pfade, Dateitypen, Dateianzahl und Größe sind begrenzt. Bootloader, Geräteschlüssel und Konfiguration sind gegen Paketüberschreiben gesperrt. Ältere Builds werden abgewiesen. Lokaler physischer Zugriff oder der bestehende private Mac-Wartungsschlüssel bleiben privilegierte Wartungswege; dies ist kein gegen physische Angreifer geschützter Secure Boot.

HTTPS prüft Zertifikatskette und Hostnamen, erlaubt ausschließlich feste GitHub/CDN-Hosts und begrenzte Redirects. Die Uhrzeit wird vor TLS per NTP gestellt. Ein falsches Datum oder Zertifikat führt zu einem Fehler, nicht zum Abschalten der TLS-Prüfung. DNS, NTP, TLS und Downloads werden schrittweise bearbeitet. WLAN-Scans sind wegen der synchronen RP2-Treiberfunktion nur ohne gültigen RC-Empfang zugelassen.

## Konfiguration und offener Hotspot

Der offene Hotspot und die lokale HTTP-Konfiguration entsprechen dem gewünschten einfachen Zugang. Jeder in Reichweite, der sich mit diesem Hotspot verbindet, kann die Konfiguration bedienen. WLAN-Passwörter werden dort über lokales HTTP eingegeben; vertrauliche Einrichtung deshalb im eigenen kontrollierten Umfeld durchführen. Sie werden nicht in Statusantworten, Logs oder Releases ausgegeben. Ein Same-Origin-/CSRF-Schutz verhindert fremde Webseiten als Schreibquelle, ersetzt aber keine Benutzeranmeldung im offenen WLAN.

Der bestehende Mac-Wartungsweg verwendet weiterhin HMAC mit Einmal-Challenges und authentifizierten Antworten; seine WLAN-Provisionierung ist zusätzlich verschlüsselt. Browser-Updates dürfen ausschließlich mit dem eingebauten öffentlichen Schlüssel signierte Versionen installieren. Einstellungen werden atomar gespeichert und bei gleichzeitig geänderten Feldern nicht still überschrieben.

Captive DNS hört ausschließlich am Hotspot und beantwortet nur lokale Hotspot-Anfragen. HTTP-Konnektivitätstests werden zur Pico-Seite umgeleitet. HTTPS fremder Domains wird nicht abgefangen. Ob das Anmeldefenster automatisch erscheint, entscheidet das jeweilige Betriebssystem; `http://192.168.4.1` bleibt der direkte Zugang.

## Fremdkomponenten

- `pico/tls_roots.py`: ausgewählte unveränderte Zertifikate aus certifi 2026.10.19 / Mozilla CA Store, MPL-2.0. Auswahl: DigiCert Global Root G2, USERTrust RSA Certification Authority, ISRG Root X1, Sectigo Public Server Authentication Root R46, USERTrust ECC Certification Authority, Sectigo Public Server Authentication Root E46. Lizenz: [CERTIFI-MPL-2.0.txt](licenses/CERTIFI-MPL-2.0.txt), Quelle: https://github.com/certifi/python-certifi.
- `tests/vendor/linkedom-worker.mjs`: linkedom 0.18.15, MIT. Ursprung und npm-Integrität in `linkedom-source.json`, Lizenz daneben. Nur Hosttests, nicht auf dem Pico.
- `tests/font8x8.bin`: MicroPython-framebuf-Schrift, aus der bestehenden Pico-Installation für Displaytests übernommen; MicroPython MIT-Lizenz: [MICROPYTHON.txt](licenses/MICROPYTHON.txt), Quelle: https://github.com/micropython/micropython/blob/master/LICENSE.

Referenzen: https://www.rfc-editor.org/rfc/rfc8017, https://docs.micropython.org/en/latest/library/ssl.html, https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases.


Die authentifizierte Wartungsroute `/admin/display` erlaubt ausschließlich `test` und `normal`. Der Displaytest ist auf 60 Sekunden begrenzt, blockiert bei RC-Empfang bzw. Updates und ändert weder Lampenschalter noch gespeicherte Einstellungen. SPI kehrt beim Ende auf den normalen Takt zurück; das Bild des angeschlossenen Displays kann mangels Rückkanal nicht elektronisch bestätigt werden.
