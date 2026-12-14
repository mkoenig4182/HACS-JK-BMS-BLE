# JK BMS (BLE) für Home Assistant

Integration für JK-BMS (Jikong) Batteriemanagementsysteme über Bluetooth LE.
Die Geräte werden **automatisch erkannt** (`JK_B2A8S20P`, `JK-B2A8S20P`, …) und
erscheinen unter **Einstellungen → Geräte & Dienste** als entdecktes Gerät.

Entwickelt und getestet mit einem **JK-B2A8S20P** (HW 11.x, FW 11.x), unterstützt
werden alle JK-BMS, die das JK02-Protokoll mit 32-Zellen-Frame sprechen.

> **Wichtig:** Das BMS erlaubt nur **eine** Bluetooth-Verbindung gleichzeitig.
> Solange Home Assistant verbunden ist, kann die JK-App nicht verbinden (und
> umgekehrt). Deshalb gibt es zwei Betriebsmodi.

## Installation

### HACS (empfohlen)

1. HACS → Integrationen → Drei-Punkte-Menü → **Benutzerdefinierte Repositories**
2. `https://github.com/mkoenig4182/HACS-JK-BMS-BLE` als **Integration** hinzufügen
3. **JK BMS (BLE)** installieren, Home Assistant neu starten
4. Unter *Geräte & Dienste* auf die Entdeckung warten → **Konfigurieren**

### Manuell

Ordner `custom_components/jk_bms_ble` nach `/config/custom_components/` kopieren
und Home Assistant neu starten.

## Einrichtung

- **Automatisch:** Das BMS wird im Bluetooth-Scan erkannt. Der Bestätigungsdialog
  zeigt Modell, Hardware, Firmware und Seriennummer (aus dem BMS gelesen).
- **Manuell:** Falls das BMS umbenannt wurde und der Name nicht mit `JK_`/`JK-`
  beginnt, über *Integration hinzufügen → JK BMS (BLE)* das Gerät aus der Liste
  wählen. Der manuelle Schritt prüft die Verbindung und liest die Identifikation.

Voraussetzung: ein Bluetooth-Adapter (oder ESPHome-Bluetooth-Proxy) in
Reichweite des BMS. Die JK-App muss während der Einrichtung getrennt sein.

## Betriebsmodi (Optionen)

| Modus | Verhalten |
| --- | --- |
| **Dauerverbindung** (Standard) | BMS bleibt verbunden, Werte im Sekundentakt, JK-App währenddessen blockiert. |
| **Intervall** | Home Assistant verbindet, liest einen Frame und trennt wieder (Standard 60 s, 10–3600 s einstellbar). Die JK-App bleibt nutzbar. |

Umstellen: Einstellungen → Geräte & Dienste → JK BMS (BLE) → **Konfigurieren**.

## Entitäten

**Sensoren:** Gesamtspannung, Strom, Leistung, Lade-/Entladeleistung, Ladezustand
(SOC), Gesundheitszustand (SOH), Rest- und Nennkapazität, Zyklen, geladene
Energie, Laufzeit, Zellspannungen (so viele wie das BMS meldet), Δ-Spannung,
höchste/niedrigste Zelle, MOSFET- und Zelltemperaturen, Balancer-Strom,
Balancer-Status, aktive Alarme, Zellwiderstände (standardmäßig deaktiviert).

**Binärsensoren:** Laden, Entladen, Balancing, Lade-MOSFET, Entlade-MOSFET, Alarm.

**Schalter:** Lade-MOSFET, Entlade-MOSFET, Balancer. Jede Änderung wird vom BMS
bestätigt (Settings-Frame) – schlägt die Bestätigung fehl, meldet Home Assistant
einen Fehler statt einen falschen Zustand anzuzeigen.

> Schalter greifen **real** in das BMS ein. Abschalten des Lade-MOSFET trennt
> die Ladung, Abschalten des Entlade-MOSFET den Lastausgang.

## Fehlersuche

- **Keine Entdeckung:** JK-App trennen, BMS in Reichweite bringen, Home Assistant
  neu starten oder die Integration manuell hinzufügen.
- **Diagnose:** Einstellungen → Geräte & Dienste → JK BMS → *Diagnose
  herunterladen*. Enthält Modus, Verbindungszustand, letzte Fehlermeldung,
  dekodierte Werte und den letzten Rohframe (Hex).
- **Logging:** In `configuration.yaml`:

  ```yaml
  logger:
    logs:
      custom_components.jk_bms_ble: debug
  ```

## Protokoll

- Service `0xFFE0`, Characteristic `0xFFE1` (Write + Notify)
- Befehle: 20 Byte ab `AA 55 90 EB`; Antworten: 300 Byte ab `55 AA EB 90`
- Frametypen: `0x01` Einstellungen, `0x02` Messwerte, `0x03` Geräteinfo
- Checksumme: 8-Bit-Summe aller Bytes außer dem letzten
- Die Geräteinfo enthält die Bluetooth-Passwörter im Klartext – sie werden bewusst
  nicht dekodiert und nie geloggt.

## Lizenz

MIT
