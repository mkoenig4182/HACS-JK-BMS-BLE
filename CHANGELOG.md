# Changelog

Neue Einträge entstehen auf dem Branch `beta` und tragen im Titel die
Beta-Nummer (`## 0.8.6-beta.1`). Beim Stable-Release wird nur der Suffix
entfernt.

## 0.9.2-beta.1

- **Hassfest:** `services.yaml` nutzt jetzt einen Geräte-Selektor (kein
  `target`-Filter), `CONFIG_SCHEMA` ist fest im Modul verankert. Die beiden
  Fehler waren im vorigen Stand noch nicht wirksam

## 0.9.1-beta.1

Seit 0.8.3 haben sich Integration und Bedienung deutlich erweitert – hier
gebündelt:

- **Zwei Linien:** `stable` (freigegebene Version) und `beta` (Vorab-Versionen
  wie `0.8.13-beta.1`). HACS installiert Pre-Releases nie automatisch;
  Beta gibt es unter *Versionen anzeigen*. `release.sh` führt Beta- und
  Stable-Releases inklusive Tests, Rollback-Kopie und Pre-Release-Flag aus
- **Entitätenansicht:** Standard zeigt nur die wichtigen Mess-, Status- und
  Statistikwerte, Experte zusätzlich Diagnose, Geräteinfos und alle
  Einstellungen. Modus und Zusatzgruppen sind beim Einrichten und unter
  *Konfigurieren* wählbar; ausgeblendete Entitäten werden nur deaktiviert,
  nie entfernt
- **Eigene Entscheidungen zählen:** eine von Hand ein- oder ausgeschaltete
  Entität bleibt so, auch nach Neustart, Reload oder Moduswechsel
- **Diagnose sortiert:** Alterungskapazität, Zyklen, SOH und Laufzeit stehen
  jetzt in der Gruppe *Diagnose*
- **BMS-Uhr:** Button *Uhrzeit synchronisieren* und Dienst
  `jk_bms_ble.sync_clock` setzen die Uhr (Dienst auch ohne Quittung); der
  Zeitstempel wird jetzt als UTC ab 01.01.2020 dekodiert – vorher lag jede
  Uhr 8 Stunden daneben
- **Dokumentation:** README mit Inhaltsverzeichnis, Einstellungen schreiben,
  Diensten, Dashboard-Beispielen, Energie-Dashboard, bekannten Grenzen und
  Release-Ablauf; `requirements-test.txt`

Enthaltene Beta-Stände der Zwischenschritte: 0.8.4-beta.1, 0.8.5-beta.1,
0.8.5-beta.2, 0.8.6-beta.1, 0.8.7-beta.1, 0.8.7-beta.2, 0.8.9-beta.1,
0.8.9-beta.2, 0.8.10-beta.1, 0.8.10-beta.2, 0.8.11-beta.1, 0.8.11-beta.2,
0.8.12-beta.1.

<details>
<summary>Beta-Zwischenstände (übernommen)</summary>

## 0.8.13-beta.1

- **Hassfest-Fehler behoben:** Home Assistant erlaubt in
  `entity.<platform>.<key>` nur `name`, `state`, `state_attributes` und
  `unit_of_measurement` – die Beschreibungstexte liegen jetzt in
  `descriptions.json` (weiterhin im Entitäten-Register sichtbar)
- `services.yaml` nutzt für `sync_clock` einen Geräte-Selektor statt eines
  Gerätefilters im Ziel
- `CONFIG_SCHEMA = cv.config_entry_only_config_schema` ergänzt (Pflicht bei
  eigenem `async_setup`)

## 0.8.12-beta.1

- **Uhr stimmt wieder bei der Zeitumstellung:** der BMS-Zeitstempel wurde
  als Sekunden ab 01.01.2020 **UTC+8** dekodiert. Die Uhr über BLE zählt aber
  UTC ab demselben Datum – jede Uhr war 8 Stunden zu früh. Jetzt zählt der
  Stempel ab 01.01.2020 UTC
- Die Uhr wird beim Drücken/über den Dienst gesetzt (nicht automatisch)

## 0.8.11-beta.1

- **Dienst wird gefunden:** `jk_bms_ble.sync_clock` wurde beim Laden eines
  Eintrags registriert statt beim Aufbau der Integration – dadurch fehlte der
  Dienst in Home Assistant. Jetzt registriert ihn `async_setup`

## 0.8.10-beta.1

