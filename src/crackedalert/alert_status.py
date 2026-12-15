"""Tiny in-process HTTP endpoint exposing the bot's "active alert" state.

A small mobile alarm app on the user's phone polls ``GET /alert-status`` to
decide whether to ring until dismissed. This module is deliberately
stdlib-only (no new dependency): an asyncio server that answers routes
inside the bot's existing event loop.

Routes (read routes require the ``ALERT_STATUS_TOKEN`` as ``?token=`` or
the ``X-Alert-Token`` header; the two write routes require the separate
``ALERT_API_TOKEN`` as ``?api_token=`` or the ``X-Alert-Api-Token``
header, because the status token is public in the command-builder page):

    GET  /alert-status
        -> 200 {"active": false}                       (no alert running)
        -> 200 {"active": true, "since": <unix_ts>,
                "detail": "<escaped alert text>"}      (an alert is live)
        -> 401 {"error": "unauthorized"}               (bad/missing token)

    GET  /orders
        -> 200 {"accounts": {<shortcode>: {"orders": [...], "error": null}}}
           Working (unfilled) orders per account for the command-builder
           UI. Each order row is what TradingService.positions_or_orders
           returns ({id, symbol, side, volume, price, sl, tp, extra, ...});
           rows with an active cancel-condition watch also carry
           cancel_level so the UI can show and amend it.
        -> 503 {"error": "orders endpoint unavailable"} (no provider wired)
        -> 500 {"error": "orders fetch failed"}         (provider raised)
        -> 401 {"error": "unauthorized"}

    POST /ack[?since=<unix_ts>]
        -> 200 {"ok": true, "cleared": true}        (cleared active state)
        -> 200 {"ok": true, "cleared": false}       (stale ack: a newer
                                                     alert superseded it)
        -> 401 {"error": "unauthorized"}

    POST /alerts     (JSON: {kind, symbol, target, direction?, timeframe?,
                            note?})
        -> 200 {"ok": true, "alert": {...}}         (created)
        -> 400 {"error": "..."}                     (invalid payload)
        -> 503 {"error": "..."}                     (feed unavailable)
        -> 503 {"error": "alert API disabled"}      (no ALERT_API_TOKEN)
        -> 401 {"error": "unauthorized"}

        Chart-created alerts are always broadcast to every subscriber
        (the equivalent of the Telegram commands' --all flag).

    POST /alerts/cancel  (JSON: {kind, id})
        -> 200 {"ok": true}                         (cancelled)
        -> 404 {"error": "alert not found"}
        -> 400 {"error": "..."}                     (invalid payload)
        -> 401 {"error": "unauthorized"}

    The alert-creation routes exist so the chart UI can place the same
    price / candle-close alerts as the Telegram commands. They go through
    the live AlertStore / CandleAlertStore, so the normal engines deliver
    them through the normal Telegram path and delete them after firing.

    POST /register-fcm   (JSON body: {"token": "<fcm device token>"})
        -> 200 {"ok": true, "devices": <n>}         (registered)
        -> 400 {"error": "no token"}                (missing body token)
        -> 503 {"error": "fcm registration unavailable"} (not wired)

    The alarm app registers its Firebase device token once (and whenever
    Firebase rotates it), so the bot can push the alert instead of
    waiting for the app's next poll. The token is opaque to this server:
    it is stored and echoed to FCM, nothing else.

    The alarm app sends the alert's ``since`` timestamp with /ack. The
    server clears only if it matches the currently-active alert, so a
    retried/stale ack can never silence a newer alert that re-armed in
    between (which caused "dismissed but it came back" / missed alarms).

The endpoints only ever reveal the alert's text/timestamp and working
order ids -- never cTrader credentials, balances, tokens, or chat ids.
/orders is READ-ONLY: nothing on this server can place, cancel, or close
orders (that stays on the token-gated Telegram side).
"""

import asyncio
import hmac
import json
import logging
import time
from typing import Awaitable, Callable, Optional
from urllib.parse import parse_qs, urlsplit

log = logging.getLogger("crackedalert.alert_status")


