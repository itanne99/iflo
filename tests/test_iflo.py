"""Unit tests for the iFLO custom integration."""

from __future__ import annotations

from datetime import UTC, datetime
import importlib.util
import json
from pathlib import Path
import struct
import sys
import types
import unittest
from unittest.mock import patch

import aiohttp

ROOT = Path(__file__).resolve().parents[1]
PKG_DIR = ROOT / "custom_components" / "iflo"


def _load_submodule(name: str):
    """Load const/api submodules without requiring full Home Assistant installed."""
    if "custom_components" not in sys.modules:
        cc = types.ModuleType("custom_components")
        cc.__path__ = [str(ROOT / "custom_components")]
        sys.modules["custom_components"] = cc
    if "custom_components.iflo" not in sys.modules:
        pkg = types.ModuleType("custom_components.iflo")
        pkg.__path__ = [str(PKG_DIR)]
        sys.modules["custom_components.iflo"] = pkg
    full_name = f"custom_components.iflo.{name}"
    if full_name in sys.modules:
        return sys.modules[full_name]
    spec = importlib.util.spec_from_file_location(full_name, PKG_DIR / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[full_name] = mod
    spec.loader.exec_module(mod)
    return mod


const = _load_submodule("const")
api = _load_submodule("api")


SAMPLE_LOCATIONS = [
    {
        "id": "loc-1",
        "name": "Main Home",
        "devicesCount": 2,
        "devices": [
            {
                "id": "dev-1",
                "locationId": "loc-1",
                "name": "Upstairs AC",
                "batteryLevel": 69,
                "firmwareVersion": "3.1.12",
                "connectionLevel": 60,
                "lastConnectionDate": "2026-12-03T01:55:40.000Z",
                "scheduledConnectionDate": "2026-12-17T01:55:40.000Z",
                "lastDispenseDate": "2026-08-13T16:17:10.000Z",
                "scheduledDispenseDate": None,
                "localIpAddress": "192.168.1.50",
                "bottleSensorStatus": "notInserted",
                "bottleStatus": "activated",
                "protectedUntil": "2026-11-05T15:16:49.000Z",
                "hasConnectionIssue": False,
                "issues": ["BOTTLE_WAS_REMOVED"],
                "issuesCount": 1,
                "isScheduleSynced": True,
                "networkName": "HomeWiFi",
                "isBoostMode": False,
                "extPowerState": False,
                "bottle": {
                    "id": "bottle-1",
                    "dispenseLeft": 5,
                    "projectedDispenseLeft": 5,
                    "size": 6,
                    "dispenseNumber": 6,
                    "dispenseTime": 7,
                    "frequency": 14,
                    "fluidType": "bio-enzymatic",
                    "installedAt": "2026-08-09T15:16:49.000Z",
                },
            },
            {
                "id": "dev-2",
                "locationId": "loc-1",
                "name": "Downstairs AC",
                "batteryLevel": 65,
                "firmwareVersion": "3.1.12",
                "connectionLevel": 12,
                "lastConnectionDate": "2026-12-02T08:02:54.000Z",
                "scheduledConnectionDate": "2026-12-16T08:02:54.000Z",
                "lastDispenseDate": None,
                "scheduledDispenseDate": None,
                "bottleSensorStatus": "insertedNotSynced",
                "bottleStatus": "activated",
                "hasConnectionIssue": False,
                "issues": None,
                "issuesCount": 0,
                "isScheduleSynced": False,
                "isBoostMode": True,
                "extPowerState": True,
                "bottle": None,
            },
        ],
    }
]


class _FakeResponse:
    def __init__(self, status: int, body: object) -> None:
        self.status = status
        self._text = body if isinstance(body, str) else json.dumps(body)

    async def text(self) -> str:
        return self._text

    async def __aenter__(self) -> _FakeResponse:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None


class _FakeSession:
    def __init__(self, routes: dict[tuple[str, str], object]) -> None:
        self.routes = routes
        self.calls: list[tuple[str, str, dict | None, dict | None, dict | None]] = []

    def request(
        self,
        method: str,
        url: str,
        *,
        json: dict | None = None,
        params: dict | None = None,
        headers: dict | None = None,
    ) -> _FakeResponse:
        self.calls.append((method, url, json, params, headers))
        path = url.replace(const.API_BASE_URL, "")
        handler = self.routes.get((method, path))
        if isinstance(handler, Exception):
            raise handler
        if callable(handler):
            status, body = handler(json, params, headers)
            return _FakeResponse(status, body)
        if isinstance(handler, tuple):
            return _FakeResponse(handler[0], handler[1])
        raise AssertionError(f"Unexpected request: {method} {path}")


class TestHelpers(unittest.TestCase):
    """Tests for normalization, datetime parsing, and state parsing."""

    def test_normalize_phone_number(self) -> None:
        self.assertEqual(api.normalize_phone_number("5551234567"), "15551234567")
        self.assertEqual(api.normalize_phone_number("+1 (555) 123-4567"), "15551234567")
        self.assertEqual(api.normalize_phone_number("447911123456"), "447911123456")
        with self.assertRaises(ValueError):
            api.normalize_phone_number("12345")

    def test_parse_iso_datetime(self) -> None:
        dt = api.parse_iso_datetime("2026-12-03T01:55:40.000Z")
        self.assertEqual(dt, datetime(2026, 12, 3, 1, 55, 40, tzinfo=UTC))
        self.assertIsNone(api.parse_iso_datetime(None))
        self.assertIsNone(api.parse_iso_datetime(""))
        self.assertIsNone(api.parse_iso_datetime("not-a-date"))

    def test_parse_locations_state_and_deduplication(self) -> None:
        extra = {
            "loc-1": [
                {
                    "id": "dev-2",
                    "name": "Downstairs AC",
                    "bottle": {"dispenseLeft": 6, "size": 6, "frequency": 28},
                }
            ]
        }
        state = api.parse_locations_state(SAMPLE_LOCATIONS, extra)
        self.assertEqual(set(state.locations.keys()), {"loc-1"})
        self.assertEqual(set(state.devices.keys()), {"dev-1", "dev-2"})
        self.assertEqual(state.device_location_names["dev-1"], "Main Home")
        self.assertEqual(state.devices["dev-2"]["bottle"]["dispenseLeft"], 6)

    def test_camel_to_snake(self) -> None:
        self.assertEqual(api.camel_to_snake("insertedNotSynced"), "inserted_not_synced")
        self.assertEqual(api.camel_to_snake("notInserted"), "not_inserted")
        self.assertEqual(api.camel_to_snake("activated"), "activated")
        self.assertIsNone(api.camel_to_snake(None))
        self.assertIsNone(api.camel_to_snake("  "))

    def test_get_device_issues_ignores_stale_count(self) -> None:
        self.assertEqual(api.get_device_issues({"issues": [], "issuesCount": 1}), [])
        self.assertEqual(api.get_device_issues({"issues": None, "issuesCount": 1}), [])
        self.assertEqual(
            api.get_device_issues({"issues": ["BOTTLE_LAST_DISPENSE"]}),
            ["BOTTLE_LAST_DISPENSE"],
        )

    def test_get_effective_dispenses_left(self) -> None:
        normal = {
            "issues": [],
            "bottle": {"dispenseLeft": 5, "projectedDispenseLeft": 4},
        }
        self.assertEqual(api.get_effective_dispenses_left(normal), 5)

        offline = {
            "issues": ["CHECK_DEVICE_CONNECTION"],
            "bottle": {"dispenseLeft": 5, "projectedDispenseLeft": 0},
        }
        self.assertEqual(api.get_effective_dispenses_left(offline), 0)
        self.assertIsNone(api.get_effective_dispenses_left({"bottle": None}))


class TestApiClient(unittest.IsolatedAsyncioTestCase):
    """Tests for IfloApiClient auth, polling, and error handling."""

    async def test_otp_flow_and_profile(self) -> None:
        session = _FakeSession(
            {
                ("POST", "/send-otp"): (200, {"data": {"id": 100, "phoneNumber": "15551234567"}}),
                ("POST", "/check-otp"): (200, {"data": {"accessToken": "jwt-token-abc"}}),
                ("GET", "/profile"): (200, {"data": {"id": "user-1", "email": "user@example.com"}}),
            }
        )
        client = api.IfloApiClient(session)  # type: ignore[arg-type]
        resp = await client.async_send_otp("(555) 123-4567")
        self.assertEqual(resp["id"], 100)

        token = await client.async_check_otp("555-123-4567", " 7621 ")
        self.assertEqual(token, "jwt-token-abc")
        self.assertEqual(client.access_token, "jwt-token-abc")

        profile = await client.async_get_profile()
        self.assertEqual(profile["id"], "user-1")
        self.assertEqual(session.calls[2][4]["x-access-token"], "jwt-token-abc")

    async def test_fetch_state_with_truncated_devices_fallback(self) -> None:
        truncated_loc = [
            {
                "id": "loc-1",
                "name": "Main Home",
                "devicesCount": 2,
                "devices": [SAMPLE_LOCATIONS[0]["devices"][0]],
            }
        ]
        session = _FakeSession(
            {
                ("GET", "/locations"): (200, {"data": truncated_loc}),
                ("GET", "/shared-locations"): (500, "temporary error"),
                ("GET", "/devices"): (200, {"data": SAMPLE_LOCATIONS[0]["devices"]}),
            }
        )
        client = api.IfloApiClient(session, access_token="valid-jwt")  # type: ignore[arg-type]
        with patch.object(api, "RETRY_DELAY", 0):
            state = await client.async_fetch_state()
        self.assertEqual(len(state.devices), 2)
        self.assertIn("dev-1", state.devices)
        self.assertIn("dev-2", state.devices)

    async def test_auth_and_connection_errors(self) -> None:
        session_401 = _FakeSession({("GET", "/profile"): (401, {"message": "Unauthorized"})})
        client_401 = api.IfloApiClient(session_401, access_token="expired")  # type: ignore[arg-type]
        with self.assertRaises(api.IfloAuthError):
            await client_401.async_get_profile()

        session_err = _FakeSession(
            {("POST", "/send-otp"): aiohttp.ClientConnectionError("dns failed")}
        )
        client_err = api.IfloApiClient(session_err)  # type: ignore[arg-type]
        with self.assertRaises(api.IfloConnectionError):
            await client_err.async_send_otp("5551234567")
        self.assertEqual(len(session_err.calls), 1)

        session_timeout = _FakeSession({("GET", "/profile"): TimeoutError()})
        client_timeout = api.IfloApiClient(session_timeout, access_token="valid-jwt")  # type: ignore[arg-type]
        with patch.object(api, "RETRY_DELAY", 0):
            with self.assertRaises(api.IfloConnectionError) as ctx:
                await client_timeout.async_get_profile()
        self.assertIn("TimeoutError", str(ctx.exception))

    async def test_retry_transient_get_errors(self) -> None:
        net_attempts = 0

        def flaky_dns(*_args: object) -> tuple[int, object]:
            nonlocal net_attempts
            net_attempts += 1
            if net_attempts == 1:
                raise aiohttp.ClientConnectionError("dns timeout")
            return (200, {"data": {"id": "user-1"}})

        http_attempts = 0

        def flaky_5xx(*_args: object) -> tuple[int, object]:
            nonlocal http_attempts
            http_attempts += 1
            if http_attempts == 1:
                return (502, "bad gateway")
            return (200, {"data": SAMPLE_LOCATIONS})

        session = _FakeSession(
            {
                ("GET", "/profile"): flaky_dns,
                ("GET", "/locations"): flaky_5xx,
                ("GET", "/shared-locations"): (200, {"data": []}),
            }
        )
        client = api.IfloApiClient(session, access_token="valid-jwt")  # type: ignore[arg-type]
        with patch.object(api, "RETRY_DELAY", 0):
            profile = await client.async_get_profile()
            state = await client.async_fetch_state()

        self.assertEqual(profile["id"], "user-1")
        self.assertEqual(net_attempts, 2)
        self.assertEqual(len(state.devices), 2)
        self.assertEqual(http_attempts, 2)


class TestStaticAssets(unittest.TestCase):
    """Validate JSON files, translation parity, and brand PNG assets."""

    def test_json_files_and_translations(self) -> None:
        for rel in ("manifest.json", "icons.json", "strings.json", "translations/en.json"):
            data = json.loads((PKG_DIR / rel).read_text(encoding="utf-8"))
            self.assertIsInstance(data, dict)

        manifest = json.loads((PKG_DIR / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["domain"], "iflo")
        self.assertEqual(manifest["version"], "0.1.3")
        self.assertEqual(manifest["iot_class"], "cloud_polling")
        self.assertTrue(manifest["config_flow"])

        strings = json.loads((PKG_DIR / "strings.json").read_text(encoding="utf-8"))
        en = json.loads((PKG_DIR / "translations/en.json").read_text(encoding="utf-8"))
        self.assertEqual(strings, en)
        self.assertIn("unique_id_mismatch", strings["config"]["abort"])
        self.assertIn("state", strings["entity"]["sensor"]["bottle_status"])
        self.assertIn("state", strings["entity"]["sensor"]["bottle_sensor_status"])
        self.assertIn("running_low", strings["entity"]["binary_sensor"])

        icons = json.loads((PKG_DIR / "icons.json").read_text(encoding="utf-8"))
        self.assertEqual(set(icons["entity"]["sensor"]), set(strings["entity"]["sensor"]))
        self.assertEqual(
            set(icons["entity"]["binary_sensor"]), set(strings["entity"]["binary_sensor"])
        )

    def test_brand_images_present_and_valid(self) -> None:
        brand_dir = PKG_DIR / "brand"
        expected = {
            "icon.png": (256, 256),
            "dark_icon.png": (256, 256),
            "icon@2x.png": (512, 512),
            "dark_icon@2x.png": (512, 512),
            "logo.png": (None, 128),
            "dark_logo.png": (None, 128),
            "logo@2x.png": (None, 256),
            "dark_logo@2x.png": (None, 256),
        }
        for name, (exp_w, exp_h) in expected.items():
            path = brand_dir / name
            self.assertTrue(path.is_file(), f"Missing brand asset: {name}")
            data = path.read_bytes()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            w, h = struct.unpack(">II", data[16:24])
            if exp_w is not None:
                self.assertEqual((w, h), (exp_w, exp_h), name)
            else:
                self.assertGreater(w, h, name)
                self.assertEqual(h, exp_h, name)


if __name__ == "__main__":
    unittest.main()