- **Dienst `jk_bms_ble.sync_clock`:** setzt die BMS-Uhr auch ohne den Button
  (Ziel: Gerät). Der Befehl wird gesendet, auch wenn die Firmware ihn nicht
  quittiert – Diy360R antwortet auf `0x6C` nicht, setzt die Uhr aber
- Der Button meldet dann keinen Fehler mehr, wenn keine Quittung kommt

## 0.8.9-beta.1

- **Eigene Entscheidungen zählen:** eine Entität, die du von Hand ein- oder
  ausschaltest, bleibt so – auch nach Neustart, Reload oder einem Moduswechsel.
  Der Uhr-Button lässt sich damit einmalig für Diy360R freigeben, ohne dass der
  nächste Setup ihn wieder ausblendet
- Wählst du im Optionsdialog eine andere Ansicht, gilt wieder die Ansicht

## 0.8.7-beta.1

- **Uhr-Button nur nach Freigabe:** der Button „Uhrzeit synchronisieren“ wird
  im Standard-Modus nicht erzeugt (die Konfigurationsgruppe ist dann
  ausgeblendet). 0.8.5-beta.1 hatte ihn versehentlich überall angezeigt

## 0.8.5-beta.1

- **Uhr-Button kommt bei jedem BMS:** das Geräteinfo-Frame (mit der Uhr-Angabe)
  trifft oft erst nach dem Aufbau der Plattformen ein; der Button „Uhrzeit
  synchronisieren“ wird jetzt nachgereicht. Diy360R hatte ihn bisher gar nicht
- **Diagnose „Hat Uhr“ ohne Einstellungs-Frame:** der Sensor wartet nicht mehr
  auf das Settings-Frame und ist sichtbar, sobald das Geräteframe da ist

## 0.8.4-beta.1

- **Zwei Linien:** `stable` (Standard, freigegebene Versionen) und `beta`
  (alle neuen Änderungen als Pre-Releases). HACS spielt Pre-Releases nie
  automatisch ein
- **`release.sh`:** `beta` bumpen/testen/taggen/als Pre-Release veröffentlichen,
  `stable` per Fast-Forward freigeben, `check` zeigt den Stand beider Linien
- CI prüft nur noch `beta` und `stable`

</details>

## 0.8.3

- **README:** Badge zum Öffnen der Repository-Dialoge in Home Assistant

## 0.8.2

- **Uhr-Button erscheint immer:** das Geräteinfo-Frame (mit der Uhr-Angabe)
  kommt oft erst nach den Plattformen an. Der Button „Uhrzeit synchronisieren“
  wird jetzt nachgereicht statt erst beim nächsten Neustart zu erscheinen
- **Hat Uhr auch ohne Settings-Frame:** der Diagnose-Sensor „Hat Uhr“ wartet
  nicht mehr auf das Einstellungs-Frame

## 0.8.1

- **Diagnose-Zuordnung:** Alterungskapazität, Zyklen, SOH und Laufzeit stehen
  jetzt in der Entitätengruppe **Diagnose** (bleiben in der Standardansicht
  sichtbar) – reine Sortierung, keine Werteänderung
- **Uhrzeit synchronisieren (neu):** Button im Abschnitt *Konfiguration*
  (sichtbar im Expertenmodus) setzt die Echtzeituhr des BMS auf die aktuelle
  Zeit von Home Assistant (Befehl `0x6C`, Sekunden ab 01.01.2020 UTC+8). Der
  Button erscheint nur bei BMS, die eine Uhr melden; der Befehl wird vor dem
  Senden auf Uhr-Unterstützung geprüft

## 0.8.0

- **Entitätenansicht (neu):** *Standard* zeigt nur die wichtigen Messwerte,
  Status- und Statistikwerte (Spannung, Zellen 1–8, Leistung, Ladezustand,
  Ladung, Zyklen, MOS-Temperatur, Strom, Balancing, Energiezähler, Zellspannung
  min/max/median/Ø/Delta, Laufzeit, SOH, die drei MOS-Schalter und die
  Kern-Binärsensoren). *Experte* zeigt zusätzlich Statistik, Geräteinfos,
  Diagnose und alle Einstellungen des BMS
- **Auswahl bei Einrichtung und später:** der Setup-Dialog und *Konfigurieren*
  bieten Modus und zusätzliche Gruppen (Leistungssensoren, Statussensoren,
  Statistik/Diagnose, Konfiguration). Ausgeblendete Entitäten werden nur
  deaktiviert, nicht entfernt und bleiben unter „Ausgeblendete Entitäten“
  aktivierbar; selbst deaktivierte Entitäten bleiben deaktiviert
