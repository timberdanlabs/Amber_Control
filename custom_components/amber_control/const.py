"""Constants for the Amber Control integration."""

from datetime import timedelta
import logging
from typing import Final

LOGGER = logging.getLogger(__package__)

DOMAIN: Final = "amber_control"
MANUFACTURER: Final = "Amber Electric"
MODEL_NAME: Final = "Amber Control Hub"

# API & WebSocket Endpoints
API_URL: Final = "https://api.amber.com.au/v1"
API_DEVELOPER_URL: Final = "https://app.amber.com.au/developers/"
WEBSOCKET_URL: Final = "wss://api-ws.amber.com.au"
GRAPHQL_ENDPOINT: Final = "https://backend.amber.com.au/graphql"

# AWS Cognito Production Constants for SmartShift (Amber Android App v6.27.0+)
COGNITO_REGION: Final = "ap-southeast-2"
COGNITO_USER_POOL_ID: Final = "ap-southeast-2_vPQVymJLn"
COGNITO_CLIENT_ID: Final = "11naqf0mbruts1osrjsnl2ee1"

# WebSocket Configuration
WS_MIN_RECONNECT_DELAY: Final = 5  # seconds
WS_MAX_RECONNECT_DELAY: Final = 60  # seconds
WS_HEARTBEAT_INTERVAL: Final = 30  # seconds
WS_STALE_TIMEOUT: Final = 360  # 6 minutes - reconnect if no price update received

# Polling & Intervals
DEFAULT_SCAN_INTERVAL: Final = timedelta(seconds=30)
MAX_FORECAST_INTERVALS: Final = 2048

# Channel Types
CHANNEL_GENERAL: Final = "general"
CHANNEL_FEED_IN: Final = "feed_in"
CHANNEL_CONTROLLED_LOAD: Final = "controlled_load"

# Pricing Modes
PRICING_MODE_AEMO: Final = "per_kwh"  # Raw AEMO wholesale ($/kWh)
PRICING_MODE_APP: Final = "advanced_price_predicted"  # Amber App Predicted ($/kWh)

# Config Keys
CONF_API_TOKEN: Final = "api_token"
CONF_SITE_ID: Final = "site_id"
CONF_SITE_NAME: Final = "site_name"
CONF_USERNAME: Final = "username"
CONF_PASSWORD: Final = "password"
CONF_PRICING_MODE: Final = "pricing_mode"
CONF_ENABLE_WEBSOCKET: Final = "enable_websocket"
CONF_ENABLE_SMARTSHIFT: Final = "enable_smartshift"
CONF_WAIT_FOR_CONFIRMED: Final = "wait_for_confirmed"
CONF_CONFIRMATION_TIMEOUT: Final = "confirmation_timeout"
CONF_DEMAND_WINDOW_PRICE: Final = "demand_window_price"
CONF_FORECAST_INTERVALS: Final = "forecast_intervals"
CONF_CONFIG_ID: Final = "config_id"
CONF_CUSTOMER_NAME: Final = "customer_name"
CONF_BATTERY_ENTITY_ID: Final = "battery_entity_id"

# Default Options
DEFAULT_PRICING_MODE: Final = PRICING_MODE_APP
DEFAULT_FORECAST_INTERVALS: Final = 48  # 24 hours of 30-min intervals default
DEFAULT_ENABLE_WEBSOCKET: Final = True
DEFAULT_ENABLE_SMARTSHIFT: Final = True
DEFAULT_WAIT_FOR_CONFIRMED: Final = True
DEFAULT_CONFIRMATION_TIMEOUT: Final = 45  # seconds
DEFAULT_DEMAND_WINDOW_PRICE: Final = 0.0  # $/kWh

# Sensor Attributes
ATTR_FORECAST: Final = "forecast"
ATTR_FORECASTS: Final = "forecasts"
ATTR_DETAILED_FORECAST: Final = "detailedForecast"
ATTR_START_TIME: Final = "start_time"
ATTR_END_TIME: Final = "end_time"
ATTR_PER_KWH: Final = "per_kwh"
ATTR_SPOT_PER_KWH: Final = "spot_per_kwh"
ATTR_ADVANCED_PRICE: Final = "advanced_price_predicted"
ATTR_RENEWABLES: Final = "renewables"
ATTR_SPIKE_STATUS: Final = "spike_status"
ATTR_DESCRIPTOR: Final = "descriptor"
ATTR_ESTIMATE: Final = "estimate"
ATTR_NEM_TIME: Final = "nem_time"
ATTR_DEMAND_WINDOW: Final = "demand_window"
ATTR_TARIFF_PERIOD: Final = "tariff_period"
ATTR_TARIFF_SEASON: Final = "tariff_season"
ATTR_TARIFF_BLOCK: Final = "tariff_block"
ATTR_DURATION: Final = "duration"

# Data Source Tracking
DATA_SOURCE_POLLING: Final = "polling"
DATA_SOURCE_WEBSOCKET: Final = "websocket"

# Supported Platforms
PLATFORMS: Final = ["sensor", "number", "select", "switch", "binary_sensor"]

# SmartShift Strategy Profiles
STRATEGY_PROFILES: Final = ["aggressive", "moderate", "conservative"]

# Override Select Options
OVERRIDE_AUTO: Final = "Auto (SmartShift Automation)"
OVERRIDE_CHARGE_30: Final = "Force Charge (30 min)"
OVERRIDE_CHARGE_60: Final = "Force Charge (60 min)"
OVERRIDE_CHARGE_120: Final = "Force Charge (120 min)"
OVERRIDE_DISCHARGE_30: Final = "Force Export / Discharge (30 min)"
OVERRIDE_DISCHARGE_60: Final = "Force Export / Discharge (60 min)"
OVERRIDE_DISCHARGE_120: Final = "Force Export / Discharge (120 min)"
OVERRIDE_PRESERVE: Final = "Preserve Battery (Reserve 100%)"
OVERRIDE_SELF_CONSUME: Final = "Self-Consume (Reserve 20%)"

OVERRIDE_OPTIONS: Final = [
    OVERRIDE_AUTO,
    OVERRIDE_CHARGE_30,
    OVERRIDE_CHARGE_60,
    OVERRIDE_CHARGE_120,
    OVERRIDE_DISCHARGE_30,
    OVERRIDE_DISCHARGE_60,
    OVERRIDE_DISCHARGE_120,
    OVERRIDE_PRESERVE,
    OVERRIDE_SELF_CONSUME,
]
