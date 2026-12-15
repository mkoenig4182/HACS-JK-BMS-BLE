"""Entity view (default/expert) shared by the config and the options flow."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .const import CONF_ENTITY_GROUPS, CONF_ENTITY_MODE
from .tiers import (
    ALL_GROUPS,
    MODE_DEFAULT,
    MODE_EXPERT,
    SECTION_ANALYSIS,
    SECTION_CONFIG,
    SECTION_POWER,
    SECTION_STATUS,
    groups_for_section,
)

ALL_SECTIONS: tuple[str, ...] = (
    SECTION_POWER,
    SECTION_STATUS,
    SECTION_ANALYSIS,
    SECTION_CONFIG,
)


def view_selector(key: str = CONF_ENTITY_MODE) -> SelectSelector:
    """Return the selector of the view mode (default or expert)."""
    return SelectSelector(
        SelectSelectorConfig(
            options=[MODE_DEFAULT, MODE_EXPERT],
            mode=SelectSelectorMode.LIST,
            translation_key=key,
        )
    )


def group_selector(section: str) -> SelectSelector:
    """Return the multi select of the groups of one section."""
    return SelectSelector(
        SelectSelectorConfig(
            options=[
                SelectOptionDict(value=group, label=group)
                for group in groups_for_section(section)
            ],
            multiple=True,
            mode=SelectSelectorMode.LIST,
            translation_key=CONF_ENTITY_GROUPS,
        )
    )


def submitted_mode(user_input: dict[str, Any]) -> str | None:
    """Return the submitted view mode, or None when the form has none."""
    mode = user_input.get(CONF_ENTITY_MODE)
    if mode in (MODE_DEFAULT, MODE_EXPERT):
        return str(mode)
    return None


def selected_groups(
    user_input: dict[str, Any],
    sections: tuple[str, ...] = ALL_SECTIONS,
    *,
    current: list[str] | None = None,
) -> list[str]:
    """Return the groups of the submitted form.

    A section the form does not show keeps the groups it already had.
    """
    wanted: list[str] = []
    for section in sections:
        values = user_input.get(f"groups_{section}")
        if values is None:
            allowed = set(groups_for_section(section))
            wanted.extend(group for group in (current or []) if group in allowed)
            continue
        known = set(groups_for_section(section))
        wanted.extend(str(value) for value in values if str(value) in known)
    return [group for group in ALL_GROUPS if group in wanted]
