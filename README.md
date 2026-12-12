# Pico RC-Licht

MicroPython-Lichtsteuerung für Raspberry Pi Pico 2 W, RadioMaster RP1/CRSF und das aufgesteckte Waveshare Pico LCD 1.3. Das Projekt erweitert die bestehende Fahrzeugsoftware um vollständige WLAN-Konfiguration und signierte Software-Updates.

## Bedienung

Mit dem offenen WLAN **Pico-RC-Licht** verbinden. Die WLAN-Anmeldeseite führt zur Konfiguration. Falls das Betriebssystem kein Fenster öffnet: **http://192.168.4.1** im Browser öffnen. Über das Heim-WLAN ist dieselbe Seite unter der angezeigten Pico-IP erreichbar.

Auf der Startseite stehen die empfangenen Schalterpositionen von CH7/CH9, die installierte Version, Updatehinweise und WLAN-Zugänge. „WLANs suchen“ zeigt verfügbare 2,4-GHz-Netze. Bis zu acht Zugänge können gespeichert, bevorzugt oder entfernt werden. Der Pico-Hotspot bleibt erhalten. WLAN-Suche und Installation sind bei eingeschalteter Fernsteuerung gesperrt.

„Lichteinstellungen“ enthält alle **36 Werte der 18 Displayseiten**. Alle gültigen Änderungen werden beim Ändern direkt als Vorschau übernommen; „Einstellungen speichern“ sichert sie dauerhaft. Änderungen am Display und im Browser überschreiben nicht unbemerkt gleichzeitig bearbeitete Werte. Die Webseite schaltet keine Lampen direkt.

Die Displaybedienung bleibt erhalten: zwei Werte pro Seite, A/B für Plus/Minus oben, X/Y für Plus/Minus unten; Joystick zum Blättern, kein Druck erforderlich. Helligkeit in 5-Prozent-Schritten, automatisches Speichern und Rückkehr zur ersten Seite nach 20 Sekunden.

## Updates

Bei ausgeschalteter Fernsteuerung prüft das Gerät nach Verbindung mit dem Internet und anschließend alle sechs Stunden die [GitHub Releases](https://github.com/maximum1908/pico-rc-licht/releases). Die Webseite zeigt ein passendes, signiertes Update an. Erst „Version … installieren“ startet den Download. Es wird kein GitHub-Konto oder Token im Fahrzeug benötigt. Bei fehlender Netzwerkzeit übernimmt die Webseite automatisch die Uhrzeit des Browsers für die HTTPS-Prüfung.

Das komplette Paket wird zuerst in einen separaten Bereich geladen und geprüft. Die bisherige Anwendung und die Einstellungen werden gesichert. Nach einem Neustart bestätigt die neue Anwendung ihren gesunden Start; ein nicht bestätigter Teststart führt über den vorhandenen Wiederherstellungsloader zur vorherigen Version zurück. Fortschritt und Fehler sind auf Webseite und Display sichtbar.

Es handelt sich um **Updates der MicroPython-Anwendung**, nicht um einen Austausch der MicroPython-UF2-Firmware. Der stabile Wiederherstellungsloader wird per WLAN nicht ersetzt. Ohne Internet funktioniert die Lichtsteuerung weiter; ein Update wird dann nicht angeboten.

## Aktuelle Anschlüsse

| Funktion | Anschluss |
|---|---|
| Frontband, 37 LEDs: 6 + 25 + 6 | GP0 |
| Heck unten, 41 LEDs: 6 + 29 + 6 | GP4 |
| Heck oben, 25 LEDs: 8 + 9 + 8 | GP1 |
| Dachscheinwerfer, PWM 1 kHz | GP22 |
| Frontscheinwerfer, PWM 1 kHz | GP28 |
| RP1 TX → Pico RX, CRSF 420.000 Baud | GP27 / UART1 |
| UART1 TX, unbenutzt | GP26 |
| LCD | GP8/9/10/11/12/13 |

CH1 Gas/Bremse, CH2 Lenkung, CH7 Front-/Tagfahrlicht, CH9 Dach. Vorhandene Pull-downs an den PWM-Ausgängen und gemeinsame Masse beibehalten. Die Anwendung ist ausschließlich für diese Pin- und LED-Anordnung freigegeben.

## Entwicklung und Veröffentlichung

Python 3.12 und Node 24 verwenden:

```sh
python3 -m pip install -r requirements-dev.txt
python3 tools/bootstrap_defaults.py
python3 -B -m unittest discover -s tests -p 'test_*.py'
node tests/test_web.cjs
python3 -B tools/release.py verify --out releases/current
```

GitHub prüft zusätzlich Signaturverifikation, Browseranfragen und WLAN-Verbindung im Teststart mit dem echten MicroPython-1.29-Interpreter. TLS und Hardware benötigen ergänzend den Gerätetest.

**Version 2026.12.12.1 behebt den Absturz beim Blinken im Polizeimodus:** Ein unter MicroPython nicht unterstützter `slice(...)`-Aufruf wurde ersetzt. Der Fehler wurde mit dem echten MicroPython-Interpreter reproduziert; der neue Test prüft beide Muster, Blinkrichtungen, Frontband-Ausrichtungen und Bremslichtkombinationen.

**Version 2026.12.12.2 erweitert die Live-Vorschau auf alle 36 Einstellungen.** Die Werte wirken direkt, ohne die Schalterpositionen zu verändern; dauerhaft gespeichert wird über „Einstellungen speichern“.

**Prüfstatus:** Die lokalen Softwaretests sind bestanden. Die Prüfung des vollständigen GitHub-Updateablaufs und der Anzeige auf der RP2-Hardware wird separat dokumentiert. Details: [Prüfstatus](docs/PRUEFSTATUS.md).

Neue Versionen: [Veröffentlichungsablauf](docs/VEROEFFENTLICHUNG.md). Erstinstallation bzw. Umstieg von der vorhandenen WLAN-Version: [Installation und Wiederherstellung](docs/INSTALLATION.md). Sicherheitsmodell, Grenzen und Fremdkomponenten: [Technik](docs/TECHNIK.md).

Persönliche Konfiguration, WLAN-Passwörter, Gerätesicherungen und private Signierschlüssel gehören nicht ins Repository. `tools/bootstrap_defaults.py` erzeugt fehlende, nicht persönliche Standarddateien, ohne bestehende Dateien zu überschreiben.
