"""Contract tests for the alert-status HTTP endpoint (mobile alarm app).

Covers the GET /alert-status and POST /ack routes: auth (401 on missing/
wrong token), the active -> ack -> inactive state machine, and that an idle
endpoint reports active:false. Tests talk to the in-process asyncio server
over a raw socket (asyncio.open_connection) because the hand-rolled server
does not interoperate with urllib/http.client on all hosts.

Also covers GET /orders (command-builder UI): auth, 503 without a wired
provider, 200 with the provider's payload, 500 when the provider raises.
"""

import asyncio
import json
import unittest

from crackedalert.alert_status import ActiveAlert, AlertStatusServer


async def _raw(port: int, payload: bytes) -> bytes:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        writer.write(payload)
        await writer.drain()
        data = await asyncio.wait_for(reader.read(), timeout=5)
        return data
    finally:
        writer.close()
        await writer.wait_closed()


def _status(data: bytes) -> int:
    return int(data.split(b" ", 2)[1])


def _body(data: bytes) -> dict:
    return json.loads(data.split(b"\r\n\r\n", 1)[1].decode("utf-8"))


class AlertStatusEndpointTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls) -> None:
        cls.active = ActiveAlert()

    def setUp(self) -> None:
        self.active.clear()
        self.port = 18991 + (self._testMethodName.__len__() % 40)
        self.server = AlertStatusServer(token="sekrit", active=self.active,
                                        port=self.port)
        self.loop = asyncio.new_event_loop()
        self.loop.run_until_complete(self.server.start())
        self.addCleanup(self._close)

    def _close(self) -> None:
        self.loop.run_until_complete(self.server.stop())
        self.loop.close()

    def _get(self, token: str) -> tuple:
        payload = (f"GET /alert-status?token={token} HTTP/1.1\r\n"
                   "Host: h\r\nConnection: close\r\n\r\n").encode()
        data = self.loop.run_until_complete(_raw(self.port, payload))
        return _status(data), _body(data)

    def _get_h(self, token: str) -> tuple:
        payload = (f"GET /alert-status HTTP/1.1\r\n"
                   f"Host: h\r\nX-Alert-Token: {token}\r\n"
                   "Connection: close\r\n\r\n").encode()
        data = self.loop.run_until_complete(_raw(self.port, payload))
        return _status(data), _body(data)

    def _ack_h(self, token: str) -> tuple:
        payload = (f"POST /ack HTTP/1.1\r\n"
                   f"Host: h\r\nX-Alert-Token: {token}\r\n"
                   "Connection: close\r\n\r\n").encode()
        data = self.loop.run_until_complete(_raw(self.port, payload))
        return _status(data), _body(data)

    def _ack(self, token: str) -> tuple:
        payload = (f"POST /ack?token={token} HTTP/1.1\r\n"
                   "Host: h\r\nConnection: close\r\n\r\n").encode()
        data = self.loop.run_until_complete(_raw(self.port, payload))
        return _status(data), _body(data)

    def _ack_since(self, token: str, since: int) -> tuple:
        payload = (f"POST /ack?token={token}&since={since} HTTP/1.1\r\n"
                   "Host: h\r\nConnection: close\r\n\r\n").encode()
        data = self.loop.run_until_complete(_raw(self.port, payload))
        return _status(data), _body(data)

    def test_idle_reports_inactive(self) -> None:
        status, body = self._get("sekrit")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"active": False})

    def test_requires_token(self) -> None:
        status, body = self._get("")
        self.assertEqual(status, 401)
        self.assertEqual(body, {"error": "unauthorized"})

    def test_wrong_token_rejected(self) -> None:
        status, body = self._get("nope")
        self.assertEqual(status, 401)
        self.assertEqual(body, {"error": "unauthorized"})

    def test_active_then_ack_then_inactive(self) -> None:
        self.active.set("SL hit for trade 42")
        status, body = self._get("sekrit")
        self.assertEqual(status, 200)
        self.assertTrue(body["active"])
        self.assertEqual(body["detail"], "SL hit for trade 42")
        self.assertIn("since", body)

        status, body = self._ack("sekrit")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"ok": True, "cleared": True})

        status, body = self._get("sekrit")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"active": False})

    def test_ack_with_header_token(self) -> None:
        self.active.set("SL hit for trade 42")
        status, body = self._ack_h("sekrit")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"ok": True, "cleared": True})
        _, b = self._get("sekrit")
        self.assertFalse(b["active"])

    def test_ack_stale_since_does_not_clear(self) -> None:
        # A stale ack (retry, or an ack for a superseded alert) must NOT
        # silence a newer alarm the user has not dismissed.
        import crackedalert.alert_status as mod
        clock = {"t": 1_000_000}
        orig = mod.time.time

        def fake_time():
            clock["t"] += 1  # each set() lands a distinct second
            return clock["t"]

        mod.time.time = fake_time
        try:
            self.active.set("first alert")
            first_since = int(self.active.since)
            self.active.set("newer alert")
            newer_since = int(self.active.since)
        finally:
            mod.time.time = orig
        self.assertNotEqual(first_since, newer_since)

        status, body = self._ack_since("sekrit", first_since)
        self.assertEqual(status, 200)
        self.assertEqual(body, {"ok": True, "cleared": False})
        # The newer alert is still active.
        _, b = self._get("sekrit")
        self.assertTrue(b["active"])

        # A matching-since ack clears it.
        status, body = self._ack_since("sekrit", newer_since)
        self.assertEqual(status, 200)
        self.assertEqual(body, {"ok": True, "cleared": True})
        _, b = self._get("sekrit")
        self.assertFalse(b["active"])

    def test_ack_without_since_clears_for_backward_compat(self) -> None:
        # Old app versions ack without a `since`; treat as "clear whatever
        # is active now" so they still work.
        self.active.set("old-style alert")
        status, body = self._ack("sekrit")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"ok": True, "cleared": True})
        _, b = self._get("sekrit")
        self.assertFalse(b["active"])

    def test_ack_when_idle_returns_cleared_false(self) -> None:
        status, body = self._ack("sekrit")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"ok": True, "cleared": False})

    def test_ack_requires_token(self) -> None:
        self.active.set("whatever")
        status, body = self._ack("")
        self.assertEqual(status, 401)
        # still active after a failed ack
        _, b = self._get("sekrit")
        self.assertTrue(b["active"])

    def test_header_token_accepted(self) -> None:
        status, body = self._get_h("sekrit")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"active": False})

    def test_header_token_required(self) -> None:
        status, body = self._get_h("")
        self.assertEqual(status, 401)
        self.assertEqual(body, {"error": "unauthorized"})

    def test_header_wrong_token_rejected(self) -> None:
        status, body = self._get_h("nope")
        self.assertEqual(status, 401)

    def test_ack_with_header_token(self) -> None:
        self.active.set("SL hit for trade 42")
        status, body = self._ack_h("sekrit")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"ok": True, "cleared": True})
        _, b = self._get("sekrit")
        self.assertFalse(b["active"])

    def test_unknown_route_404(self) -> None:
        payload = (b"GET /nope?token=sekrit HTTP/1.1\r\n"
                   b"Host: h\r\nConnection: close\r\n\r\n")
        data = self.loop.run_until_complete(_raw(self.port, payload))
        self.assertEqual(_status(data), 404)


