# Installation und Wiederherstellung

## Bestehender Pico mit WLAN-Wartung

Die vorhandene Version unterstützt bereits authentifizierte Wartung vom Mac. Damit lässt sich diese Erweiterung einmalig ohne USB übertragen. Die passende lokale Geräteschlüsseldatei verwenden; niemals veröffentlichen.

```sh
python3 tools/bootstrap_defaults.py
python3 computer/pico_wlan.py --host PICO_IP --device-file /privater/pfad/pico-wlan-GERAET.json update releases/current/Pico-RC-Licht-WLAN-Migration.zip
```

Der Client sichert vorher die Einstellungen, prüft die Geräteidentität und jedes übertragene Dateistück, startet die Anwendung neu und bestätigt ausschließlich einen fehlerfreien Teststart. Der bestehende Bootloader, `config.json`, `wifi.json`, `admin_key.json` und `secrets.py` werden nicht durch Paket-Standards überschrieben. Das alte Einzel-WLAN-Format wird weiter gelesen und beim Speichern in das Mehrfach-WLAN-Format übernommen.

Unter macOS kann `computer/curl_transport.py` als Transport für denselben authentifizierten Client verwendet werden, wenn Python keinen lokalen Netzwerkzugriff hat. Es ändert das Wartungsprotokoll nicht.

## Neues, leeres Gerät

Ein leeres Gerät benötigt zunächst passende MicroPython-Firmware und die Grundinstallation. `computer/install_usb.py` ist ausschließlich für diesen Erst- bzw. Reparaturfall vorgesehen, nicht für reguläre Updates. Vorher `tools/bootstrap_defaults.py` und die Paketprüfung ausführen. Benötigt `mpremote` und `pyserial`; es bewahrt vorhandene gültige Einstellungen und legt eine lokale Sicherung an.

## Fehler beim Update

- Download, Signatur oder Hardwareprüfung fehlerhaft: bisherige Anwendung läuft unverändert weiter.
- Stromunterbrechung vor Aktivierung: bisherige Anwendung bleibt aktiv; Download erneut starten.
- Absturz oder Stromunterbrechung während des Teststarts: stabiler Bootloader stellt die gesicherten Dateien und Einstellungen wieder her.
- Neue Anwendung bestätigt sich erst nach mindestens zehn Sekunden und 100 fehlerfreien Schleifendurchläufen. Der unabhängige Boot-Timer erzwingt nach 90 Sekunden einen Neustart, falls keine Bestätigung erfolgt.
- Die Rückkehr wird anschließend auf der Startseite angezeigt. WLAN-Zugänge und Geräteschlüssel bleiben erhalten.

Ein physischer Flashdefekt oder beschädigter unveränderter Bootloader kann nicht per Anwendungs-Update repariert werden. Für diesen Ausnahmefall die lokale Sicherung und USB verwenden.
