# Künftige Versionen veröffentlichen

Der private RSA-Signierschlüssel liegt ausschließlich unter `private/release-signing.pem` am Entwicklungsrechner. Separat sicher aufbewahren. Der öffentliche Prüfschlüssel ist in `pico/release_key.py` enthalten. Ohne den privaten Schlüssel können keine Updates für diese Installation signiert werden. Niemals einen neuen Schlüssel über einen bestehenden schreiben.

1. Quellcode ändern, Tests ausführen und `docs/RELEASE-NOTES.md` aktualisieren (maximal 2000 Zeichen).
2. Versionsnummer erhöhen: Format `YYYY.MM.DD.N`, mit `N` von 1 bis 99. Beispiel für eine Folgeversion:

   ```sh
   python3 tools/prepare_release.py 2026.12.11.8 --notes docs/RELEASE-NOTES.md
   python3 -B -m unittest discover -s tests -p 'test_*.py'
   node tests/test_web.cjs
   python3 -B tools/release.py verify --out releases/current
   ```

3. Änderungen einschließlich `releases/current/` in Git committen und nach `main` übertragen. Zugangsdaten und private Schlüssel bleiben durch `.gitignore` ausgeschlossen.
4. Der Workflow **Publish signed firmware** prüft Tests, Signatur und die exakte Übereinstimmung von Paket und Quellcode. Er erstellt zuerst einen Release-Entwurf, lädt alle Assets hoch und veröffentlicht erst danach die vollständige Version. Bei einem Fehler bleiben Entwürfe unveröffentlicht. Bereits veröffentlichte Versionsnummern werden nicht überschrieben.

GitHub verwendet nur seinen kurzlebigen Workflow-Token für das Veröffentlichen. Der private Signierschlüssel wird weder in GitHub-Secrets noch auf dem Pico gespeichert. Für den Geräteabruf müssen Repository und Releases öffentlich bleiben.

Assets: `release.json` (signiertes Manifest), `firmware.bin` (MicroPython-Anwendungsdateien), `Pico-RC-Licht-WLAN-Migration.zip` (einmaliger Umstieg über die bestehende Mac-Wartung). `firmware.bin` ist **keine UF2-Datei** und darf nicht auf ein BOOTSEL-Laufwerk kopiert werden.

Nach Veröffentlichung auf einem Fahrzeug testen: Sender ausschalten, Update auf der Startseite bestätigen, Neustart und Bestätigung abwarten, gespeicherte Einstellungen vergleichen. Ein lokaler bestandener Test ersetzt diesen Hardwaretest nicht.