class OrdersEndpointTest(unittest.TestCase):
    """GET /orders backing the UI's working-orders panel."""

    def setUp(self) -> None:
        self.active = ActiveAlert()
        self.port = 18991 + (self._testMethodName.__len__() % 40)
        self.server = AlertStatusServer(token="sekrit", active=self.active,
                                        port=self.port)
        self.loop = asyncio.new_event_loop()
        self.loop.run_until_complete(self.server.start())
        self.addCleanup(self._close)

    def _close(self) -> None:
        self.loop.run_until_complete(self.server.stop())
        self.loop.close()

    def _orders(self, token: str) -> tuple:
        payload = (f"GET /orders?token={token} HTTP/1.1\r\n"
                   "Host: h\r\nConnection: close\r\n\r\n").encode()
        data = self.loop.run_until_complete(_raw(self.port, payload))
        return _status(data), _body(data)

    def test_requires_token(self) -> None:
        status, body = self._orders("")
        self.assertEqual(status, 401)
        self.assertEqual(body, {"error": "unauthorized"})

    def test_wrong_token_rejected(self) -> None:
        status, body = self._orders("nope")
        self.assertEqual(status, 401)

    def test_unavailable_without_provider(self) -> None:
        status, body = self._orders("sekrit")
        self.assertEqual(status, 503)
        self.assertEqual(body, {"error": "orders endpoint unavailable"})

    def test_returns_provider_payload(self) -> None:
        async def fake() -> dict:
            return {"accounts": {"demo": {
                "orders": [{"id": 4467051, "symbol": "XAUUSD",
                            "side": "BUY", "volume": 0.02,
                            "price": 2450.0, "sl": 2445.0,
                            "tp": 2455.0, "extra": "LIMIT"}],
                "error": None}}}
        self.server.set_orders_provider(fake)
        status, body = self._orders("sekrit")
        self.assertEqual(status, 200)
        self.assertEqual(body["accounts"]["demo"]["orders"][0]["id"],
                         4467051)
        self.assertEqual(body["accounts"]["demo"]["orders"][0]["side"],
                         "BUY")

    def test_provider_error_returns_500(self) -> None:
        async def broken() -> dict:
            raise RuntimeError("boom")
        self.server.set_orders_provider(broken)
        status, body = self._orders("sekrit")
        self.assertEqual(status, 500)
        self.assertEqual(body, {"error": "orders fetch failed"})