- **Konfigurations-Entitäten** (Number, Select, weitere Schalter) erscheinen nur
  im Expertenmodus, lassen sich dort aber weiterhin frei setzen
- **Zelltyp als Text:** `lto` / `lipo` / `liion` / `lifepo4` / `titanate` /
  `unknown` statt einer Zahl (der alte Zahlensensor entfällt)
- **Beschreibungen:** jede Entität hat einen Beschreibungstext (Deutsch und
  Englisch), der im Entitäten-Register und in der Detailansicht erscheint
- **Migration 6:** bestehende Installationen starten im Expertenmodus, damit
  beim Update nichts verschwindet; danach ist der Modus umstellbar

## 0.7.2

- **Migrationen 4 und 5 laufen jetzt wirklich:** `JkBmsConfigFlow.VERSION` stand
  noch auf 3. Home Assistant überspringt `async_migrate_entry`, solange die
  Entry-Version mit der Flow-Version übereinstimmt – deshalb wurden die alten
  deutschen Entity-IDs und der Alt-Sensor nicht umbenannt/entfernt. Die
  Flow-Version ist jetzt an die Migrationsversion gekoppelt und ein Test prüft
  die Gleichheit
- Bestehende Einträge holen beim nächsten Start alle Migrationen nach: alten
  Kapazitäts-Sensor entfernen, standardmäßig deaktivierte Sensoren aktivieren,
  Energie-/Diagnose-/Einstellungs-Entities auf englische IDs umbenennen

## 0.7.1

- **Entity-IDs bleiben englisch:** Home Assistant leitet Entity-IDs sonst aus
  dem übersetzten Anzeigenamen ab (deutsche IDs wie `…_verbindungsstatus`).
  Jetzt wird die gespeicherte englische Basis vorgeschlagen; Anzeigenamen
  bleiben weiterhin Deutsch/Englisch übersetzt
- **Migration 5:** bereits mit 0.7.0 auf Deutsch angelegte Entity-IDs (u. a.
  Energiezähler, neue Sensoren, Number-/Select-/Switch-Einstellungen) werden
  auf die englischen IDs umbenannt; selbst umbenannte Entities bleiben unberührt

## 0.7.0

- **Volle Sensor-Abdeckung:** alle Werte des JK02_32S-Frames als Entitäten,
  u. a. Temperaturen 3–5, Heizstrom, Gerätezeit, aktive Zell-/Temperaturmasken,
  Schalterstatus, Roh-/Korrekturspannungen, Ladezustandscode, Zelltyp,
  Frame-Zähler, alle Countdowns, Geräteinfo-Felder (Modell, Hardware, Software,
  Seriennummer, Einschaltzähler, Benutzerdaten, unterstützte Befehle, Uhr),
  Kabelwiderstände 1–32 und Steuerflags
- **Einstellungen schreibbar (Vollkontrolle):** Zellspannungs-/SOC-/Leistungs-
  schwellen, Ströme, OCP/SCP-Verzögerungen und -Erholzeiten, Temperatur-
  schutzwerte, Zellenzahl, Nennkapazität, Heizung, Balancing, Smart Sleep,
  Portmodus und weitere Schalter als Number-/Select-/Switch-Entitäten
- **Sicherheitsgrenzen:** jede Änderung braucht ACK-Status `0x01` und einen
  neuen Settings-Frame mit passendem Wert; Bereichsprüfung und Befehls-Bitmaske
  blockieren Unzulässiges vor dem Senden. Kalibrierung, Werksreset, Daten
  löschen, Notfallbefehl, Passwort ändern und Zellchemie-Presets sind bewusst
  nicht als Entität vorhanden
- **Immer verfügbare Verbindungsdiagnose:** `connection_status` (`online` /
  `offline`) mit `last_error`, `last_data_at` und `offline_after` sowie
  Text-Sensor `last_error`; Mess- und Steuerentitäten bleiben bei fehlenden
  Daten `unavailable`
- **Kategorien & Namen:** schreibbare Systemeinstellungen sind `config`,
  Systemdiagnose/-infos `diagnostic`, Messwerte normale Sensoren; Entity-Keys
  und -IDs englisch, Anzeigenamen auf Deutsch und Englisch
- **Migration 4:** der alte schreibgeschützte Nennkapazitäts-Sensor wird
  entfernt (ersetzt durch die Number-Entität); Lade-/Entladeleistung und
  Zellwiderstände sind standardmäßig aktiviert

