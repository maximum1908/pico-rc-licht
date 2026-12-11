# Prüfstatus – 2026.12.11.7

Die Software und der Veröffentlichungsablauf sind vorbereitet. Die Arbeit am Fahrzeug ist auf Wunsch pausiert; diese Version wurde nicht auf den Pico übertragen.

## Auf dem Entwicklungsrechner geprüft

- 177 automatisierte Python-Tests, unter anderem Signaturprüfung, Gerätekompatibilität, Wiederherstellung, WLAN-Profile und Browser-API.
- Kompatibilitätsprüfung mit dem echten MicroPython-1.29-Unix-Interpreter: RSA-Prüfung, HTTP-Verarbeitung, Browseranfragen und WLAN-Verbindung im Teststart. Der Unix-Test ersetzt keinen RP2-Hardwaretest.
- Browser-Tests für alle 36 Einstellungen, Vorschau und Speichern, konkurrierende Displayänderungen, WLAN-Eingaben und Updatebestätigung.
- Lokale Ansicht der Webseite mit einer ausdrücklich gekennzeichneten Testumgebung ohne Fahrzeugzugriff.
- Signatur und exakte Übereinstimmung von Quellcode, Manifest und Installationspaket.

Die GitHub-Actions-Läufe am jeweiligen Release-Commit dokumentieren zusätzlich die Tests und Veröffentlichung. Ein grüner Workflow bestätigt keine Prüfung der angeschlossenen Elektronik.

## Noch auf einem funktionsfähigen Gerät zu prüfen

- Web-Einstellungen auf RP2 einschließlich der Korrektur für die dort nicht vorhandene Socket-Methode `getsockname()`.
- Netzwerkzeit bzw. Browser-Zeitübernahme und HTTPS-Verbindung zu GitHub unter MicroPython auf dem Pico.
- Vollständiges Update aus einem GitHub Release: Anzeige, Bestätigung, Download, Neustart und Bestätigung des Teststarts; anschließend Einstellungen vergleichen.
- Captive Portal mit den tatsächlich verwendeten Mobilgeräten. Das automatische Öffnen hängt vom Betriebssystem ab; `http://192.168.4.1` bleibt der direkte Zugang.

Die Migration einer früheren Zwischenversion und eine automatische Rückkehr zur vorherigen Anwendung wurden bereits am Gerät beobachtet. Das ist kein Nachweis für den vollständigen GitHub-Updateablauf dieser Version.