class AccessTokenEndpointTest(unittest.TestCase):
    """GET /ctrader-token brokers the current token to OpenCharts.

    The public alert-status token must not be able to read the access token;
    only the write API token can.
    """

    def setUp(self) -> None:
        self.active = ActiveAlert()
        self.port = 19001 + (self._testMethodName.__len__() % 40)
        self.server = AlertStatusServer(
            token="sekrit", active=self.active, port=self.port,
            api_token="write-sekrit")
        self.loop = asyncio.new_event_loop()
        self.loop.run_until_complete(self.server.start())
        self.addCleanup(self._close)

    def _close(self) -> None:
        self.loop.run_until_complete(self.server.stop())
        self.loop.close()

    def _get(self, token: str, header: str = "X-Alert-Api-Token") -> tuple:
        auth = f"{header}: {token}\r\n" if header else ""
        payload = (f"GET /ctrader-token HTTP/1.1\r\n"
                   f"Host: h\r\n{auth}"
                   "Connection: close\r\n\r\n").encode()
        data = self.loop.run_until_complete(_raw(self.port, payload))
        return _status(data), _body(data)

    def test_requires_api_token(self) -> None:
        self.server.set_access_token_provider(lambda: "ctrader-access")
        status, body = self._get("")
        self.assertEqual(status, 401)
        self.assertEqual(body, {"error": "unauthorized"})

    def test_public_status_token_rejected(self) -> None:
        self.server.set_access_token_provider(lambda: "ctrader-access")
        status, _ = self._get("sekrit", header="X-Alert-Token")
        self.assertEqual(status, 401)

    def test_returns_current_token(self) -> None:
        self.server.set_access_token_provider(lambda: "ctrader-access")
        status, body = self._get("write-sekrit")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"accessToken": "ctrader-access"})

    def test_unavailable_without_provider(self) -> None:
        status, body = self._get("write-sekrit")
        self.assertEqual(status, 503)
        self.assertEqual(body, {"error": "cTrader token unavailable"})


