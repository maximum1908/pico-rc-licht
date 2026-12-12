Behebt den Absturz beim Blinken im Polizeimodus. Der bisherige slice(...)-Aufruf wird unter MicroPython nicht unterstuetzt und fuehrte beim Lenkeinschlag zum Abschalten aller Lampen und zum Verlassen der Empfangsschleife. Die sechs betroffenen Front-LEDs werden jetzt direkt kopiert; das Lichtbild und die Prioritaet von Blinker und Bremslicht bleiben erhalten.

Der Fehler wurde vor der Korrektur mit dem echten MicroPython-Interpreter reproduziert. Danach bestehen 178 Python-Tests und der MicroPython-Test mit 2400 Lichtzyklen: USA/Oesterreich, links/rechts, beide Frontband-Ausrichtungen, alle CH7-Stufen, mit/ohne Bremse und anschliessende PWM-/Empfangskommandos.

Die signierten GitHub-Updates und die WLAN-Weboberflaeche aus der vorherigen Version bleiben enthalten. Diese Version wurde nicht auf den Pico installiert. Hardwaretests und der vollstaendige GitHub-Updateablauf am Geraet sind weiterhin offen; siehe docs/PRUEFSTATUS.md.