## 0.6.9

- **Energiezähler (neu):** „Geladene Energie“ und „Entladene Energie“ in kWh
  werden aus der Leistung der Frames integriert, dauerhaft gespeichert
  (`total_increasing`, 3 Nachkommastellen) und überstehen Neustarts/Reloads.
  Kein Zurücksetzen-Knopf; große Lücken (Verbindungsausfall) werden verworfen
- **Diagnose geschwärzt:** das Einstellungs-Passwort erscheint nicht mehr in
  Diagnosen (weder als Feld noch im Rohframe)

## 0.6.8

- **Zeitstempel aktualisiert sich wieder:** bei aktivem Aktualisierungsintervall
  wird der Zustand bei jeder Übergabe geschrieben (`force_update`). Vorher ließ
  Home Assistant den Zeitstempel bei unverändertem Wert stehen („Vor 1 Minute“
  trotz laufender Daten); der Recorder bekommt weiterhin nur einen Punkt pro
  Intervall
- **Dialog ohne UNCLOSED_TAG:** Platzhalter in der Beschreibung sind escaped
  (`&lt;name&gt;` statt `<name>`), das deutsche und englische Textpaket ebenso

## 0.6.7

- **Aktualisierungsintervall (neu):** neues Feld „Aktualisierung alle“ in
  *Konfigurieren*. Das BMS sendet etwa einen Frame pro Sekunde; 0 = jeder Frame
  (bisheriges Verhalten), 30 oder 60 = nur alle 30/60 s an Home Assistant und
  damit auch in den Recorder. Der Funkkontakt bleibt offen, Schalter und
  Passwort antworten weiterhin sofort
- Das Verbindungsintervall (Modus „Intervall“) bleibt davon getrennt

## 0.6.6

- **Umbenennen korrigiert:** die Basis eines Entity-Namens kommt jetzt aus dem
  gespeicherten englischen Namen (`strings.json`) statt aus der Entity-ID. Bei
  einem Gerät mit eigenem Namen (Präfix ohne Seriennummer) wurden sonst keine
  Entities gefunden und die IDs blieben auf der alten Bezeichnung

## 0.6.5

- **Name bei der Einrichtung:** neue Konfigurationen (auch über Discovery)
  können direkt benannt werden, Vorschlag ist die Seriennummer. Leer = Seriennummer
- **Umbenennen:** Name im Optionsdialog oder über den Geräte-Stift; Gerät und
  alle Entity-IDs folgen (`sensor.<name>_<messwert>`). Selbst umbenannte
  Entities behalten ihren Namen, der Link wird dafür nicht neu aufgebaut
- **Aufräumen alter IDs:** Entities aus der Zeit, als der Gerätename noch ein
  Kundenname war (`…_diy361ah_…`), werden umbenannt / entfernt (Migration 3)
- **Schalter repariert:** Bestätigung liest den Settings-Frame (0x96 antwortet
  mit Settings + Zelldaten, 0x97 nur mit Geräteinfos), kein Vertrauen mehr auf
  einen veralteten Schalterzustand, höchstens ein Wiederholungsversuch
- **Keine Deprecation-Warnungen mehr:** Geräte werden per
  `async_get_devices` / `async_get_device_by_identifier` (Argumente in der
  richtigen Reihenfolge) und `config_entry_id` gelesen

## 0.6.4

- **Discovery-Dialog ohne Adapterauswahl:** ein per Bluetooth entdecktes BMS
  zeigt nur noch das Einstellungs-Passwort, verbunden wird über den Scanner,
  der das Gerät gemeldet hat. Schlägt die Verbindung fehl, wird der Dialog mit
  Adapterauswahl wiederholt (der meldende Scanner ist vorausgewählt)
- Adapterauswahl hat jetzt einen echten Default statt nur einer Sortierung
- Manueller Dialog wählt nie einen Proxy per Raten vor (letzte Wahl, sonst
  lokaler Adapter)
- **Label-Fix:** HA 2026.12 speichert weder Adaptername noch MAC im
  Bluetooth-Eintrag (`unique_id` leer) – der lokale Adapter erscheint jetzt als
  „Bluetooth“ statt „Bluetooth-Proxy (A8:A0:92:DE:CD:66)“

## 0.6.3

- **Bluetooth-Discovery repariert:** neuere Firmware wirbt nur mit der
  Seriennummer (`411122C1369`), nicht mit `JK_*` – deshalb wurde kein Gerät
  angeboten. Erkannt wird jetzt über Service `ffe0`, Manufacturer-ID `0x2917`
  (im Manifest und in der Geräteliste) sowie den Seriennummernnamen

