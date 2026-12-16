# Plan: Entitäten-Staffelung (Default/Experte), Gruppen, Beschreibungen

Stand 0.7.2 → Ziel 0.8.0. Grundlage: Rückfrage des Nutzers (zu viele Entitäten),
abgestimmte Antworten: One-Shot beim Update, Konfiguration nur sichtbar (nicht
gesperrt, Variante A), Zelltyp als ENUM-Text, Tooltips = Beschreibungstexte in
`strings.json` + Entity-Register.

## 1. Datenmodell (config entry `data`)

| Schlüssel | Werte | Bedeutung |
| --- | --- | --- |
| `entity_mode` | `default` / `expert` | Grundraster |
| `entity_groups` | Liste von Gruppen-Schlüsseln | gezielt aktivierte Gruppen zusätzlich zum Kern |

Die Optionen (`options`) der Integration bleiben unverändert; Modus/Gruppen
liegen in `data`, damit die Setup-Phase sie ohne Extra-Ladepfad kennt.

## 2. Tier-Klassen (`tiers.py`)

- `core` – immer an.
- `groups` – Default-Satz: im Modus `default` aus, im Modus `expert` an;
  einzeln über `entity_groups` zuschaltbar.
- `statics` – immer aus (Roh-/Korrekturwerte, Masken, Countdowns, Zähler).

Entscheidungstabelle `(mode, groups, tier) -> sichtbar?`:

```
core    -> immer sichtbar
statics -> nie (nur manuell durch den Nutzer)
groups  -> mode == expert oder group in entity_groups
```

Für Zellen/Kabelwiderstände, die oberhalb der Zellenzahl liegen: keine eigene
Regel – sie bleiben `groups` und damit je nach Modus aus/an (bewusst statisch,
weil die Zellenzahl bei manchen BMS schwankt).

## 3. Zuordnung (verbindlich)

### Leistung / Messwerte
- `core`: `total_voltage`, `cell_voltage_1..8`, `power`, `charging_power`,
  `discharging_power`, `state_of_charge`, `capacity_remaining`, `cycle_count`,
  `mosfet_temperature`, `current`, `temperature_1`, `temperature_2`,
  `device_model`, `device_name`
- `groups` (Expert): `balance_current`, `heating_current`, `capacity_nominal`,
  `temperature_3`, `temperature_4`, `temperature_5`, `cell_voltage_9..32`
- `statics`: keine (Zellwiderstände siehe Statistik)

### Status
- `core`: `charging`, `discharging`, `balancing`, `fault`
- `groups`: `charging_mosfet`, `discharging_mosfet`, `heater`, `precharging`,
  `charger_plugged`, `pcl_module`, `faults`, `fault_names`,
  `connection_status`, `last_error`, `device_time`, `link_connects`
- `statics`: `enabled_cells_mask`, `charge_status`, `charge_status_time`,
  `switch_status_mask` (`balancer_status` bleibt `core`)

### Statistik / Diagnose
- `core` (als `diagnostic`): `energy_charged`, `energy_discharged`,
  `total_runtime`, `state_of_health`, `aged_capacity`, `cycle_count` – in der
  Standardansicht sichtbar, aber in der Entitätengruppe „Diagnose“
- `core`: `cell_voltage_min`, `cell_voltage_max`, `cell_voltage_median`,
  `average_cell_voltage`, `delta_cell_voltage`
- `groups` (Expert): `total_charging_cycle_capacity`, `min_voltage_cell`,
  `max_voltage_cell`, `cell_resistance_1..8`, `device_power_on_count`,
  `device_hardware_version`, `device_software_version`, `manufacturing_date`,
  `device_serial_number`, `wire_resistance_1..32`, `cell_type`,
  `charge_current_sensor_voltage`, `discharge_current_sensor_voltage`,
  `emergency_time_countdown`
- `groups` (Experte) zusätzlich: `device_supported_commands`
- `statics`: `link_age`, `num_samples`, `detail_log_count`,
  `battery_voltage_raw`, `battery_voltage_correction`, `user_alarm`,
  `user_alarm_2`, `device_user_data`, `device_user_data_2`,
  `cell_resistance_9..32`, `data_field_enable_control`,
  `charge_scp_recovery_countdown`, `charge_ocp_recovery_countdown`,
  `discharge_scp_recovery_countdown`, `discharge_ocp_recovery_countdown`,
  `discharge_current_correction`, `frame_counter`, `device_address`,
  `device_has_clock`, `smart_sleep_countdown`, `settings_controls`,
  `temperature_sensor_presence`, `wire_resistance_warning`,
  `cell_uvp_recovery_countdown`, `cell_ovp_recovery_countdown`
  (zusätzlich bereits in `groups`: `emergency_time_countdown` wie oben)

