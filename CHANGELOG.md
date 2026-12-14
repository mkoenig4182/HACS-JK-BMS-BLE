# Changelog

## 0.1.4

- Brand-Assets (`icon.png`, `icon.svg`) in `custom_components/jk_bms_ble` und `brand/`
  für HACS und die Geräteanzeige

## 0.1.3

- Kategorien wieder entfernt (Schlüssel ist in HA noch nicht gültig)
- Tests erlauben den D-Bus-Socket, damit das Bluetooth-Setup in der CI läuft

## 0.1.2

- Manifest um Kategorien ergänzt (HACS-Prüfung)
- CI installiert die Zusatzabhängigkeiten des Bluetooth-Setups (`aiousbwatcher`, `pyserial`)

## 0.1.1

- Verbindungsaufbau robuster: die erste GATT-Verbindung wird nur einmal versucht
  (der zweite Versuch innerhalb von `establish_connection` kann bei einer
  blockierten Einzelverbindung Minuten dauern), Wiederholungen übernimmt die
  Reconnect-Schleife mit Backoff
- Bei unbekannter Zellanzahl werden Zellen 9–32 nachgeliefert, sobald der
  Settings-Frame eintrifft; Diagnoseentitäten sind ohne Settings sofort verfügbar

## 0.1.0

Erste Version.

- Automatische Bluetooth-Erkennung von JK BMS (`JK_*`, `JK-*`) inklusive
  Bestätigungsdialog mit Modell, Hardware, Firmware und Seriennummer
- Manuelle Einrichtung über die Liste der Bluetooth-Geräte, wenn das BMS umbenannt wurde
- Eigener JK02-32S-Decoder (Frames 0x01/0x02/0x03, Checksummenprüfung, Reassembly)
- Dauerverbindung und Intervall-Modus (Standard 60 s) umschaltbar
- Sensoren für Zellspannungen, Ströme, Leistung, SOC, SOH, Kapazitäten, Zyklen,
  Temperaturen, Balancer und Alarme
- Binärsensoren für Laden, Entladen, Balancing, MOSFETs und Alarm
- Schalter für Lade-MOSFET, Entlade-MOSFET und Balancer mit Bestätigung durch das BMS
- Diagnose-Download mit Rohframe für die Fehlersuche