## 0.6.2

- **Schalter funktionieren:** die BMS-Quittung (20 Byte, Register 0xC8) wird
  jetzt aus der rohen Benachrichtigung gelesen; vorher verschluckte der
  Frame-Assembler sie, jeder Schreibvorgang galt als unbestätigt
- Schreibvorgang wartet wie Batmon ~1 s nach der letzten Datenabfrage, sonst
  quittiert das BMS den Befehl und verwirft ihn
- Keine Blind-Wiederholung des Schreibens mehr (jede Wiederholung = neue Last
  + weiterer Abfragezyklus); Bestätigung ist der zurückgemeldete Settings-Frame
- `settings` wird beim Schreiben nicht mehr geleert – das löste zusätzliche
  Geräteabfragen und im Anschluss Neuverbindungen (Piepen) aus
- Link- und Settings-Sensoren bekommen ihre Beschreibung im Basiskonstruktor,
  dadurch Entity-IDs mit Seriennummer

## 0.6.1

- **Kein Verbindungs-Loop mehr:** eine Verbindung, die steht aber keine Daten
  liefert, beendet die Integration dauerhaft (bis zum Reload). Vorher wurde
  nach dem Stale-Timeout erneut verbunden – das BMS piepte endlos
- Bei Abbruch einer funktionierenden Verbindung wird nach kurzer Pause neu
  verbunden (ein Piep, BMS war ohnehin wach)
- Blockierendes Datei-Lesen behoben: die Object-ID-Namen werden beim Import
  geladen, nicht im Event-Loop
- Zell-/Widerstandssensoren nutzen `translation_key` (IDs mit Seriennummer)

## 0.6.0

- **Entity-IDs einheitlich:** der Object-ID-Basisname kommt aus der
  hinterlegten Übersetzung (englisch), nicht mehr aus dem sprachabhängigen
  Anzeigenamen. Vorher entstanden je nach Reihenfolge/Sprache mal
  `sensor.<serial>_spannung`, mal nur `sensor.spannung` – jetzt immer
  `<Seriennummer>_<Name>`
- **Gerätename** ist die Seriennummer und wird nicht mehr durch ein leeres
  `name`-Attribut gelöscht
- Dauerhafte Verbindung: neu verbinden nur, wenn der Link wirklich weg ist,
  nach wie vor höchstens 5 Versuche, danach Ruhe bis zum Reload
  (eine Verbindung ohne Daten zählt als Fehlversuch)
- `device_registry.async_get_device` (Deprecation-Warnung ab HA 2026.12) wird
  nur noch auf älteren Versionen genutzt; neuere werden per
  `async_get_device_by_identifier`/`async_get_device_by_connection` abgefragt

## 0.5.5

- **Höchstens 5 Verbindungsversuche**, danach bleibt die Integration ruhig, bis
  sie neu geladen wird (Optionen geändert oder Home Assistant neu gestartet).
  Jedes Verbinden lässt das BMS piepen – kein Dauer-Piepen mehr.
- Kein stilles Wiederholen mehr im Transport: jeder Anlauf ist ein Versuch und
  pulsiert nicht im Hintergrund

## 0.5.4

- Kommandos an das BMS werden jetzt mit Antwort-Erwartung geschrieben (fällt bei
  Bedarf auf "ohne Antwort" zurück) – ohne das ignoriert die BMS-Firmware den
  Datenabruf, die Verbindung stand, aber es kamen keine Messwerte
- Der Ready-Frame des BMS (`AA 55 90 EB C8 01 01 … 44`) wird aus dem
  Datenstrom entfernt, damit er keinen Frame verschluckt

## 0.5.3

- Verbindungsaufbau robuster: bis zu 3 Versuche pro Link, jeder Versuch mit
  3 Versuchen des Retry-Helfers, 25 s Timeout und frischer Werbung
  (`ble_device_callback`) – behebt `Unlikely Error` beim ersten GATT-Zugriff
- Adaptererkennung nutzt die unterstützte Gerätesuche statt der in HA 2026.12
  veralteten Registry-Map
- Gerätesuche der Integration nach Identifier (nicht mehr über `connections`),
  dadurch keine Verwechslung mit alten Batmon-Geräten

## 0.5.2