### Konfiguration
- `core` (immer sichtbar/änderbar): `switch.charging_mosfet`,
  `switch.discharging_mosfet`, `switch.balancer`
- `groups` (nur sichtbar im Expertenmodus, immer änderbar):
  alle `number`-Settings, `select.multiplexed_port_mode`,
  alle übrigen `switch`-Settings inkl. `heating_switch`

## 4. Gruppen-Schlüssel für den Dialog (übersetzt)

`battery_cells` (Zellen 9–32), `temperatures` (Temp. 3–5), `capacity`
(Nennkapazität, Balancer-/Heizstrom), `cell_resistance`, `wire_resistance`,
`energy_throughput`, `device_info`, `connection_diagnostics`,
`status_helpers`, `flags_and_masks`, `raw_values`, `countdowns`,
`protection_controls`, `switching_controls`.

Jede Gruppe lebt in einer Sektion: `Leistungssensoren`, `Statussensoren`,
`Statistik/Diagnose`, `Konfiguration` (nur Experte).

## 5. Mechanismen

- **`apply_entity_visibility(hass, entry)`** nach dem Forward der Plattformen
  (nur `setup`/`reload`): pro Registry-Eintrag der Integration
  - `disabled_by == USER` → unangetastet
  - Ziel sichtbar → `disabled_by=None`
  - Ziel aus → `disabled_by=INTEGRATION`
- **Beschreibungen:** gleiche Funktion schreibt `description=` aus
  `strings.json` (DE) ins Register, damit „Einstellungen → Entitäten“ und der
  Zahnrad-Dialog einen Text zeigen (`EN` analog auf Englisch).
- **Grenze der Sichtbarkeit:** `disabled_by` aus dem Register verhindert die
  Anzeige und den Zustand beim Setup/Reload – nicht, wenn eine Entität erst
  später dynamisch entsteht (Zeit synchronisieren, sobald die Geräteinfo
  eintrifft). Solche Entitäten
  sind die Ausnahme (bisher nur der Uhr-Button).
- **Migration 6:** Bestandsschutz. `entity_mode=expert`, `entity_groups` = alle
  Gruppen → nichts verschwindet beim Update. Danach One-Shot per REST auf
  `default` für `Diy360L`/`Diy360R`.
- **Alte Registry-IDs:** `cell_type` (Zahl) wird durch den ENUM-Text ersetzt
  (gleicher `unique_id`, alte Entität entfällt).

## 6. Flows

- **Config-Flow:** Feld `entity_mode` (Default/Experte) in `user` und
  `bluetooth_confirm`; im Default-Modus zusätzlich Mehrfachauswahl der
  Gruppen (Default-Satz). Dialog bleibt kurz.
- **Options-Flow:** Schritt `init` unverändert + neuer Schritt `entities`:
  `entity_mode` (Radio) und vier `MultiSelectSelector`-Felder (je Sektion).
  Wird nach dem heute schon nötigen Absenden ausgewertet und löst einen Reload
  aus.

## 7. Doku

- `strings.json`, `translations/de.json`, `translations/en.json`: Gruppen,
  Sektions-Überschriften, Beschreibungstexte pro Entität.
- `CHANGELOG.md`, `README.md`: Modus/Gruppen, Bedienung, One-Shot-Hinweis.

## 8. Tests

- Tier-Tabelle vollständig: jede Entität hat genau eine Klasse (kein Duplikat,
  kein Fehlen).
- Sichtbarkeitslogik: Default/Expert × Gruppen, `USER`-Deaktivierung bleibt.
- Options-Flow speichert Modus + Gruppen und lädt neu.
- Migration 6 setzt `expert` + alle Gruppen (Bestandsschutz).
- `cell_type` liefert ENUM-Text.
- Keine fehlenden Beschreibungen für alle Entitäten in DE/EN.
- Regression: volle Suite + Ruff.

## 9. Auslieferung

Version 0.8.0, Rollback-Kopie `versions/0.7.2`, Commit/Tag/Release, HACS-Update
+ Neustart, Live-Check auf 192.168.178.141, danach One-Shot Default für beide
BMS.