class ActiveAlert:
    """In-memory "an alert is firing right now" state shared with main()."""

    def __init__(self) -> None:
        self._active = False
        self._since: float = 0.0
        self._detail: str = ""

    def set(self, detail: str) -> None:
        self._active = True
        self._since = time.time()
        self._detail = detail
        log.info("alert-status: active set (%s)", detail[:60])

    def clear(self) -> None:
        if not self._active:
            return
        self._active = False
        self._since = 0.0
        self._detail = ""
        log.info("alert-status: active cleared")

    @property
    def active(self) -> bool:
        return self._active

    @property
    def since(self) -> float:
        return self._since

    @property
    def detail(self) -> str:
        return self._detail


def _json(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False).encode("utf-8")


def _make_response(status: int, body: bytes) -> bytes:
    reason = {200: "OK", 400: "Bad Request", 401: "Unauthorized",
              404: "Not Found", 500: "Internal Server Error",
              503: "Service Unavailable"}.get(status, "OK")
    crlf = "\r\n"
    head = (
        f"HTTP/1.1 {status} {reason}{crlf}"
        "Content-Type: application/json; charset=utf-8"
        f"{crlf}Connection: close{crlf}"
        f"Content-Length: {len(body)}{crlf}{crlf}"
    )
    return head.encode("utf-8") + body


