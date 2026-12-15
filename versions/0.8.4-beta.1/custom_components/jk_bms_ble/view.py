"""Show or hide the entities of a BMS according to the selected view.

The integration never removes an entity: it sets ``disabled_by`` in the entity
registry. A disabled entity keeps its unique id and its registry settings (name,
icon, statistics) and can be enabled again at any time - by the dialog or by
the user himself. An entity the user disabled stays disabled.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.translation import async_get_cached_translations

from .const import CONF_ENTITY_GROUPS, CONF_ENTITY_MODE, DEFAULT_ENTITY_MODE, DOMAIN
from .tiers import ALL_GROUPS, MODE_EXPERT, entity_tier, is_visible

_LOGGER = logging.getLogger(__name__)

DISABLED_BY_INTEGRATION = er.RegistryEntryDisabler.INTEGRATION


def entry_mode(entry: ConfigEntry) -> str:
    """Return the entity view of an entry (default or expert)."""
    mode = entry.data.get(CONF_ENTITY_MODE)
    return mode if isinstance(mode, str) and mode else DEFAULT_ENTITY_MODE


def entry_groups(entry: ConfigEntry) -> tuple[str, ...]:
    """Return the groups the user selected in the default mode."""
    groups = entry.data.get(CONF_ENTITY_GROUPS)
    if not isinstance(groups, (list, tuple)):
        return ()
    return tuple(group for group in groups if isinstance(group, str))


def wants_visibility(entry: ConfigEntry, platform: str, key: str) -> bool:
    """Return True when the entity belongs to the selected view."""
    return is_visible(
        entity_tier(platform, key), entry_mode(entry), entry_groups(entry)
    )


@callback
def async_apply_entity_view(
    hass: HomeAssistant,
    entry: ConfigEntry,
    *,
    only: Iterable[str] | None = None,
) -> None:
    """Enable or disable the registry entries of one BMS.

    ``only`` limits the work to these unique ids (used when the platforms are
    set up, the rest of the entries was handled before).
    """
    mode = entry_mode(entry)
    groups = entry_groups(entry)
    registry = er.async_get(hass)
    wanted = set(only) if only is not None else None
    for item in er.async_entries_for_config_entry(registry, entry.entry_id):
        if wanted is not None and item.unique_id not in wanted:
            continue
        if item.disabled_by is er.RegistryEntryDisabler.USER:
            # The user switched this one off: their decision stays.
            continue
        # A new entity has a state: its domain tells the real platform of a
        # dynamic key ("cell_voltage_12" has no registry translation key).
        state = hass.states.get(item.entity_id)
        platform = state.domain if state is not None else item.domain
        key = item.unique_id.split("-", 1)[-1]
        try:
            if is_visible(entity_tier(platform, key), mode, groups):
                if item.disabled_by is not None:
                    registry.async_update_entity(item.entity_id, disabled_by=None)
            elif item.disabled_by is None:
                registry.async_update_entity(
                    item.entity_id, disabled_by=DISABLED_BY_INTEGRATION
                )
        except Exception:  # pragma: no cover - defensive boundary
            _LOGGER.debug("Could not update the view of %s", item.entity_id)


@callback
def async_describe_entities(hass: HomeAssistant, entry_id: str) -> None:
    """Write the translated description into the registry entries.

    Home Assistant shows the description in the entity registry and in the
    entity settings ("Zahnrad") - the closest thing to a tooltip the names of
    the entities support.
    """
    descriptions = entity_descriptions(hass)
    if not descriptions:
        return
    registry = er.async_get(hass)
    for item in er.async_entries_for_config_entry(registry, entry_id):
        key = item.unique_id.split("-", 1)[-1]
        text = descriptions.get(item.domain, {}).get(key)
        if text and getattr(item, "description", None) != text:
            try:
                registry.async_update_entity(item.entity_id, description=text)
            except (TypeError, ValueError):  # pragma: no cover - old release
                # Home Assistant versions without a registry description keep
                # the text in strings.json only.
                _LOGGER.debug("Entity registry of this release has no description")


def entity_descriptions(hass: HomeAssistant) -> dict[str, dict[str, str]]:
    """Return the description texts of the active language."""
    translations = async_get_cached_translations(hass, hass.config.language, "entity")
    if not isinstance(translations, dict):
        return {}
    result: dict[str, dict[str, str]] = {}
    prefix = f"component.{DOMAIN}.entity."
    for key, value in translations.items():
        if not isinstance(key, str) or not isinstance(value, str):
            continue
        if not key.startswith(prefix) or key.endswith(".name"):
            continue
        parts = key[len(prefix) :].split(".", 2)
        if len(parts) != 3 or parts[2] != "description":
            continue
        result.setdefault(parts[0], {})[parts[1]] = value
    return result


def groups_in_use(entry: ConfigEntry) -> set[str]:
    """Return the groups that are currently shown (expert shows them all)."""
    if entry_mode(entry) == MODE_EXPERT:
        return set(ALL_GROUPS)
    return set(entry_groups(entry))


__all__ = [
    "async_apply_entity_view",
    "async_describe_entities",
    "entry_groups",
    "entry_mode",
    "groups_in_use",
    "wants_visibility",
]