- **Entity-IDs korrigiert:** die Entitäten tragen jetzt `translation_key` statt
  fester Namen. Vorher wurde die ID nur aus dem Namen gebildet
  (`sensor.aged_capacity`), jetzt steht das Gerät davor
  (`sensor.411122c1369_aged_capacity`, mit dem Gerätenamen `<Seriennummer>
  (<Pack>)` wie bei Batmon auch `sensor.411122c1369_diy360ah_aged_capacity`)
- Die Entity-IDs werden bei bestehenden Einträgen einmalig neu vergeben

## 0.5.1

- Gerät heißt jetzt mit der Seriennummer (nicht mehr unbenannt), ein selbst
  vergebener Name bleibt
- Lokaler Adapter wird wieder als `Bluetooth` erkannt: Home Assistant 2026.12
  speichert die Adapterdaten nicht mehr im Eintrag, der Name `hci0 (MAC)` und
  die Bluetooth-Verbindung des Geräts werden ausgewertet

## 0.5.0

- **Entitäten wie bei Batmon benannt** (`Voltage`, `Current`, `Soc`, `Soh`,
  `Cell Volt 1` …, `Cell Volt min/max/average/median/delta`, `Cell Index min/max`,
  `Num_cycles`, `Charge`, `Capacity`, `Aged_capacity`, `Total_charge_throughput`,
  `Mos_temperature`, `Uptime`; Schalter `charge`/`discharge`/`balance`;
  Binärsensoren `battery charging`, `charge switch`, `discharge switch`,
  `problem`). Nach der Umstellung auf den Gerätenamen `<Seriennummer> (<Pack>)`
  (automatisch, wenn das BMS so heißt wie in Batmon, z. B. `411122C1369
  (Diy360Ah)`) bleiben bestehende Entity-IDs und Statistiken gültig.
- Neue Sensoren wie in Batmon: `Aged_capacity`, `Cell Volt min/max/median`,
  `Link connects`, `Link age`, `Num_samples`
- Gerätename ist nur noch die Geräte-ID (Seriennummer); ein eigener Name lässt
  sich in Home Assistant vergeben und bleibt erhalten
- Assistent-Version 2: beim Update werden alte Entitäten einmalig neu angelegt
  (neue Namen), ein selbst vergebener Gerätename bleibt
- `device_registry.async_get_device` (ab HA 2027.8 entfernt) ersetzt

## 0.4.6

- Verbindungsaufbau mit bis zu 3 Versuchen im Abstand von 4 s: hält die
  JK-App oder ein anderes Programm das BMS noch, wird kurz gewartet statt
  5 Minuten Pause zu machen
- Fehlversuche stehen nur noch im Debug-Log, die erfolgreiche Verbindung
  bleibt als Warnung sichtbar

## 0.4.5

- Fehlerbehebung: der Verbindungsaufbau nach einem abgelehnten Versuch wurde
  nicht wiederholt, weil die Wartezeit bereits auf 5 Minuten stand

## 0.4.4

- Diagnose: Verbindungsaufbau des BMS wird als Warnung protokolliert
  (`connected`, `not in reach`, `connect failed`), damit das Systemprotokoll
  den Grund für fehlende Werte zeigt

## 0.4.3

- **Bluetooth-Suche repariert:** Home Assistant 2026.12 meldet Werbepakete mit
  Adresse in Großbuchstaben (`C8:47:80:2A:3B:51`). Verbindung, Scan-Callback
  und Adapterliste versuchen jetzt beide Schreibweisen – zuvor blieb jeder
  Verbindungsversuch bei „Das BMS ist über Bluetooth nicht sichtbar.“
- Einrichtung wartet kurz (bis 25 s) auf ein frisches Werbepaket, statt sofort
  abzubrechen
- Lokaler Adapter heißt wieder `Bluetooth` (erkannt an der Adapter-Adresse),
  Proxys bleiben `Bluetooth-Proxy (<Adresse>)`
- Neue Meldung, wenn das BMS die Verbindung beendet (JK-App oder anderes
  Programm gerade verbunden)

## 0.4.2

- Einrichtung an **deinem** System verifiziert: die Geräteliste enthält nur die
  JK-BMS-Geräte (`411122C1369`, `411122C1853`), kein Fremdgerät mehr
- Debug-Ausgabe der angebotenen Geräte entfernt

## 0.4.0

- Einrichtung zeigt **nur** JK-BMS-Geräte (Name `JK_*` oder JK-Dienst), keine
  anderen Geräte im Funkbereich mehr
- Kein Gerät sichtbar → Adresse als Textfeld eintragen; nach einem Fehlversuch
  bleibt das Textfeld stehen (keine endlos ladende Auswahlliste)
