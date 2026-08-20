"""Amber Electric SmartShift API Client for Amber Control."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import logging
from typing import Any
from pycognito import Cognito
import requests

from ..const import (
    COGNITO_CLIENT_ID,
    COGNITO_REGION,
    COGNITO_USER_POOL_ID,
    GRAPHQL_ENDPOINT,
)

_LOGGER = logging.getLogger(__name__)


class AmberAuthError(Exception):
    """Exception raised for authentication errors."""


class AmberAPIError(Exception):
    """Exception raised for Amber GraphQL API errors."""


class AmberSmartShiftClient:
    """API Client for Amber Electric backend GraphQL and AWS Cognito."""

    def __init__(self, username: str, password: str) -> None:
        self.username = username.strip()
        self.password = password.strip()
        self.cognito: Cognito | None = None
        self.id_token: str | None = None
        self.site_id: str | None = None
        self.config_id: str | None = None
        self.customer_name: str | None = None
        self.battery_entity_id: str | None = None

    def authenticate(self) -> str:
        """Authenticate with AWS Cognito and obtain JWT ID Token."""
        try:
            self.cognito = Cognito(
                user_pool_id=COGNITO_USER_POOL_ID,
                client_id=COGNITO_CLIENT_ID,
                user_pool_region=COGNITO_REGION,
                username=self.username,
            )
            self.cognito.authenticate(password=self.password)
            self.id_token = self.cognito.id_token
            _LOGGER.debug("Successfully authenticated with Amber AWS Cognito")
            return self.id_token
        except Exception as err:
            _LOGGER.error("Failed to authenticate with Amber Cognito: %s", err)
            raise AmberAuthError(f"Authentication failed: {err}") from err

    def _ensure_authenticated(self) -> None:
        """Ensure client has a valid token, refreshing if necessary."""
        if not self.id_token:
            self.authenticate()
            return

        if self.cognito and hasattr(self.cognito, "check_token"):
            try:
                if self.cognito.check_token(renew=True):
                    self.id_token = self.cognito.id_token
            except Exception:
                _LOGGER.debug("Token renewal failed, re-authenticating")
                self.authenticate()

    def execute_graphql(self, operation_name: str, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
        """Execute a GraphQL query or mutation against Amber backend."""
        self._ensure_authenticated()

        headers = {
            "Authorization": self.id_token,
            "Content-Type": "application/json",
            "apollographql-client-name": "customer-portal",
            "apollographql-client-version": "6.27.0",
            "User-Agent": "Amber/6.27.0 (Android)",
        }
        payload = {
            "operationName": operation_name,
            "query": query,
            "variables": variables or {},
        }

        try:
            response = requests.post(GRAPHQL_ENDPOINT, headers=headers, json=payload, timeout=15)
            if response.status_code == 401:
                _LOGGER.debug("Received 401 Unauthorized, refreshing authentication...")
                self.authenticate()
                headers["Authorization"] = self.id_token
                response = requests.post(GRAPHQL_ENDPOINT, headers=headers, json=payload, timeout=15)

            response.raise_for_status()
            data = response.json()
            if "errors" in data and data["errors"]:
                raise AmberAPIError(f"GraphQL Error: {json.dumps(data['errors'])}")
            return data.get("data", {})
        except requests.RequestException as err:
            _LOGGER.error("HTTP error while calling Amber GraphQL: %s", err)
            raise AmberAPIError(f"GraphQL request failed: {err}") from err

    def fetch_site_details(self) -> dict[str, Any]:
        """Fetch account settings, active site ID, battery config ID and entity ID."""
        q_settings = """
        query GetSettings {
          settings {
            customerInfo {
              fullName
              siteId
            }
            selectedSiteId
            siteIds
            sites {
              siteId
              siteStatus
            }
          }
        }
        """
        data = self.execute_graphql("GetSettings", q_settings)
        settings = data.get("settings", {})
        self.site_id = settings.get("selectedSiteId") or (settings.get("siteIds") and settings.get("siteIds")[0])
        customer_info = settings.get("customerInfo", {})
        self.customer_name = customer_info.get("fullName", "Amber Customer")

        q_config = """
        query GetSmartShiftConfig($siteId: String) {
          smartshiftBatteryStrategyConfig(siteId: $siteId) {
            configId
            siteId
            status
            solverStrategyName
            profile
          }
          smartshiftUserSettings(siteId: $siteId) {
            solarCurtailment {
              enabled
              supported
            }
            battery {
              entityId
              minReserveLevel {
                value
                editable
              }
            }
          }
        }
        """
        config_data = self.execute_graphql("GetSmartShiftConfig", q_config, {"siteId": self.site_id})
        strat = config_data.get("smartshiftBatteryStrategyConfig", {})
        if strat:
            self.config_id = strat.get("configId")

        user_settings = config_data.get("smartshiftUserSettings", {})
        battery_list = user_settings.get("battery", [])
        if battery_list:
            self.battery_entity_id = battery_list[0].get("entityId")

        return {
            "customerName": self.customer_name,
            "siteId": self.site_id,
            "configId": self.config_id,
            "batteryEntityId": self.battery_entity_id,
            "strategy": strat,
            "userSettings": user_settings,
        }

    def get_live_telemetry(self) -> dict[str, Any]:
        """Fetch real-time battery plan telemetry and override status."""
        if not self.site_id:
            self.fetch_site_details()

        query = """
        query GetSmartShiftData($siteId: String, $env: String!) {
          smartshift {
            plan(siteId: $siteId, env: $env) {
              sitePowerW
              solarPowerW
              fixedLoadPowerW
              batteryPowerW
              batteryEnergyWh
              batteryMaxEnergyWh
              powerState
              powerStateDescription
              powerStateAction
              powerStateActionTitle
              powerStateActionDescription
              stateOfChargePercentage
              currentGeneralUsagePrice
              currentFeedInPrice
              currentRenewablePercentage
            }
            batteryOverridesInfo(siteId: $siteId) {
              effectiveOverride {
                overrideId
                value
                validFrom
                validTo
                state
                estimatedStartDate
                estimatedEndDate
                isEvOverride
              }
            }
          }
          smartshiftBatteryStrategyConfig(siteId: $siteId) {
            configId
            profile
            solverStrategyName
            status
          }
          smartshiftUserSettings(siteId: $siteId) {
            solarCurtailment {
              enabled
              supported
            }
            battery {
              entityId
              minReserveLevel {
                value
                editable
              }
            }
          }
        }
        """
        data = self.execute_graphql("GetSmartShiftData", query, {"siteId": self.site_id, "env": "prod"})
        smartshift = data.get("smartshift", {})
        plan = smartshift.get("plan", {})
        overrides = smartshift.get("batteryOverridesInfo", {})
        strategy = data.get("smartshiftBatteryStrategyConfig", {})
        user_settings = data.get("smartshiftUserSettings", {})

        return {
            "plan": plan,
            "effectiveOverride": overrides.get("effectiveOverride"),
            "strategy": strategy,
            "userSettings": user_settings,
        }

    def set_min_reserve_level(self, min_reserve_percent: int) -> bool:
        """Set battery minimum reserve SOC % (e.g. 20 for 20%)."""
        if not self.site_id or not self.config_id or not self.battery_entity_id:
            self.fetch_site_details()

        mutation = """
        mutation SmartShiftMinReserveLevelUpdate($input: SmartShiftBatteryMinReserveLevelInput!) {
          smartshiftBatteryMinReserveLevelUpdate(input: $input)
        }
        """
        variables = {
            "input": {
                "siteId": self.site_id,
                "configId": self.config_id,
                "entityId": self.battery_entity_id,
                "minReserveLevel": int(min_reserve_percent),
            }
        }
        data = self.execute_graphql("SmartShiftMinReserveLevelUpdate", mutation, variables)
        return bool(data.get("smartshiftBatteryMinReserveLevelUpdate"))

    def set_strategy_profile(self, profile: str) -> bool:
        """Set strategy profile: 'aggressive', 'moderate', or 'conservative'."""
        if not self.site_id or not self.config_id:
            self.fetch_site_details()

        mutation = """
        mutation SmartshiftBatteryStrategyProfileUpdate($input: SmartShiftBatteryStrategyProfileUpdateInput!) {
          smartshiftBatteryStrategyProfileUpdate(input: $input)
        }
        """
        variables = {
            "input": {
                "siteId": self.site_id,
                "configId": self.config_id,
                "profile": profile.lower(),
            }
        }
        data = self.execute_graphql("SmartshiftBatteryStrategyProfileUpdate", mutation, variables)
        return bool(data.get("smartshiftBatteryStrategyProfileUpdate"))

    def toggle_solar_curtailment(self, enabled: bool) -> bool:
        """Enable or disable solar curtailment."""
        if not self.site_id:
            self.fetch_site_details()

        mutation = """
        mutation ToggleSolarCurtailmentStatus($input: ToggleSolarCurtailmentStatusInput!) {
          toggleSolarCurtailmentStatus(input: $input) {
            siteId
            enabled
          }
        }
        """
        variables = {
            "input": {
                "siteId": self.site_id,
                "status": "enabled" if enabled else "disabled",
            }
        }
        data = self.execute_graphql("ToggleSolarCurtailmentStatus", mutation, variables)
        result = data.get("toggleSolarCurtailmentStatus", {})
        return bool(result.get("enabled"))

    def add_override(self, action: str, duration_minutes: int = 60) -> dict[str, Any] | None:
        """Add manual battery override: 'charge' or 'discharge' (or fallback for preserve/self_consume)."""
        if not self.site_id or not self.config_id:
            self.fetch_site_details()

        act = action.lower()
        if act == "preserve":
            self.set_min_reserve_level(100)
            return {"action": "preserve", "status": "reserve_set_100"}
        elif act == "self_consume":
            self.cancel_override()
            self.set_min_reserve_level(20)
            return {"action": "self_consume", "status": "reserve_set_20"}

        if act not in ("charge", "discharge"):
            raise ValueError(f"Unsupported override action '{action}'. Supported: 'charge', 'discharge', 'preserve', 'self_consume'")

        now = datetime.now(timezone.utc)
        valid_from = now.strftime("%Y-%m-%dT%H:%M:%S.000Z")
        valid_to = (now + timedelta(minutes=duration_minutes)).strftime("%Y-%m-%dT%H:%M:%S.000Z")

        mutation = """
        mutation SmartShiftAddBatteryOverride($input: AddBatteryOverrideInput!) {
          smartshift {
            addBatteryOverride(input: $input) {
              siteId
              configId
              overrideId
              value
              validFrom
              validTo
            }
          }
        }
        """
        variables = {
            "input": {
                "siteId": self.site_id,
                "configId": self.config_id,
                "overrideValue": act,
                "validFrom": valid_from,
                "validTo": valid_to,
            }
        }
        data = self.execute_graphql("SmartShiftAddBatteryOverride", mutation, variables)
        return data.get("smartshift", {}).get("addBatteryOverride")

    def cancel_override(self, override_id: str | None = None) -> dict[str, Any] | None:
        """Cancel active battery override."""
        if not self.site_id or not self.config_id:
            self.fetch_site_details()

        if not override_id:
            telemetry = self.get_live_telemetry()
            eff = telemetry.get("effectiveOverride")
            if not eff:
                _LOGGER.info("No active override found to cancel")
                return None
            override_id = eff.get("overrideId")

        mutation = """
        mutation SmartShiftCancelBatteryOverride($input: CancelBatteryOverrideInput!) {
          smartshift {
            cancelBatteryOverride(input: $input) {
              siteId
              configId
              overrideId
              value
              validFrom
              validTo
            }
          }
        }
        """
        variables = {
            "input": {
                "siteId": self.site_id,
                "configId": self.config_id,
                "overrideId": override_id,
            }
        }
        data = self.execute_graphql("SmartShiftCancelBatteryOverride", mutation, variables)
        return data.get("smartshift", {}).get("cancelBatteryOverride")