class AlertStatusServer:
    """An asyncio TCP server answering the alert-status endpoints."""

    def __init__(self, token: str, active: ActiveAlert,
                 host: str = "127.0.0.1", port: int = 8190,
                 orders_provider: Optional[Callable[[], Awaitable[dict]]] = None,
                 register_fcm: Optional[Callable[[str], Awaitable[bool]]] = None,
                 alert_provider: Optional[Callable[[dict], Awaitable[dict]]] = None,
                 cancel_provider: Optional[Callable[[dict], Awaitable[dict]]] = None,
                 api_token: str = "",
                 access_token_provider: Optional[Callable[[], str]] = None
                 ) -> None:
        self._token = token
        # Separate write secret for /alerts and /alerts/cancel: the status
        # token is public (stamped into the command-builder page), so it must
        # not be able to create or cancel alerts.
        self._api_token = api_token
        self._active = active
        self._host = host
        self._port = port
        # orders_provider: async callable -> {"accounts": {...}}; wired by
        # main.py once the TradingService exists (see set_orders_provider).
        self._orders_provider = orders_provider
        # register_fcm: async (device_token) -> bool (True when new);
        # absent when the bot has no FCM credentials configured.
        self._register_fcm = register_fcm
        # alert_provider / cancel_provider: async (payload dict) -> result;
        # wired by main.py to the live alert stores and feeds.
        self._alert_provider = alert_provider
        self._cancel_provider = cancel_provider
        # Returns the current cTrader access token for the read-only
        # OpenCharts feed. Guarded by the write API token, never the public
        # alert-status token.
        self._access_token_provider = access_token_provider
        self._server: Optional[asyncio.AbstractServer] = None

    def set_orders_provider(self, provider) -> None:
        """Attach (or swap) the async callable backing GET /orders."""
        self._orders_provider = provider

    def set_access_token_provider(self, provider) -> None:
        """Attach the callable backing GET /ctrader-token."""
        self._access_token_provider = provider

    def set_alert_provider(self, provider) -> None:
        """Attach the async callable backing POST /alerts."""
        self._alert_provider = provider

    def set_cancel_alert_provider(self, provider) -> None:
        """Attach the async callable backing POST /alerts/cancel."""
        self._cancel_provider = provider

    def set_register_fcm(self, register) -> None:
        """Attach the async callable backing POST /register-fcm."""
        self._register_fcm = register

    async def _handle(self, reader: asyncio.StreamReader,
                      writer: asyncio.StreamWriter) -> None:
        try:
            request_line = await reader.readline()
            if not request_line:
                return
            try:
                method, target, _version = request_line.decode(
                    "latin-1").split(None, 2)[:3]
            except (ValueError, IndexError):
                await self._respond(writer, 400, _json({"error": "bad request"}))
                return

            # Read request headers (auth may ride in X-Alert-Token) and
            # any small body (the FCM registration carries JSON).
            headers = {}
            content_length = 0
            while True:
                line = await reader.readline()
                if line in (b"", b"\r\n", b"\n"):
                    break
                if len(line) > 8192:
                    break
                name, _, value = line.decode("latin-1").partition(":")
                if name.strip():
                    lname = name.strip().lower()
                    headers[lname] = value.strip()
                    if lname == "content-length":
                        try:
                            content_length = int(value.strip())
                        except ValueError:
                            content_length = 0
            body = b""
            if 0 < content_length <= 65536:
                try:
                    body = await asyncio.wait_for(
                        reader.readexactly(content_length), timeout=5)
                except (asyncio.IncompleteReadError,
                        asyncio.TimeoutError):
                    body = b""

            await self._dispatch(writer, method, target, headers, body)
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    async def _dispatch(self, writer, method: str, target: str,
                        headers: Optional[dict] = None,
                        body: bytes = b"") -> None:
        parsed = urlsplit(target)
        path = parsed.path.rstrip("/")
        write = method == "POST" and path in ("/alerts", "/alerts/cancel")
        # The access-token broker is read-only but must not be reachable
        # with the public status token stamped into the UI.
        needs_api_token = write or (method == "GET" and path == "/ctrader-token")
        if needs_api_token:
            if not self._api_token:
                await self._respond(
                    writer, 503, _json({"error": "alert API disabled"}))
                return
            token = ((headers or {}).get("x-alert-api-token") or "").strip()
            if not token:
                token = self._query_param(parsed.query, "api_token")
            if not token or not hmac.compare_digest(token, self._api_token):
                await self._respond(writer, 401, _json({"error": "unauthorized"}))
                return
        else:
            token = self._query_param(parsed.query, "token")
            if not token:
                token = ((headers or {}).get("x-alert-token") or "").strip()
            if not token or not self._token \
                    or not hmac.compare_digest(token, self._token):
                await self._respond(writer, 401, _json({"error": "unauthorized"}))
                return

        if method == "GET" and path == "/alert-status":
            if self._active.active:
                body = _json({"active": True,
                              "since": int(self._active.since),
                              "detail": self._active.detail})
            else:
                body = _json({"active": False})
            await self._respond(writer, 200, body)
        elif method == "GET" and path == "/orders":
            await self._respond_orders(writer)
        elif method == "GET" and path == "/ctrader-token":
            token = self._access_token_provider() if self._access_token_provider else ""
            if not token:
                await self._respond(
                    writer, 503,
                    _json({"error": "cTrader token unavailable"}))
                return
            await self._respond(writer, 200, _json({"accessToken": token}))
        elif method == "POST" and path == "/ack":
            # The app acks the alert it is seeing: clear only when its
            # `since` matches the currently-active alert. A stale ack
            # (retry, or a newer alert re-armed meanwhile) is a no-op --
            # it must not silence an alarm the user has not dismissed.
            ack_since = self._query_param(parsed.query, "since")
            cleared = False
            if self._active.active:
                try:
                    matches = ack_since == "" or \
                        int(ack_since) == int(self._active.since)
                except ValueError:
                    matches = False
                if matches:
                    self._active.clear()
                    cleared = True
            await self._respond(
                writer, 200, _json({"ok": True, "cleared": cleared}))
        elif method == "POST" and path == "/register-fcm":
            await self._respond_register_fcm(writer, body)
        elif method == "POST" and path == "/alerts/cancel":
            await self._respond_cancel_alert(writer, body)
        elif method == "POST" and path == "/alerts":
            await self._respond_create_alert(writer, body)
        else:
            await self._respond(writer, 404, _json({"error": "not found"}))

    async def _respond_register_fcm(self, writer, body: bytes) -> None:
        """POST /register-fcm: remember a device token for pushes."""
        if self._register_fcm is None:
            await self._respond(
                writer, 503,
                _json({"error": "fcm registration unavailable"}))
            return
        try:
            device_token = str(json.loads(body.decode("utf-8")).get(
                "token", "")).strip()
        except Exception:
            device_token = ""
        if not device_token or len(device_token) > 4096:
            await self._respond(writer, 400, _json({"error": "no token"}))
            return
        try:
            is_new = await self._register_fcm(device_token)
        except Exception as e:
            log.warning("fcm registration failed: %s", e)
            await self._respond(
                writer, 500, _json({"error": "registration failed"}))
            return
        log.info("fcm: device registered (%s)", "new" if is_new else
                 "already known")
        await self._respond(writer, 200, _json({"ok": True}))

    async def _respond_create_alert(self, writer, body: bytes) -> None:
        """POST /alerts: create a real price or candle-close alert."""
        if self._alert_provider is None:
            await self._respond(
                writer, 503,
                _json({"error": "alert endpoint unavailable"}))
            return
        payload = self._decode_payload(body)
        if payload is None:
            await self._respond(writer, 400, _json({"error": "invalid json"}))
            return
        try:
            data = await self._alert_provider(payload)
        except ValueError as e:
            await self._respond(
                writer, 400, _json({"error": str(e) or "invalid request"}))
            return
        except LookupError as e:
            await self._respond(
                writer, 503,
                _json({"error": str(e) or "alert source unavailable"}))
            return
        except Exception as e:
            log.warning("alert creation failed: %s", e)
            await self._respond(
                writer, 500, _json({"error": "alert creation failed"}))
            return
        await self._respond(writer, 200, _json({"ok": True, "alert": data}))

    async def _respond_cancel_alert(self, writer, body: bytes) -> None:
        """POST /alerts/cancel: delete an alert owned by the bot."""
        if self._cancel_provider is None:
            await self._respond(
                writer, 503,
                _json({"error": "alert cancel endpoint unavailable"}))
            return
        payload = self._decode_payload(body)
        if payload is None:
            await self._respond(writer, 400, _json({"error": "invalid json"}))
            return
        try:
            await self._cancel_provider(payload)
        except ValueError as e:
            await self._respond(
                writer, 400, _json({"error": str(e) or "invalid request"}))
            return
        except LookupError:
            await self._respond(writer, 404, _json({"error": "alert not found"}))
            return
        except Exception as e:
            log.warning("alert cancel failed: %s", e)
            await self._respond(
                writer, 500, _json({"error": "alert cancel failed"}))
            return
        await self._respond(writer, 200, _json({"ok": True}))

    @staticmethod
    def _decode_payload(body: bytes) -> Optional[dict]:
        try:
            payload = json.loads(body.decode("utf-8")) if body else {}
        except (UnicodeDecodeError, ValueError):
            return None
        return payload if isinstance(payload, dict) else None

    async def _respond_orders(self, writer) -> None:
        """GET /orders: working orders per account from the UI provider."""
        if self._orders_provider is None:
            await self._respond(
                writer, 503,
                _json({"error": "orders endpoint unavailable"}))
            return
        try:
            data = await self._orders_provider()
        except Exception as e:
            log.warning("orders provider failed: %s", e)
            await self._respond(
                writer, 500, _json({"error": "orders fetch failed"}))
            return
        await self._respond(writer, 200, _json(data))

    async def _respond(self, writer, status: int, body: bytes) -> None:
        try:
            writer.write(_make_response(status, body))
            await writer.drain()
        except (ConnectionError, asyncio.TimeoutError):
            pass

    async def start(self) -> None:
        if not self._token:
            log.warning("alert-status endpoint disabled: no ALERT_STATUS_TOKEN")
            return
        self._server = await asyncio.start_server(
            self._handle, self._host, self._port)
        log.info("alert-status listening on %s:%s", self._host, self._port)

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            try:
                await self._server.wait_closed()
            except Exception:
                pass

    @staticmethod
    def _query_param(query: str, name: str) -> str:
        vals = parse_qs(query, keep_blank_values=True).get(name)
        if not vals:
            return ""
        return vals[0] or ""


def build(settings) -> "AlertStatusServer":
    """Factory matching the Settings shape; endpoint disabled if no token."""
    token = getattr(settings, "alert_status_token", "") or ""
    port = getattr(settings, "alert_status_port", None) or 8190
    return AlertStatusServer(token=token, port=int(port),
                             active=ActiveAlert(),
                             api_token=getattr(settings, "alert_api_token", "") or "")
