# Prüfstatus – 2026.12.12.3

Die Software und der Veröffentlichungsablauf sind vorbereitet. Die Geräteprüfung wurde wieder aufgenommen; die folgenden Softwaretests ersetzen keine Sichtprüfung der realen Anzeige und Beleuchtung.

## Auf dem Entwicklungsrechner geprüft

- 183 automatisierte Python-Tests, unter anderem Signaturprüfung, Gerätekompatibilität, Wiederherstellung, WLAN-Profile und Browser-API.
- Der gemeldete Absturz beim Blinken im Polizeimodus wurde vor der Korrektur im echten MicroPython-Interpreter reproduziert: `TypeError: can't create 'slice' instances`. Nach der Korrektur bestehen 2400 simulierte Lichtzyklen für USA/Österreich, beide Blinkrichtungen, beide Frontband-Ausrichtungen, alle CH7-Stufen, mit und ohne Bremse. Anschließende Empfangs- und PWM-Kommandos werden ebenfalls geprüft. Dieser Test läuft auch in GitHub Actions unter MicroPython.
- Kompatibilitätsprüfung mit dem echten MicroPython-1.29-Unix-Interpreter: RSA-Prüfung, HTTP-Verarbeitung, Browseranfragen und WLAN-Verbindung im Teststart. Der Unix-Test ersetzt keinen RP2-Hardwaretest.
- Browser-Tests für die Live-Vorschau aller 36 Einstellungen ohne Flash-Schreibvorgang, ausdrückliches Speichern, schnelle Änderungen während einer laufenden Anfrage, unvollständige Zahlen und konkurrierende Displayänderungen. Zusätzlich WLAN-Eingaben und Updatebestätigung.
- Lokale Ansicht der Webseite mit einer ausdrücklich gekennzeichneten Testumgebung ohne Fahrzeugzugriff.
- Signatur und exakte Übereinstimmung von Quellcode, Manifest und Installationspaket.

Die GitHub-Actions-Läufe am jeweiligen Release-Commit dokumentieren zusätzlich die Tests und Veröffentlichung. Ein grüner Workflow bestätigt keine Prüfung der angeschlossenen Elektronik.

Der Zwischenstand 2026.12.12.1 wurde per authentifizierter WLAN-Wartung installiert und bestätigt; die Einstellungen blieben erhalten. Der Benutzer sieht weiterhin nur Hintergrundbeleuchtung. Für die Diagnose steht jetzt ein separat autorisierter Displaytest zur Verfügung. Beim direkten GitHub-Abruf meldete das Gerät ENOMEM; dieser Ablauf ist daher noch nicht erfolgreich am Gerät nachgewiesen.

## Noch auf einem funktionsfähigen Gerät zu prüfen

- Polizeimodus und Blinker mit realem CRSF-Empfang und angeschlossenen LED-Leisten.
- Web-Einstellungen auf RP2 einschließlich der Korrektur für die dort nicht vorhandene Socket-Methode `getsockname()`.
- Netzwerkzeit bzw. Browser-Zeitübernahme und HTTPS-Verbindung zu GitHub unter MicroPython auf dem Pico.
- Vollständiges Update aus einem GitHub Release: Anzeige, Bestätigung, Download, Neustart und Bestätigung des Teststarts; anschließend Einstellungen vergleichen.
- Captive Portal mit den tatsächlich verwendeten Mobilgeräten. Das automatische Öffnen hängt vom Betriebssystem ab; `http://192.168.4.1` bleibt der direkte Zugang.

Die Migration einer früheren Zwischenversion und eine automatische Rückkehr zur vorherigen Anwendung wurden bereits am Gerät beobachtet. Das ist kein Nachweis für den vollständigen GitHub-Updateablauf dieser Version.
