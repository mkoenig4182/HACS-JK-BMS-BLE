# JK BMS (BLE) für Home Assistant

Integration für JK-BMS (Jikong) Batteriemanagementsysteme über Bluetooth LE.
Die Geräte werden **automatisch erkannt** (`JK_B2A8S20P`, `JK-B2A8S20P`, …) und
erscheinen unter **Einstellungen → Geräte & Dienste** als entdecktes Gerät.

Entwickelt und getestet mit einem **JK-B2A8S20P** (HW 11.x, FW 11.x), unterstützt
werden alle JK-BMS, die das JK02-Protokoll mit 32-Zellen-Frame sprechen.

> **Wichtig:** Das BMS erlaubt nur **eine** Bluetooth-Verbindung gleichzeitig.
> Solange Home Assistant verbunden ist, kann die JK-App nicht verbinden (und
> umgekehrt). Deshalb gibt es zwei Betriebsmodi.

## Beta & Stable

Das Repository hat zwei Linien:

| Branch | Inhalt | Für wen |
| --- | --- | --- |
| `stable` (Standard) | freigegebene Releases `0.8.4`, `0.9.0`, … | normale Nutzung |
| `beta` | alle neuen Änderungen als Vorab-Releases `0.8.4-beta.1` … | zum Testen |

HACS installiert ohne Zutun nur die Stable-Versionen. Eine Beta gibt es unter
**HACS → JK BMS (BLE) → Drei-Punkte-Menü → Versionen anzeigen**; Pre-Releases
werden nie automatisch eingespielt.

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

- **Automatisch:** Das BMS wird im Bluetooth-Scan erkannt. Im Dialog werden
  **Bluetooth-Adapter** (lokaler Adapter oder ESPHome-Proxy) und das
  **Einstellungs-Passwort** gewählt.
- **Manuell:** Falls das BMS umbenannt wurde, über *Integration hinzufügen →
  JK BMS (BLE)* Gerät, Adapter und Passwort auswählen.

Der Adapter wird mit dem Eintrag gespeichert – alle Verbindungen laufen danach
über genau diesen Adapter/Proxy.

### Einstellungs-Passwort

Die JK-App fragt beim Verbinden nach einem Passwort (`Verify Pwd.`). Ab Werk ist
das `12345678`, an eigenen Geräten oft ein selbst vergebenes Passwort.

Das Passwort wird vom BMS **im Klartext im Geräteinfo-Frame** übertragen und
von der App nur lokal geprüft – das BMS selbst verlangt es nicht. Die Integration
liest es beim Verbinden aus, zeigt es **nie** in Logs oder Diagnosen an und
verweigert Schreibzugriffe, wenn das eingetragene Passwort nicht zum BMS passt.

## Betriebsmodi (Optionen)

| Modus | Verhalten |
| --- | --- |
| **Dauerverbindung** (Standard) | BMS bleibt verbunden, Werte im Sekundentakt, JK-App währenddessen blockiert. |
| **Intervall** | Home Assistant verbindet, liest einige Frames und trennt wieder (Standard 60 s, 10–3600 s einstellbar). Die JK-App bleibt nutzbar. |

Umstellen: Einstellungen → Geräte & Dienste → JK BMS (BLE) → **Konfigurieren**.
Dort ist auch das Passwort änderbar.

### Verfügbarkeit

Akku-BMS sind nicht immer online. Mit **ohne Daten als nicht verfügbar
markieren** (Standard an) und **Offline nach** (Standard 5 min) gehen alle
Entitäten des Geräts auf `unavailable`, sobald so lange keine Daten kamen –
statt dauerhaft alte Werte zu zeigen. Kommt wieder ein Frame, sind die Werte
sofort zurück. Im Intervall-Modus gilt mindestens das Doppelte des
Abfrageintervalls plus 45 s, damit Schlafphasen nicht flackern. Ohne die Option
behalten die Entitäten ihre letzten Werte.

Der Verbindungsaufbau ist selbstheilend: bleibt der Datenstrom aus (typisch bei
JK-Firmware nach einigen Stunden), fordert die Integration neue Frames an und
baut nach 90 s ohne Daten die Verbindung neu auf.

## Entitätenansicht (Standard / Experte)

Beim Einrichten und unter **Konfigurieren** wird zwischen **Standard** und
**Experte** gewählt:

