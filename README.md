# Amber Control ⚡🔋

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/default)
[![Home Assistant](https://img.shields.io/badge/Home_Assistant-2024.1+-blue.svg)](https://www.home-assistant.io/)
[![Maintainer](https://img.shields.io/badge/Maintained%20by-timberdanlabs-05DF72.svg)](https://github.com/timberdanlabs)
[![Version](https://img.shields.io/badge/Version-v1.0.0-00FF9D.svg)](https://github.com/timberdanlabs/amber_control)

**Amber Control** is the all-in-one, ultra-fast Home Assistant custom integration for **Amber Electric** customers. It merges real-time wholesale price forecasting with complete **SmartShift** home battery automation into a single, cohesive integration.

<p align="center">
  <img src="custom_components/amber_control/logo.svg" width="160" alt="Amber Control Logo" />
</p>

---

## 🌟 Key Capabilities

### ⚡ 1. Real-Time Wholesale Pricing & Lookahead Forecasting
- **Live WebSocket Stream (`wss://api-ws.amber.com.au`)**: Instant price pushes as soon as 5-minute and 30-minute intervals begin.
- **Smart CDF Statistical Polling**: Reduces confirmation lag from minutes to seconds using Cumulative Distribution Function polling algorithms.
- **Dual Pricing Modes**:
  - **App Predicted (`advanced_price_predicted`)**: Matches the weighted price curve in the official Amber mobile app.
  - **AEMO Wholesale (`per_kwh`)**: Direct wholesale spot price mapping.
- **Rich Forecast Arrays (`forecasts`)**: Seamless compatibility with Lovelace **ApexCharts**, **FluxEM**, and Energy dashboards.
- **Renewable Energy & Spike Alerts**: 24h–48h green energy percentage forecasts and instant price spike detection.

### 🔋 2. SmartShift Battery Automation & Power Telemetry
- **AWS Cognito Authentication**: Connects directly to Amber's SmartShift backend (`backend.amber.com.au/graphql`).
- **Live 30s Telemetry**:
  - Battery State of Charge (`%`)
  - Battery Power Flow (`W`) *(Negative = Charging, Positive = Discharging)*
  - Solar Generation (`W`)
  - Household Load (`W`)
  - Grid Power Flow (`W`) *(Negative = Exporting, Positive = Importing)*
  - Battery Stored Energy (`Wh`)
  - Active Override Status & SmartShift Operating Mode
- **Interactive Dashboard Controls**:
  - **Battery Minimum Reserve Slider**: Dynamically adjust reserve % (5% to 100%).
  - **Strategy Profile Selector**: Switch between `aggressive`, `moderate`, and `conservative`.
  - **Battery Override Selector**: One-click manual triggers (`Force Charge`, `Force Discharge / Export`, `Preserve (100% Reserve)`, `Self-Consume (20% Reserve)`).
  - **Solar Curtailment Switch**: Toggle inverter solar curtailment during negative feed-in periods.

---

## 🛠️ Installation

### Method 1: Manual Copy
1. Copy the `custom_components/amber_control/` folder into your Home Assistant config directory:
   ```text
   /config/custom_components/amber_control/
   ```
2. Restart Home Assistant.
3. In Home Assistant, navigate to **Settings** $\rightarrow$ **Devices & Services** $\rightarrow$ **Add Integration**.
4. Search for **Amber Control**.
5. Enter your **Amber API Token** (from [app.amber.com.au/developers](https://app.amber.com.au/developers/)) and optional **Amber Account Login** (for SmartShift battery control).

---

## 📊 Example ApexCharts Card (24h Price Forecast)

```yaml
type: custom:apexcharts-card
header:
  show: true
  title: Amber Electricity Price Forecast
  show_states: true
  colorize_states: true
graph_span: 24h
span:
  start: minute
series:
  - entity: sensor.amber_control_general_usage_price
    name: General Buy Price
    type: line
    color: '#05DF72'
    data_generator: |
      return entity.attributes.forecasts.map((entry) => {
        return [new Date(entry.time).getTime(), entry.value];
      });
  - entity: sensor.amber_control_feed_in_sell_tariff
    name: Feed-in Tariff
    type: line
    color: '#38BDF8'
    data_generator: |
      return entity.attributes.forecasts.map((entry) => {
        return [new Date(entry.time).getTime(), entry.value];
      });
```

---

## 🤖 Example Automations

### 1. Charge Battery on Cheap / Negative Grid Power
```yaml
alias: "Amber Control: Smart Charge on Cheap Grid"
trigger:
  - platform: numeric_state
    entity_id: sensor.amber_control_general_usage_price
    below: 0.05 # Below 5c/kWh ($0.05)
condition:
  - platform: numeric_state
    entity_id: sensor.amber_control_battery_state_of_charge
    below: 85
action:
  - service: amber_control.set_override
    data:
      action: "CHARGE"
      duration_minutes: 60
```

### 2. Export / Discharge during Wholesale Spike
```yaml
alias: "Amber Control: Export during Feed-in Spike"
trigger:
  - platform: numeric_state
    entity_id: sensor.amber_control_feed_in_sell_tariff
    above: 0.50 # Above 50c/kWh ($0.50)
condition:
  - platform: numeric_state
    entity_id: sensor.amber_control_battery_state_of_charge
    above: 25
action:
  - service: amber_control.set_override
    data:
      action: "DISCHARGE"
      duration_minutes: 30
```

---

## 📄 License & Credits
- Maintained by [timberdanlabs](https://github.com/timberdanlabs).
- Inspired by the open-source community and the Amber Electric API.
- Licensed under the [MIT License](LICENSE).
