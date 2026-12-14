"""Entity names derived from the name of a BMS.

The device of a BMS is named after its serial number unless the user gives it
a name. The entity ids follow the device name (``sensor.411122c1853_spannung``),
so a renamed BMS renames its entities in the same step.
"""

from __future__ import annotations

import logging

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

from .const import CONF_NAME, DOMAIN
from .entity import OBJECT_ID_BASES

_LOGGER = logging.getLogger(__name__)


def safe_name(name: str | None) -> str:
    """Return a name that can be used inside an entity id."""
    if not name:
        return ""
    return er.slugify(name.strip(), separator="_").strip("_")


def _entity_base(item: er.RegistryEntry, bases: dict[str, str]) -> str:
    """Return the language independent base name of an entity.

    The registry stores the original name in the language of the install
    ("Spannung") and keeps no base id that a reload could restore, so the
    stored English name of the entity is preferred (as everywhere else).
    """
    if item.translation_key and (base := bases.get(item.translation_key)):
        return safe_name(base)
    return safe_name(item.object_id_base or item.original_name)


@callback
def async_rename_entities(hass: HomeAssistant, entry_id: str, name: str) -> None:
    """Rename the entities of an entry to the new device name.

    An entity the user renamed keeps it: its registry name differs from the
    original name. A leftover of an older device name that sits on the target
    id is removed when it is a duplicate (it has no state), otherwise the
    entity keeps its id.
    """
    slug = safe_name(name)
    if not slug:
        return
    registry = er.async_get(hass)
    bases = OBJECT_ID_BASES
    for item in er.async_entries_for_config_entry(registry, entry_id):
        base = _entity_base(item, bases)
        if not base:
            continue
        target = f"{item.domain}.{slug}_{base}"
        if item.entity_id == target:
            continue
        if item.name is not None:
            # The user renamed this entity: their name stays.
            continue
        taken = registry.async_get(target)
        if taken is not None and taken.entity_id != item.entity_id:
            if hass.states.get(taken.entity_id) is not None:
                _LOGGER.debug("%s is in use, %s keeps it", target, item.entity_id)
                continue
            # A duplicate of an earlier device name: nothing is lost.
            registry.async_remove(taken.entity_id)
        registry.async_update_entity(item.entity_id, new_entity_id=target)


@callback
def async_store_name(hass: HomeAssistant, entry_id: str, name: str | None) -> str:
    """Store the name of a BMS in its config entry and rename its entities.

    Returns the stored name; an empty name means the serial number is kept.
    """
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != DOMAIN:
        return ""
    wanted = (name or "").strip()
    if not wanted:
        return entry.title
    data = dict(entry.data)
    if data.get(CONF_NAME) != wanted:
        data[CONF_NAME] = wanted
    if entry.title != wanted or data != dict(entry.data):
        hass.config_entries.async_update_entry(entry, title=wanted, data=data)
    async_rename_entities(hass, entry_id, wanted)
    return wanted
