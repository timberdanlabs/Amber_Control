"""The Amber Control integration."""

from __future__ import annotations

import logging
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
import voluptuous as vol

from .api import AmberApiClient, AmberApiError, ExponentialBackoffRateLimiter
from .const import (
    CONF_API_TOKEN,
    CONF_SITE_ID,
    DOMAIN,
    LOGGER,
    PLATFORMS,
)
from .coordinator import AmberControlDataCoordinator
from .polling import CDFObservationStore

_LOGGER = logging.getLogger(__name__)

SERVICE_SET_OVERRIDE = "set_override"
SERVICE_CANCEL_OVERRIDE = "cancel_override"
SERVICE_SET_MIN_RESERVE = "set_min_reserve"
SERVICE_SET_STRATEGY_PROFILE = "set_strategy_profile"
SERVICE_TOGGLE_SOLAR_CURTAILMENT = "toggle_solar_curtailment"

SERVICE_SET_OVERRIDE_SCHEMA = vol.Schema(
    {
        vol.Required("action"): vol.In(["CHARGE", "DISCHARGE", "PRESERVE", "SELF_CONSUME"]),
        vol.Optional("duration_minutes", default=60): cv.positive_int,
    }
)

SERVICE_CANCEL_OVERRIDE_SCHEMA = vol.Schema(
    {
        vol.Optional("override_id"): cv.string,
    }
)

SERVICE_SET_MIN_RESERVE_SCHEMA = vol.Schema(
    {
        vol.Required("min_reserve_percent"): vol.All(vol.Coerce(int), vol.Range(min=5, max=100)),
    }
)

SERVICE_SET_STRATEGY_PROFILE_SCHEMA = vol.Schema(
    {
        vol.Required("profile"): vol.In(["aggressive", "moderate", "conservative"]),
    }
)

SERVICE_TOGGLE_SOLAR_CURTAILMENT_SCHEMA = vol.Schema(
    {
        vol.Required("enabled"): cv.boolean,
    }
)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Amber Control from a config entry."""
    hass.data.setdefault(DOMAIN, {})

    api_token = entry.data[CONF_API_TOKEN]
    site_id = entry.data[CONF_SITE_ID]

    # 1. Fetch Site Info
    rate_limiter = ExponentialBackoffRateLimiter()
    client = AmberApiClient(hass, api_token, rate_limiter)
    try:
        sites = await client.fetch_sites()
    except AmberApiError as err:
        raise ConfigEntryNotReady(f"Failed to authenticate with Amber API: {err}") from err

    site = next((s for s in sites if s.id == site_id), None)
    if site is None:
        raise ConfigEntryNotReady(f"Site {site_id} not found on this Amber account.")

    # 2. Load CDF observations for smart polling
    cdf_store = CDFObservationStore(hass, entry.entry_id)
    observations = await cdf_store.async_load()

    # 3. Create and start unified coordinator
    coordinator = AmberControlDataCoordinator(
        hass,
        entry,
        site,
        cdf_store=cdf_store,
        observations=observations,
    )
    await coordinator.async_setup()
    await coordinator.async_config_entry_first_refresh()

    hass.data[DOMAIN][entry.entry_id] = coordinator

    # 4. Forward setup to all platforms
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # 5. Register custom service actions
    async def async_handle_set_override(call: ServiceCall) -> None:
        action = call.data["action"]
        duration = call.data.get("duration_minutes", 60)
        _LOGGER.info("Service called: set_override action=%s duration=%s", action, duration)
        for coord in hass.data[DOMAIN].values():
            if coord.is_smartshift_enabled:
                await coord.async_set_override(action, duration)

    async def async_handle_cancel_override(call: ServiceCall) -> None:
        override_id = call.data.get("override_id")
        _LOGGER.info("Service called: cancel_override (id=%s)", override_id)
        for coord in hass.data[DOMAIN].values():
            if coord.is_smartshift_enabled:
                await coord.async_cancel_override(override_id)

    async def async_handle_set_min_reserve(call: ServiceCall) -> None:
        reserve = call.data["min_reserve_percent"]
        _LOGGER.info("Service called: set_min_reserve percent=%s", reserve)
        for coord in hass.data[DOMAIN].values():
            if coord.is_smartshift_enabled:
                await coord.async_set_min_reserve_level(reserve)

    async def async_handle_set_strategy_profile(call: ServiceCall) -> None:
        profile = call.data["profile"]
        _LOGGER.info("Service called: set_strategy_profile profile=%s", profile)
        for coord in hass.data[DOMAIN].values():
            if coord.is_smartshift_enabled:
                await coord.async_set_strategy_profile(profile)

    async def async_handle_toggle_solar_curtailment(call: ServiceCall) -> None:
        enabled = call.data["enabled"]
        _LOGGER.info("Service called: toggle_solar_curtailment enabled=%s", enabled)
        for coord in hass.data[DOMAIN].values():
            if coord.is_smartshift_enabled:
                await coord.async_toggle_solar_curtailment(enabled)

    hass.services.async_register(
        DOMAIN, SERVICE_SET_OVERRIDE, async_handle_set_override, schema=SERVICE_SET_OVERRIDE_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_CANCEL_OVERRIDE, async_handle_cancel_override, schema=SERVICE_CANCEL_OVERRIDE_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_SET_MIN_RESERVE, async_handle_set_min_reserve, schema=SERVICE_SET_MIN_RESERVE_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_SET_STRATEGY_PROFILE, async_handle_set_strategy_profile, schema=SERVICE_SET_STRATEGY_PROFILE_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_TOGGLE_SOLAR_CURTAILMENT, async_handle_toggle_solar_curtailment, schema=SERVICE_TOGGLE_SOLAR_CURTAILMENT_SCHEMA
    )

    entry.async_on_unload(entry.add_update_listener(async_reload_entry))

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    coordinator: AmberControlDataCoordinator = hass.data[DOMAIN][entry.entry_id]
    await coordinator.async_unload()

    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id)

    return unload_ok


async def async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload config entry on options change."""
    await hass.config_entries.async_reload(entry.entry_id)
