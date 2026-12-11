"""Async HTTP client and state parsers for the iFLO cloud API."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime
import json
import logging
import re
from typing import Any

import aiohttp

from .const import API_BASE_URL

_LOGGER = logging.getLogger(__name__)

REQUEST_TIMEOUT = 15
RETRY_DELAY = 3
PAGE_LIMIT = 50


class IfloApiError(Exception):
    """Base error for iFLO API failures."""


class IfloAuthError(IfloApiError):
    """Authentication or OTP validation failure."""


class IfloConnectionError(IfloApiError):
    """Network or timeout error talking to iFLO."""


def normalize_phone_number(raw: str) -> str:
    """Normalize a phone number into iFLO's expected digit-only format."""
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) < 10:
        raise ValueError("Phone number must contain at least 10 digits")
    if len(digits) == 10:
        return f"1{digits}"
    return digits


def parse_iso_datetime(value: Any) -> datetime | None:
    """Parse an ISO-8601 timestamp string into a timezone-aware datetime."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None


def camel_to_snake(value: Any) -> str | None:
    """Convert a camelCase or PascalCase string to snake_case."""
    if not isinstance(value, str) or not value.strip():
        return None
    return re.sub(r"(?<!^)(?=[A-Z])", "_", value.strip()).lower()


def get_device_issues(dev: dict[str, Any]) -> list[str]:
    """Return active device issue codes, ignoring stale backend counts."""
    issues = dev.get("issues")
    if isinstance(issues, list):
        return [str(item) for item in issues]
    return []


def get_effective_dispenses_left(dev: dict[str, Any]) -> int | float | None:
    """Return remaining dispenses, falling back to projected when offline."""
    bottle = dev.get("bottle")
    if not isinstance(bottle, dict):
        return None
    if "CHECK_DEVICE_CONNECTION" in get_device_issues(dev):
        projected = bottle.get("projectedDispenseLeft")
        if isinstance(projected, (int, float)) and not isinstance(projected, bool):
            return projected
    return bottle.get("dispenseLeft")


@dataclass
class IfloState:
    """Normalized state snapshot returned by the coordinator."""

    locations: dict[str, dict[str, Any]] = field(default_factory=dict)
    devices: dict[str, dict[str, Any]] = field(default_factory=dict)
    device_location_names: dict[str, str] = field(default_factory=dict)


def parse_locations_state(
    locations: list[dict[str, Any]],
    extra_devices_by_location: dict[str, list[dict[str, Any]]] | None = None,
) -> IfloState:
    """Build an indexed IfloState from raw /locations and /devices payloads."""
    state = IfloState()
    extra_devices_by_location = extra_devices_by_location or {}

    for loc in locations:
        if not isinstance(loc, dict):
            continue
        loc_id = str(loc.get("id") or "")
        if not loc_id:
            continue
        state.locations[loc_id] = loc
        loc_name = str(loc.get("name") or "")

        embedded = loc.get("devices")
        raw_devices: list[dict[str, Any]] = (
            list(embedded) if isinstance(embedded, list) else []
        )
        if loc_id in extra_devices_by_location:
            raw_devices.extend(extra_devices_by_location[loc_id])

        for dev in raw_devices:
            if not isinstance(dev, dict):
                continue
            dev_id = str(dev.get("id") or "")
            if not dev_id:
                continue
            # Prefer richer device payloads if seen twice.
            if dev_id not in state.devices or (
                dev.get("bottle") is not None
                and state.devices[dev_id].get("bottle") is None
            ):
                state.devices[dev_id] = dev
            if loc_name and dev_id not in state.device_location_names:
                state.device_location_names[dev_id] = loc_name

    return state


class IfloApiClient:
    """Async client for the iFLO cloud REST API."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        access_token: str | None = None,
        base_url: str = API_BASE_URL,
    ) -> None:
        self._session = session
        self._access_token = access_token
        self._base_url = base_url.rstrip("/")

    @property
    def access_token(self) -> str | None:
        """Return the current JWT access token."""
        return self._access_token

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        auth: bool = True,
    ) -> Any:
        url = f"{self._base_url}/{path.lstrip('/')}"
        headers: dict[str, str] = {"Accept": "application/json"}
        if auth:
            if not self._access_token:
                raise IfloAuthError("Missing iFLO access token")
            headers["x-access-token"] = self._access_token

        # Retry idempotent GET requests once to absorb brief DNS/cloud blips.
        attempts = 2 if method.upper() == "GET" else 1
        for attempt in range(attempts):
            try:
                async with asyncio.timeout(REQUEST_TIMEOUT):
                    async with self._session.request(
                        method,
                        url,
                        json=json_body,
                        params=params,
                        headers=headers,
                    ) as resp:
                        text = await resp.text()
                        status = resp.status
            except (TimeoutError, aiohttp.ClientError) as err:
                detail = str(err) or type(err).__name__
                if attempt + 1 < attempts:
                    _LOGGER.debug(
                        "Transient error on %s %s (%s); retrying in %ss",
                        method,
                        path,
                        detail,
                        RETRY_DELAY,
                    )
                    await asyncio.sleep(RETRY_DELAY)
                    continue
                raise IfloConnectionError(
                    f"Error connecting to iFLO API: {detail}"
                ) from err

            if status >= 500 and attempt + 1 < attempts:
                _LOGGER.debug(
                    "Transient HTTP %s on %s %s; retrying in %ss",
                    status,
                    method,
                    path,
                    RETRY_DELAY,
                )
                await asyncio.sleep(RETRY_DELAY)
                continue
            break

        if status in (401, 403):
            raise IfloAuthError(f"iFLO authentication failed (HTTP {status})")
        if status >= 400:
            raise IfloApiError(f"iFLO API returned HTTP {status}: {text[:200]}")

        if not text:
            return {}
        try:
            return json.loads(text)
        except ValueError as err:
            raise IfloApiError(f"Invalid JSON from iFLO API: {err}") from err

    async def async_send_otp(self, phone_number: str) -> dict[str, Any]:
        """Request an SMS OTP code for the given phone number."""
        normalized = normalize_phone_number(phone_number)
        resp = await self._request(
            "POST",
            "/send-otp",
            json_body={"phoneNumber": normalized},
            auth=False,
        )
        if isinstance(resp, dict):
            data = resp.get("data")
            if isinstance(data, dict):
                return data
            return resp
        return {}

    async def async_check_otp(self, phone_number: str, otp: str) -> str:
        """Verify an SMS OTP code and store/return the resulting JWT."""
        normalized = normalize_phone_number(phone_number)
        try:
            resp = await self._request(
                "POST",
                "/check-otp",
                json_body={"phoneNumber": normalized, "otp": otp.strip()},
                auth=False,
            )
        except IfloApiError as err:
            # iFLO returns 400 for invalid/expired OTP codes as well as 401/403.
            if "HTTP 400" in str(err) and not isinstance(err, IfloAuthError):
                raise IfloAuthError("Invalid or expired OTP code") from err
            raise

        data = resp.get("data") if isinstance(resp, dict) else None
        token = data.get("accessToken") if isinstance(data, dict) else None
        if not isinstance(token, str) or not token:
            raise IfloAuthError("iFLO did not return an access token")
        self._access_token = token
        return token

    async def async_get_profile(self) -> dict[str, Any]:
        """Fetch the authenticated user's profile."""
        resp = await self._request("GET", "/profile")
        if isinstance(resp, dict) and isinstance(resp.get("data"), dict):
            return resp["data"]
        raise IfloApiError("Unexpected /profile response format")

    async def async_get_devices(self, location_id: str) -> list[dict[str, Any]]:
        """Fetch devices for a specific location ID."""
        resp = await self._request(
            "GET",
            "/devices",
            params={
                "locationId": location_id,
                "limit": PAGE_LIMIT,
                "offset": 0,
                "sort": "createdAt",
            },
        )
        data = resp.get("data") if isinstance(resp, dict) else None
        return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []

    async def _async_get_locations(self, path: str) -> list[dict[str, Any]]:
        resp = await self._request(
            "GET",
            path,
            params={
                "limit": PAGE_LIMIT,
                "offset": 0,
                "devicesLimit": PAGE_LIMIT,
                "sort": "createdAt",
            },
        )
        data = resp.get("data") if isinstance(resp, dict) else None
        return [loc for loc in data if isinstance(loc, dict)] if isinstance(data, list) else []

    async def async_fetch_state(self) -> IfloState:
        """Fetch all owned and shared locations along with their devices."""
        locations = await self._async_get_locations("/locations")

        try:
            shared = await self._async_get_locations("/shared-locations")
        except IfloAuthError:
            raise
        except IfloApiError as err:
            _LOGGER.debug("Ignoring /shared-locations error: %s", err)
            shared = []

        all_locations = locations + [
            loc for loc in shared if loc.get("id") not in {l.get("id") for l in locations}
        ]

        extra_devices: dict[str, list[dict[str, Any]]] = {}
        for loc in all_locations:
            loc_id = str(loc.get("id") or "")
            if not loc_id:
                continue
            embedded = loc.get("devices") if isinstance(loc.get("devices"), list) else []
            expected_count = loc.get("devicesCount")
            if (
                isinstance(expected_count, int)
                and expected_count > len(embedded)
            ):
                extra_devices[loc_id] = await self.async_get_devices(loc_id)

        return parse_locations_state(all_locations, extra_devices)
