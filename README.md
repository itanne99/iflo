# iFLO for Home Assistant

Read-only cloud monitoring integration for **iFLO** Smart AC Drain Line Cleaner devices.

## Features

- UI configuration flow using SMS OTP verification (`send-otp` / `check-otp`), storing a long-lived session token with automatic re-authentication prompts if the token expires.
- Configurable polling interval (defaults to 30 minutes).
- Local brand assets (`brand/` directory) for Home Assistant 2026.3+ so icons and logos appear automatically.
- Per-device entities:
  - **Sensors:** Battery level, Wi-Fi signal level, dispenses remaining, bottle level %, dispense frequency, bottle status, bottle sensor status, issues count, last/next check-in timestamps, last/next dispense timestamps, protected-until timestamp, and optional diagnostic Wi-Fi SSID & local IP sensors.
  - **Binary Sensors:** Problem indicator, connection issue, bottle inserted, external power, boost mode, and optional schedule-synced indicator.

## Installation

Copy `custom_components/iflo` into your Home Assistant `config/custom_components/iflo` directory and restart Home Assistant, then add **iFLO** from **Settings → Devices & Services → Add Integration**.