- Diagnose zählt keine fremden Geräte mehr auf

## 0.3.9

- Rettungsnetz für den Einrichtungsdialog: nach einem Fehlversuch (oder nach
  drei Versuchen) wird das Gerät als Textfeld abgefragt statt als Liste. Damit
  funktioniert die Einrichtung auch, wenn das Frontend eine Liste nicht
  vollständig anzeigt
- Geräteliste mit kurzen Namen (`411122C1369 (c8:47:80:2a:3b:51)`)

## 0.3.8

- Geräte der Bluetooth-Integration werden ohne veraltete Registry-Aufrufe
  erkannt (keine Deprecation-Warnung mehr, stabil in Home Assistant 2026.x)

## 0.3.7

- Debug-Ausgabe der Geräteverbindungen (Adressen), um die Geräteliste
  zuzuordnen

## 0.3.6

- Fehler behoben: die Gerätesuche nach einer Bluetooth-Adresse nutzt den
  Verbindungsindex der Geräteregistry (kein Fehler 500 und keine veralteten
  Aufrufe mehr)

## 0.3.5

- Fehler behoben: `async_get_device_by_connection` erwartet in Home Assistant
  2026.12 den Eintrag als erstes Argument (vorher Fehler 500 beim Öffnen der
  Einrichtung)

## 0.3.4

- `device_registry.async_get_device` ist nicht mehr im Gebrauch (ab Home
  Assistant 2027.8 entfernt); die Integration sucht Geräte über eine Funktion,
  die auch in HA 2026.12 vorhanden ist
- Ausführlichere Debug-Ausgaben beim Einrichten: Adapterquellen, Gerätequellen
  und das gewählte Bluetooth-Gerät
- Geräteliste zeigt nur noch Geräte der Bluetooth-Integration (Adapter dieses
  Hosts oder bereits registriert), nicht jedes Advertisement

## 0.3.3

- Debug-Ausgaben im Einrichtungsdialog (Adapter, erkannte Scanner, Geräteauswahl)
  für die Fehlersuche per Protokoll

## 0.3.2

- Einrichtung zeigt immer ein Formular: ohne sichtbares Gerät gibt es ein
  Adressfeld statt eines Abbruchs (die fehlerhafte Ausnahme ohne Argument
  führte zu einem hängenden Flow)
- Nur Bluetooth-Geräte und BMS-Geräte aus anderen Integrationen werden
  angeboten, kein fremdes Advertisement mehr (z. B. der Fernseher)

## 0.3.1

- Geräteliste zeigt nur noch Bluetooth-Geräte und BMS-Geräte (aus anderen
  Integrationen wie Batmon), nicht mehr jedes Advertisement im Funkbereich
- Antwortet ein Gerät gerade nicht, bietet der Dialog es trotzdem an (kein
  `device_not_visible` mehr, wenn es zuletzt gesehen wurde)

## 0.3.0

- Adapter-Erkennung über die Geräte der Bluetooth-Einträge: nur Einträge mit
  Bluetooth-Verbindung gelten als lokaler Adapter, Proxys nie. Der lokale
  Adapter heißt dadurch auch neben einem Proxy `Bluetooth`

## 0.2.9

- Adapter-Erkennung richtiggestellt: nur die Geräte der Bluetooth-Konfiguration
  werden ausgewertet, ESPHome-Proxys werden nicht mehr als lokaler Adapter
  eingeordnet. Der lokale Adapter heißt dadurch auch neben einem Proxy
  `Bluetooth`

## 0.2.8

- Lokaler Adapter wird auch neben einem Proxy als `Bluetooth` beschriftet: die
  Integration liest die Adapter des Hosts aus der Bluetooth-Konfiguration,
  statt sich auf das Namensschema zu verlassen

## 0.2.7

- Auswahlfeld heißt jetzt kurz `Bluetooth` (ohne geratenes `hci0`), da Home
  Assistant den Adapter unter seiner MAC führt

## 0.2.6

- Neue Optionen: **ohne Daten als nicht verfügbar markieren** (Standard an) und
  **Offline nach** in Minuten (Standard 5). Kommen keine Daten, gehen alle
  Entitäten auf `unavailable`, statt ewig die letzten Werte zu zeigen; nach dem
  ersten neuen Frame sind sie sofort wieder da. Im Intervall-Modus gilt
  mindestens das Doppelte des Abfrageintervalls plus 45 s
