"""Config flow for Amber Control integration."""

from __future__ import annotations

import logging
from typing import Any

from amberelectric.models import Site
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import config_validation as cv
import voluptuous as vol

from .api import AmberApiClient, AmberApiError, ExponentialBackoffRateLimiter
from .const import (
    CONF_API_TOKEN,
    CONF_CUSTOMER_NAME,
    CONF_DEMAND_WINDOW_PRICE,
    CONF_ENABLE_SMARTSHIFT,
    CONF_ENABLE_WEBSOCKET,
    CONF_FORECAST_INTERVALS,
    CONF_PASSWORD,
    CONF_PRICING_MODE,
    CONF_SITE_ID,
    CONF_SITE_NAME,
    CONF_USERNAME,
    CONF_WAIT_FOR_CONFIRMED,
    DEFAULT_CONFIRMATION_TIMEOUT,
    DEFAULT_DEMAND_WINDOW_PRICE,
    DEFAULT_ENABLE_SMARTSHIFT,
    DEFAULT_ENABLE_WEBSOCKET,
    DEFAULT_FORECAST_INTERVALS,
    DEFAULT_PRICING_MODE,
    DEFAULT_WAIT_FOR_CONFIRMED,
    DOMAIN,
    PRICING_MODE_AEMO,
    PRICING_MODE_APP,
)
from .smartshift import AmberAuthError, AmberSmartShiftClient

_LOGGER = logging.getLogger(__name__)


class AmberControlConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Amber Control."""

    VERSION = 1

    def __init__(self) -> None:
        self._api_token: str | None = None
        self._sites: list[Site] = []
        self._selected_site: Site | None = None
        self._pricing_mode: str = DEFAULT_PRICING_MODE
        self._enable_websocket: bool = DEFAULT_ENABLE_WEBSOCKET

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Step 1: Get Amber API Token."""
        errors: dict[str, str] = {}

        if user_input is not None:
            self._api_token = user_input[CONF_API_TOKEN].strip()
            self._pricing_mode = user_input.get(CONF_PRICING_MODE, DEFAULT_PRICING_MODE)
            self._enable_websocket = user_input.get(CONF_ENABLE_WEBSOCKET, DEFAULT_ENABLE_WEBSOCKET)

            rate_limiter = ExponentialBackoffRateLimiter()
            client = AmberApiClient(self.hass, self._api_token, rate_limiter)

            try:
                self._sites = await client.fetch_sites()
            except AmberApiError as err:
                _LOGGER.error("Failed to authenticate with Amber API token: %s", err)
                errors["base"] = "invalid_api_token"
            except Exception as err:
                _LOGGER.exception("Unexpected error validating Amber API token: %s", err)
                errors["base"] = "cannot_connect"

            if not errors:
                if not self._sites:
                    errors["base"] = "no_sites_found"
                elif len(self._sites) == 1:
                    self._selected_site = self._sites[0]
                    return await self.async_step_smartshift()
                else:
                    return await self.async_step_site()

        schema = vol.Schema(
            {
                vol.Required(CONF_API_TOKEN): str,
                vol.Optional(CONF_PRICING_MODE, default=DEFAULT_PRICING_MODE): vol.In(
                    {
                        PRICING_MODE_APP: "App Predicted (Matches Amber mobile app)",
                        PRICING_MODE_AEMO: "AEMO Wholesale (Raw wholesale per kWh)",
                    }
                ),
                vol.Optional(CONF_ENABLE_WEBSOCKET, default=DEFAULT_ENABLE_WEBSOCKET): bool,
            }
        )

        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_site(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Step 2 (if multiple sites): Select Site."""
        errors: dict[str, str] = {}

        if user_input is not None:
            site_id = user_input[CONF_SITE_ID]
            for s in self._sites:
                if s.id == site_id:
                    self._selected_site = s
                    break
            return await self.async_step_smartshift()

        site_options = {s.id: f"Site NMI {s.nmi} ({s.network})" for s in self._sites}
        schema = vol.Schema({vol.Required(CONF_SITE_ID): vol.In(site_options)})

        return self.async_show_form(step_id="site", data_schema=schema, errors=errors)

    async def async_step_smartshift(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Step 3: Optional SmartShift Battery Control credentials."""
        errors: dict[str, str] = {}

        if user_input is not None:
            enable_smartshift = user_input.get(CONF_ENABLE_SMARTSHIFT, True)
            username = user_input.get(CONF_USERNAME, "").strip()
            password = user_input.get(CONF_PASSWORD, "").strip()

            customer_name = "Amber Customer"
            if enable_smartshift and username and password:
                smartshift_client = AmberSmartShiftClient(username, password)
                try:
                    await self.hass.async_add_executor_job(smartshift_client.authenticate)
                    details = await self.hass.async_add_executor_job(smartshift_client.fetch_site_details)
                    customer_name = details.get("customerName", "Amber Customer")
                except AmberAuthError:
                    errors["base"] = "invalid_smartshift_auth"
                except Exception as err:
                    _LOGGER.warning("SmartShift validation failed: %s", err)
                    errors["base"] = "cannot_connect_smartshift"

            if not errors:
                site = self._selected_site
                assert site is not None

                await self.async_set_unique_id(f"amber_control_{site.id}")
                self._abort_if_unique_id_configured()

                title = f"Amber Control - NMI {site.nmi}"
                if customer_name and customer_name != "Amber Customer":
                    title = f"Amber Control ({customer_name})"

                entry_data = {
                    CONF_API_TOKEN: self._api_token,
                    CONF_SITE_ID: site.id,
                    CONF_SITE_NAME: title,
                    CONF_PRICING_MODE: self._pricing_mode,
                    CONF_ENABLE_WEBSOCKET: self._enable_websocket,
                    CONF_ENABLE_SMARTSHIFT: bool(enable_smartshift and username and password),
                    CONF_USERNAME: username if enable_smartshift else None,
                    CONF_PASSWORD: password if enable_smartshift else None,
                    CONF_CUSTOMER_NAME: customer_name,
                    CONF_FORECAST_INTERVALS: DEFAULT_FORECAST_INTERVALS,
                }

                return self.async_create_entry(title=title, data=entry_data)

        schema = vol.Schema(
            {
                vol.Optional(CONF_ENABLE_SMARTSHIFT, default=DEFAULT_ENABLE_SMARTSHIFT): bool,
                vol.Optional(CONF_USERNAME, default=""): str,
                vol.Optional(CONF_PASSWORD, default=""): str,
            }
        )

        return self.async_show_form(
            step_id="smartshift",
            data_schema=schema,
            errors=errors,
            description_placeholders={"site_id": self._selected_site.id if self._selected_site else ""},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: config_entries.ConfigEntry) -> config_entries.OptionsFlow:
        return AmberControlOptionsFlowHandler(config_entry)


class AmberControlOptionsFlowHandler(config_entries.OptionsFlow):
    """Handle options flow for Amber Control."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self.config_entry = config_entry

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        options = self.config_entry.options
        data = self.config_entry.data

        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_PRICING_MODE,
                    default=options.get(CONF_PRICING_MODE, data.get(CONF_PRICING_MODE, DEFAULT_PRICING_MODE)),
                ): vol.In(
                    {
                        PRICING_MODE_APP: "App Predicted (Matches Amber mobile app)",
                        PRICING_MODE_AEMO: "AEMO Wholesale (Raw wholesale per kWh)",
                    }
                ),
                vol.Optional(
                    CONF_FORECAST_INTERVALS,
                    default=options.get(
                        CONF_FORECAST_INTERVALS, data.get(CONF_FORECAST_INTERVALS, DEFAULT_FORECAST_INTERVALS)
                    ),
                ): vol.All(vol.Coerce(int), vol.Range(min=12, max=2048)),
                vol.Optional(
                    CONF_ENABLE_WEBSOCKET,
                    default=options.get(
                        CONF_ENABLE_WEBSOCKET, data.get(CONF_ENABLE_WEBSOCKET, DEFAULT_ENABLE_WEBSOCKET)
                    ),
                ): bool,
                vol.Optional(
                    CONF_DEMAND_WINDOW_PRICE,
                    default=options.get(
                        CONF_DEMAND_WINDOW_PRICE, data.get(CONF_DEMAND_WINDOW_PRICE, DEFAULT_DEMAND_WINDOW_PRICE)
                    ),
                ): vol.Coerce(float),
            }
        )

        return self.async_show_form(step_id="init", data_schema=schema)
