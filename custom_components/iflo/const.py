"""Constants for the iFLO integration."""

from __future__ import annotations

DOMAIN = "iflo"
API_BASE_URL = "https://backend.iflo.com/api/v1"

CONF_PHONE_NUMBER = "phone_number"
CONF_ACCESS_TOKEN = "access_token"
CONF_SCAN_INTERVAL = "scan_interval"

DEFAULT_SCAN_INTERVAL = 1800  # 30 minutes
MIN_SCAN_INTERVAL = 300
MAX_SCAN_INTERVAL = 86400