- **Standard:** Gesamtspannung, Zellen 1–8, Leistung, Lade-/Entladeleistung,
  Ladezustand, Ladung, Ladezyklen, MOS-Temperatur, Strom, Balancing-Status,
  Gerätename, Energiezähler, Laufzeit, SOH sowie Zellspannung
  min/max/median/Ø/Delta und die Kern-Binärsensoren.
- **Experte:** zusätzlich Statistik, Geräteinfos, Diagnose (inkl.
  Verbindungsstatus, Alarme, Countdowns) und **alle Einstellungen**.

Alle anderen Entitäten sind nur **deaktiviert**, nie entfernt: sie stehen unter
*Einstellungen → Entitäten → Ausgeblendete* und lassen sich jederzeit von Hand
aktivieren. Selbst deaktivierte Entitäten bleiben deaktiviert. Zusätzliche
Gruppen (z. B. „Zellen 9–32“ oder „Kabelwiderstände“) können schon in der
Standardansicht dazugewählt werden.

## Entitäten

Die Integration bildet die Werte des JK02_32S-Frames vollständig ab:

**Sensoren (Messwerte):** Gesamtspannung, Strom, Leistung, Lade-/Entladeleistung,
Ladezustand (SOC), Gesundheitszustand (SOH), Rest- und Nennkapazität, Zyklen,
geladene und entladene Energie, Laufzeit, Zellspannungen, Δ-Spannung, höchste/
niedrigste Zelle, Zell-/MOSFET-/weitere Temperaturen, Balancer- und Heizstrom.

**Diagnose (`diagnostic`):** aktive Alarme und Fehlernamen, Geräteinfo (Modell,
Hardware, Software, Seriennummer, Einschaltzähler, Benutzerdaten, unterstützte
Befehle, Uhr), Zellmasken, Schalterstatus, Roh-/Korrekturwerte, Countdowns,
Kabelwiderstände 1–32, `connection_status` (`online`/`offline` mit
`last_error`, `last_data_at`, `offline_after`) und `last_error`.

**Binärsensoren:** Laden, Entladen, Balancing, Lade-/Entlade-MOSFET, Alarm,
Vorladen, Heizung, Ladegerät angeschlossen, PCL-Modul.

**Einstellungen (`config`, schreibbar):**
- **Schalter:** Lade-/Entlade-MOSFET, Balancer, Heizung, Temperatursensoren
  deaktivieren, GPS-Heartbeat, Display immer an, Spezialladegerät, Smart Sleep,
  PCL-Modul deaktivieren, zeitgesteuerte Speicherung, Float-Modus, weitere
  OCP-/GPS-Optionen.
- **Zahlen:** Zell-UVP/OVP inkl. Erholung, Balancing-/SOC-Spannungen, max.
  Lade-/Entladestrom, OCP/SCP-Verzögerungen und -Erholzeiten, Temperaturschutz,
  Zellenzahl, Nennkapazität, Balancing-Startspannung, Heizungsstart/-stopp,
  Smart-Sleep-Verzögerung u. a.
- **Auswahl:** Multiplexer-Anschlussmodus.
- **Button:** *Uhrzeit synchronisieren* (nur bei Modellen mit Echtzeituhr) setzt
  die BMS-Uhr auf die Zeit von Home Assistant.

Jede Änderung wird vor dem Senden geprüft (Bereich, Befehls-Bitmaske) und muss
vom BMS per ACK-Status `0x01` und neuem Settings-Frame mit passendem Wert
bestätigt werden; sonst meldet Home Assistant einen Fehler statt einen falschen
Zustand anzuzeigen.

> Einstellungen greifen **real** in das BMS ein – inklusive Schutzgrenzen und
> Lade-/Entlade-MOSFETs. Kalibrierung, Werksreset, Daten löschen, Notfallbefehl,
> Passwort ändern und Zellchemie-Presets sind bewusst nicht als Entität
> vorhanden.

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
- Jeder Befehl wird vom BMS mit einem 20-Byte-Frame (Register `0xC8`) bestätigt

## Lizenz

MIT

[![Open your Home Assistant instance and show the add app repository dialog with a specific repository URL pre-filled.](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fmkoenig4182%2FHACS-JK-BMS-BLE)