- Einrichtung prüft das Gerät über jeden Scanner: löst kein Adapter aus, wird
  kein Weg zu einem anderen Scanner mehr abgelehnt (`device_not_visible`)
- Lokaler Adapter heißt im Auswahlfeld `Bluetooth` – auch wenn Home Assistant
  ihn unter seiner MAC (`a8:a0:92:de:cd:66_adapter`) listet –, ESPHome-Geräte
  weiterhin `Bluetooth-Proxy (<source>)`
- Diagnose enthält `available`, `offline_after` und `last_data_at`

## 0.2.5

- Kompatibilität mit Home Assistant ohne `probatio` (Fallback auf voluptuous),
  wichtig für die Test-Umgebung und ältere Installationen
- Hassfest: nicht unterstützte Brand-Datei `icon.svg` entfernt (erlaubt sind
  `icon.png`, `icon@2x.png`, `logo.png` usw.)
- Manifest mit gültigen Kategorien ergänzt (`energy.solar_batteries`, `hubs_protocols.wireless_protocols`)

## 0.2.4

- README nennt nur das Werkspasswort `12345678`, keine individuellen Passwörter
- Verbindungsaufbau über den gewählten Adapter nutzt keinen „besten“ Scanner mehr
  (`async_scanner_devices_by_address` statt `async_ble_device_from_address`),
  dadurch bleibt der Pfad über den lokalen Adapter bzw. Proxy erhalten

## 0.2.3

- Einrichtungsdialog mit den Feldwerten in der Antwort (Anzeige der aktuellen
  Auswahl in neuen Frontends), Auswahl wird beim erneuten Absenden übernommen
- Adapter wird nur akzeptiert, wenn er in der Liste steht; ein Gerät, das nur
  passiv gesehen wurde, übernimmt beim Auswählen seinen Scanner als Adapter
- `async_on_form_change` für Stream-Updates: Passwort wird schon beim Tippen
  übernommen, ohne die Geräteauswahl zu verwerfen
- Der Absturz (leere Antwort `type: null`) bei nicht passender Adapterauswahl ist
  behoben; ohne Geräte gibt es ein Textfeld statt eines Fehlers
- Das Passwort wird beim Verbinden mit dem im BMS gespeicherten verglichen und
  im Dialog als Hinweis gemeldet, es blockiert die Einrichtung aber nicht

## 0.2.2

- Adapterauswahl zeigt jetzt **alle** Adapter und Proxys der Installation, der
  Adapter des Geräts steht oben und ist vorausgewählt
- Klare Beschriftung: `Dongle (hci0_adapter)` für lokale Adapter,
  `Bluetooth-Proxy (<source>)` für ESPHome-Proxys (vorher war der lokale Adapter
  fälschlich als Proxy beschriftet)
- Wird kein Adapter gewählt, verbindet die Integration über den Scanner, der das
  Gerät zuletzt gesehen hat

## 0.2.1

- Geräteliste enthält auch Geräte, die gerade nicht verbunden werden können
  (das BMS sendet keine Werbung, solange App/HA verbunden sind), statt sie zu
  verschweigen
- Adapterliste übernimmt alle Bluetooth-Einträge der Installation, wenn kein
  Scanner das Gerät aktuell sieht
- Klarere Fehlermeldung, wenn das BMS nicht sichtbar ist, getrennt von
  „Gerät unbekannt/ausgeschaltet“

## 0.2.0

- **Bluetooth-Adapter im Einrichtungsdialog wählbar** (lokaler Adapter oder
  ESPHome-Proxy); der Adapter wird am Eintrag gespeichert und für alle
  Verbindungen verwendet
- **Einstellungs-Passwort**: wird eingegeben, beim Verbinden mit dem im BMS
  gespeicherten Passwort abgeglichen (Werkseinstellung `12345678`), niemals
  ans BMS gesendet und nie in Logs oder Diagnosen angezeigt. Weicht es ab,
  verweigert die Integration Schreibzugriffe
- Decoder nach der offiziellen JK02-Tabelle korrigiert: Strom/Leistung
  (Entladen = negativem Strom), Alarm-Bits, Heizer, Ladestatus, Zelltyp
- Befehle werden bestätigt (ACK-Frame `0xC8`) und bei Bedarf einmal wiederholt
- Datenstrom-Watchdog: neue Frames anfordern, nach 90 s ohne Daten neu verbinden
- Brand-Assets unter `custom_components/jk_bms_ble/brand/` für HACS
- Schalter behalten den gelernten Zustand, solange noch kein Settings-Frame da ist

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
