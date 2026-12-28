"""Shared HA recipe controls for Nivona buttons and catalog favorites."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from .const import DOMAIN

OVERRIDE_FIELDS = (
    "strength", "coffee_amount", "water_amount", "temperature", "milk_amount", "two_cups",
)


def collect_overrides(hass: HomeAssistant, client: Any, registry: Any, recipe_id: int | None) -> dict:
    """Collect local number and aroma profile overrides for the recipe.

    Temp-recipe writes are all-or-nothing: if ANY override slider has
    ``user_set=True`` we send the *complete* set of current slider values,
    not just the changed ones. The firmware fills any field omitted from a
    temp recipe with its hardware default rather than the saved-recipe
    value, so a partial write would silently brew wrong amounts for the
    untouched fields. If neither a slider nor a profile was set, return
    ``{}`` so the machine uses its saved recipe.
    """
    field_states: dict[str, int] = {}
    has_user_set = False
    for field in OVERRIDE_FIELDS:
        uid = f"{client.address}_brew_{field}"
        for eid, reg_entry in registry.entities.items():
            if reg_entry.unique_id != uid:
                continue
            st = hass.states.get(eid)
            if not st or st.state in (None, "unknown", "unavailable"):
                break
            if (
                recipe_id is not None
                and client.brand.temp_recipe_register(
                    client.capabilities.family_key, recipe_id, field,
                ) is None
            ):
                if st.attributes.get("user_set"):
                    raise ValueError(f"{field} is unsupported for recipe {recipe_id}")
                break
            try:
                numeric = float(st.state)
            except ValueError:
                if st.attributes.get("user_set"):
                    raise ValueError(f"{field} must be a finite integer") from None
                break
            if not numeric.is_integer():
                raise ValueError(f"{field} must be a finite integer")
            field_states[field] = int(numeric) - (1 if field == "strength" else 0)
            if st.attributes.get("user_set"):
                has_user_set = True
            break
    caps = client.capabilities
    if caps and caps.supports_brew_overrides and recipe_id in caps.brew_profile_recipe_ids:
        entity_id = registry.async_get_entity_id(
            "select", DOMAIN, f"{client.address}_brew_profile",
        )
        state = hass.states.get(entity_id) if entity_id is not None else None
        if state is not None:
            profile_value = {option: value for value, option in caps.brew_profile_options}.get(state.state)
            if profile_value is not None:
                field_states["profile"] = profile_value
                has_user_set = True
    return field_states if has_user_set else {}