class AlertsEndpointTest(unittest.TestCase):
    """POST /alerts and /alerts/cancel backing the chart alert UI.

    These routes use a separate write token: the status token is stamped
    into the public command-builder page and must not create alerts.
    """

    def setUp(self) -> None:
        self.active = ActiveAlert()
        self.port = 19041 + (self._testMethodName.__len__() % 40)
        self.server = AlertStatusServer(
            token="sekrit", active=self.active, port=self.port,
            api_token="write-sekrit")
        self.loop = asyncio.new_event_loop()
        self.loop.run_until_complete(self.server.start())
        self.addCleanup(self._close)

    def _close(self) -> None:
        self.loop.run_until_complete(self.server.stop())
        self.loop.close()

    def _post(self, path: str, payload,
              token: str = "write-sekrit",
              header: str = "X-Alert-Api-Token") -> tuple:
        body = payload if isinstance(payload, bytes) else json.dumps(
            payload).encode("utf-8")
        auth = f"{header}: {token}\r\n" if header else ""
        request = (
            f"POST {path} HTTP/1.1\r\n"
            f"Host: h\r\n{auth}"
            "Content-Type: application/json\r\n"
            f"Content-Length: {len(body)}\r\n"
            "Connection: close\r\n\r\n"
        ).encode() + body
        data = self.loop.run_until_complete(_raw(self.port, request))
        return _status(data), _body(data)

    def test_create_requires_token(self) -> None:
        status, body = self._post("/alerts", {"kind": "price"}, token="")
        self.assertEqual(status, 401)
        self.assertEqual(body, {"error": "unauthorized"})

    def test_create_rejects_public_status_token(self) -> None:
        status, body = self._post(
            "/alerts", {"kind": "price"}, token="sekrit",
            header="X-Alert-Token")
        self.assertEqual(status, 401)
        self.assertEqual(body, {"error": "unauthorized"})

    def test_create_disabled_without_api_token(self) -> None:
        self.server._api_token = ""
        status, body = self._post("/alerts", {"kind": "price"}, token="")
        self.assertEqual(status, 503)
        self.assertEqual(body, {"error": "alert API disabled"})

    def test_create_unavailable_without_provider(self) -> None:
        status, body = self._post("/alerts", {"kind": "price"})
        self.assertEqual(status, 503)
        self.assertEqual(body, {"error": "alert endpoint unavailable"})

    def test_create_returns_alert(self) -> None:
        async def fake(payload: dict) -> dict:
            self.assertEqual(payload["kind"], "candle")
            return {"id": "ABCD", "kind": "candle", "target": 2450.0}

        self.server.set_alert_provider(fake)
        status, body = self._post("/alerts", {
            "kind": "candle", "symbol": "XAUUSD", "target": 2450.0,
            "direction": "above", "timeframe": "M15"})
        self.assertEqual(status, 200)
        self.assertEqual(body["ok"], True)
        self.assertEqual(body["alert"]["id"], "ABCD")

    def test_api_token_query_accepted_for_dev(self) -> None:
        async def fake(payload: dict) -> dict:
            return {"id": "DEV1", "kind": "price"}

        self.server.set_alert_provider(fake)
        status, body = self._post(
            "/alerts?api_token=write-sekrit", {"kind": "price"},
            token="", header="")
        self.assertEqual(status, 200)
        self.assertEqual(body["alert"]["id"], "DEV1")

    def test_create_rejects_invalid_json(self) -> None:
        self.server.set_alert_provider(lambda payload: None)  # never called
        status, body = self._post("/alerts", b"{not json")
        self.assertEqual(status, 400)
        self.assertEqual(body, {"error": "invalid json"})

    def test_create_maps_validation_error_to_400(self) -> None:
        async def fake(payload: dict) -> dict:
            raise ValueError("invalid timeframe")

        self.server.set_alert_provider(fake)
        status, body = self._post("/alerts", {"kind": "candle"})
        self.assertEqual(status, 400)
        self.assertEqual(body, {"error": "invalid timeframe"})

    def test_create_maps_unavailable_feed_to_503(self) -> None:
        async def fake(payload: dict) -> dict:
            raise LookupError("symbol unavailable")

        self.server.set_alert_provider(fake)
        status, body = self._post("/alerts", {"kind": "price"})
        self.assertEqual(status, 503)
        self.assertEqual(body, {"error": "symbol unavailable"})

    def test_create_provider_error_returns_500(self) -> None:
        async def broken(payload: dict) -> dict:
            raise RuntimeError("boom")

        self.server.set_alert_provider(broken)
        status, body = self._post("/alerts", {"kind": "price"})
        self.assertEqual(status, 500)
        self.assertEqual(body, {"error": "alert creation failed"})

    def test_cancel_unavailable_without_provider(self) -> None:
        status, body = self._post("/alerts/cancel",
                                  {"kind": "price", "id": "ABCD"})
        self.assertEqual(status, 503)
        self.assertEqual(body, {"error": "alert cancel endpoint unavailable"})

    def test_cancel_returns_ok(self) -> None:
        async def fake(payload: dict) -> dict:
            self.assertEqual(payload["id"], "ABCD")
            return {"id": "ABCD", "kind": "price"}

        self.server.set_cancel_alert_provider(fake)
        status, body = self._post("/alerts/cancel",
                                  {"kind": "price", "id": "ABCD"})
        self.assertEqual(status, 200)
        self.assertEqual(body, {"ok": True})

    def test_cancel_not_found_returns_404(self) -> None:
        async def fake(payload: dict) -> dict:
            raise LookupError("alert not found")

        self.server.set_cancel_alert_provider(fake)
        status, body = self._post("/alerts/cancel",
                                  {"kind": "price", "id": "ABCD"})
        self.assertEqual(status, 404)
        self.assertEqual(body, {"error": "alert not found"})


if __name__ == "__main__":
    unittest.main()
