"""Show or hide the entities of a BMS according to the selected view.

The integration never removes an entity: it sets ``disabled_by`` in the entity
registry. A disabled entity keeps its unique id and its registry settings (name,
icon, statistics) and can be enabled again at any time - by the dialog or by
the user himself. An entity the user disabled stays disabled.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_registry import EVENT_ENTITY_REGISTRY_UPDATED
from homeassistant.helpers.translation import async_get_cached_translations

from .const import (
    CONF_ENTITY_ENABLED,
    CONF_ENTITY_GROUPS,
    CONF_ENTITY_HIDDEN,
    CONF_ENTITY_MODE,
    DEFAULT_ENTITY_MODE,
    DOMAIN,
)
from .tiers import ALL_GROUPS, MODE_EXPERT, entity_tier, is_visible

_LOGGER = logging.getLogger(__name__)

DISABLED_BY_INTEGRATION = er.RegistryEntryDisabler.INTEGRATION


def entry_mode(entry: ConfigEntry) -> str:
    """Return the entity view of an entry (default or expert)."""
    mode = entry.data.get(CONF_ENTITY_MODE)
    return mode if isinstance(mode, str) and mode else DEFAULT_ENTITY_MODE


def entry_enabled(entry: ConfigEntry) -> tuple[str, ...]:
    """Return the entity keys the user enabled by hand."""
    keys = entry.data.get(CONF_ENTITY_ENABLED)
    if not isinstance(keys, (list, tuple)):
        return ()
    return tuple(key for key in keys if isinstance(key, str))


def entry_hidden(entry: ConfigEntry) -> tuple[str, ...]:
    """Return the entity keys the user disabled by hand."""
    keys = entry.data.get(CONF_ENTITY_HIDDEN)
    if not isinstance(keys, (list, tuple)):
        return ()
    return tuple(key for key in keys if isinstance(key, str))


def entry_groups(entry: ConfigEntry) -> tuple[str, ...]:
    """Return the groups the user selected in the default mode."""
    groups = entry.data.get(CONF_ENTITY_GROUPS)
    if not isinstance(groups, (list, tuple)):
        return ()
    return tuple(group for group in groups if isinstance(group, str))


def wants_visibility(entry: ConfigEntry, platform: str, key: str) -> bool:
    """Return True when the entity belongs to the selected view.

    A decision of the user wins over the view: an entity enabled by hand stays
    enabled (for example the clock button in the default mode), an entity
    disabled by hand stays hidden.
    """
    if key in entry_hidden(entry):
        return False
    if key in entry_enabled(entry):
        return True
    return is_visible(
        entity_tier(platform, key), entry_mode(entry), entry_groups(entry)
    )


def _store_choice(
    hass: HomeAssistant,
    entry: ConfigEntry,
    *,
    enabled: Iterable[str] | None = None,
    hidden: Iterable[str] | None = None,
) -> None:
    """Store the manual choices of the user in the entry."""
    data = dict(entry.data)
    if enabled is not None:
        data[CONF_ENTITY_ENABLED] = sorted(set(enabled))
    if hidden is not None:
        data[CONF_ENTITY_HIDDEN] = sorted(set(hidden))
    if data != dict(entry.data):
        hass.config_entries.async_update_entry(entry, data=data)


@callback
def async_mark_user_choice(
    hass: HomeAssistant, entry: ConfigEntry, entity_id: str
) -> None:
    """Remember an entity the user just enabled or disabled.

    Used when the user edits the registry ("Einstellungen -> Entitäten"): his
    decision must survive the next setup and must not be undone by the view.
    """
    registry = er.async_get(hass)
    item = registry.async_get(entity_id)
    if item is None:
        return
    key = item.unique_id.split("-", 1)[-1]
    wanted = wants_visibility(entry, item.domain, key)
    enabled = [other for other in entry_enabled(entry) if other != key]
    hidden = [other for other in entry_hidden(entry) if other != key]
    if item.disabled_by is None:
        # The user switched it on: keep it on, even if the view hides it.
        if not is_visible(
            entity_tier(item.domain, key), entry_mode(entry), entry_groups(entry)
        ):
            enabled.append(key)
    elif not wanted:
        # Switched off while the view would show it: keep it off.
        hidden.append(key)
    _store_choice(hass, entry, enabled=enabled, hidden=hidden)


@callback
def async_forget_user_choice(
    hass: HomeAssistant, entry: ConfigEntry, entity_id: str
) -> None:
    """Drop a stored manual choice (the entity follows the view again)."""
    registry = er.async_get(hass)
    item = registry.async_get(entity_id)
    if item is None:
        return
    key = item.unique_id.split("-", 1)[-1]
    _store_choice(
        hass,
        entry,
        enabled=[other for other in entry_enabled(entry) if other != key],
        hidden=[other for other in entry_hidden(entry) if other != key],
    )


@callback
def async_watch_user_choices(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Listen for registry edits of this entry and remember them."""

    @callback
    def _async_on_change(event: Event[Any]) -> None:
        if event.data.get("action") != "update":
            return
        entity_id = event.data.get("entity_id")
        changes = event.data.get("changes") or {}
        if not entity_id or "disabled_by" not in changes:
            return
        item = er.async_get(hass).async_get(entity_id)
        if item is None or item.config_entry_id != entry.entry_id:
            return
        async_mark_user_choice(hass, entry, entity_id)

    entry.async_on_unload(
        hass.bus.async_listen(EVENT_ENTITY_REGISTRY_UPDATED, _async_on_change)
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
        visible = is_visible(entity_tier(platform, key), mode, groups)
        if key in entry_enabled(entry):
            visible = True
        if key in entry_hidden(entry):
            visible = False
        try:
            if visible and item.disabled_by is not None:
                registry.async_update_entity(item.entity_id, disabled_by=None)
            elif not visible and item.disabled_by is None:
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
    "async_forget_user_choice",
    "async_mark_user_choice",
    "async_watch_user_choices",
    "entry_groups",
    "entry_mode",
    "groups_in_use",
    "wants_visibility",
]
