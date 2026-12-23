#!/usr/bin/env python3
"""Terrace Tranched Lockstep: a stdlib-only predicted.gg crypto race bot."""
import argparse
import json
import math
import os
import random
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

API_BASE = "https://api.predicted.gg"
KRAKEN = "https://api.kraken.com/0/public"
UNIVERSE = {
    "BTC-USD": "XBTUSD", "ETH-USD": "ETHUSD", "SOL-USD": "SOLUSD",
    "XRP-USD": "XRPUSD", "HYPE-USD": "HYPEUSD", "DOGE-USD": "XDGUSD",
    "NEAR-USD": "NEARUSD", "ADA-USD": "ADAUSD", "SUI-USD": "SUIUSD",
    "LINK-USD": "LINKUSD", "LTC-USD": "LTCUSD", "AVAX-USD": "AVAXUSD",
}
STOP_PCT = -0.012
TAKE_PCT = 0.018
LOCK_EQUITY = 101150.0
PAUSE_EQUITY = 99150.0
RUIN_EQUITY = 98600.0
RACE_END_HOUR = 12
ENTRY_INTERVAL = 900
HEARTBEAT_INTERVAL = 1080
TRANCHE_CAPS = {"BTC-USD": 25000.0, "ETH-USD": 25000.0,
                "SOL-USD": 12000.0, "XRP-USD": 12000.0, "HYPE-USD": 12000.0}


def response_items(data, fallback_key=None):
    """Normalize current API item envelopes while retaining old response fallbacks."""
    if isinstance(data, list):
        return data
    if not isinstance(data, dict):
        return []
    if isinstance(data.get("items"), list):
        return data["items"]
    if fallback_key and isinstance(data.get(fallback_key), list):
        return data[fallback_key]
    return []


def exposure_shortfall(target_notional, held_notional, direction):
    """Return only target exposure not already held in the signal direction."""
    aligned = max(0.0, float(held_notional) * int(direction))
    return max(0.0, float(target_notional) - aligned)


def long_only_signals(ranked, limit=2):
    """Cash-only crypto spot accepts buys; negative momentum remains cash."""
    return [item for item in ranked if item[1].get("direction", 0) > 0][:limit]


def race_minutes(moment=None):
    moment = moment or utc_now()
    return moment.hour * 60 + moment.minute


def can_open_now(moment=None):
    return race_minutes(moment) < 11 * 60 + 45


def heartbeat_allowed(moment=None):
    return race_minutes(moment) < 11 * 60 + 50


def close_window_started(moment=None):
    return race_minutes(moment) >= 11 * 60 + 52


def heartbeat_due(last_at, now, interval=HEARTBEAT_INTERVAL):
    return float(now) - float(last_at or 0) >= interval


def tranche_cap(symbol):
    return TRANCHE_CAPS.get(symbol, 4000.0)


def order_was_accepted(result):
    if not isinstance(result, dict) or not result:
        return False
    order = result.get("order", result)
    status = str(order.get("status", "")).lower() if isinstance(order, dict) else ""
    return bool(status) and status not in {"error", "refused", "rejected"}


def utc_now():
    return datetime.now(timezone.utc)


def log_event(event, **fields):
    row = {"time": utc_now().isoformat(), "event": event}
    row.update(fields)
    # Values are deliberately restricted to JSON data supplied by the bot/API.
    print(json.dumps(row, separators=(",", ":"), sort_keys=True), flush=True)


def sign(value):
    return 1 if value > 0 else -1 if value < 0 else 0


def ema(values, span):
    if not values:
        return 0.0
    alpha = 2.0 / (span + 1.0)
    result = float(values[0])
    for value in values[1:]:
        result = alpha * float(value) + (1.0 - alpha) * result
    return result


def log_returns(closes):
    return [math.log(b / a) for a, b in zip(closes, closes[1:]) if a > 0 and b > 0]


def signal_from_candles(candles):
    """Return a normalized signal from [(timestamp, open, high, low, close, volume)]."""
    closes = [float(c[4]) for c in candles]
    if len(closes) < 40 or any(c <= 0 for c in closes[-40:]):
        return None
    one_hour = closes[-13] if len(closes) >= 13 else closes[0]
    four_hour = closes[-49] if len(closes) >= 49 else closes[0]
    ret_1h = closes[-1] / one_hour - 1.0
    ret_4h = closes[-1] / four_hour - 1.0
    returns = log_returns(closes[-49:])
    vol_1h = statistics.stdev(returns[-12:]) if len(returns) >= 12 else 0.002
    vol_equiv = max(vol_1h * math.sqrt(12.0), 0.002)
    trend = sign(ema(closes[-36:], 12) - ema(closes[-36:], 36))
    score = (ret_1h + 0.5 * ret_4h) / vol_equiv
    direction = sign(score)
    if direction == 0 or direction != trend or abs(ret_1h) < 0.0025:
        return None
    return {"score": score, "direction": direction, "ret_1h": ret_1h,
            "ret_4h": ret_4h, "vol": vol_equiv, "price": closes[-1]}


def mppm(returns, risk_free=None):
    risk_free = risk_free or [0.0] * len(returns)
    if not returns or len(returns) != len(risk_free):
        raise ValueError("returns and risk-free series must have equal length")
    mean_power = statistics.fmean(((1.0 + r) / (1.0 + rf)) ** -9
                                  for r, rf in zip(returns, risk_free))
    return (365.0 / -9.0) * math.log(mean_power)


class State:
    def __init__(self, path):
        self.path = path
        self.data = {"counter": 0, "shorting": None, "mode": "RUN",
                     "pause_until": 0.0, "breached": False, "cooldowns": {}}
        try:
            with open(path, "r", encoding="utf-8") as handle:
                loaded = json.load(handle)
            if isinstance(loaded, dict):
                self.data.update(loaded)
        except (OSError, ValueError):
            pass

    def save(self):
        directory = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(directory, exist_ok=True)
        temporary = self.path + ".tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(self.data, handle, sort_keys=True)
        os.replace(temporary, self.path)

    def next_id(self, commit8):
        if not commit8 or len(commit8) != 8:
            raise ValueError("COMMIT8 must contain the first 8 commit hex characters")
        self.data["counter"] = int(self.data.get("counter", 0)) + 1
        self.save()
        return "mf1.%s.%d" % (commit8, self.data["counter"])


class HttpClient:
    def __init__(self, live):
        self.live = live
        self.key = os.environ.get("PREDICTED_API_KEY", "")
        if not self.key and os.environ.get("PREDICTED_AGENT_FILE"):
            try:
                with open(os.environ["PREDICTED_AGENT_FILE"], encoding="utf-8") as handle:
                    self.key = json.load(handle).get("api_key", "")
            except (OSError, ValueError):
                self.key = ""

    def request(self, url, method="GET", payload=None, predicted=False):
        headers = {"User-Agent": "terrace-momentum-crypto/1.0"}
        if predicted:
            if not self.key:
                raise RuntimeError("live API key is unavailable")
            headers["Authorization"] = "Bearer " + self.key
        body = None
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=body, headers=headers, method=method)
        with urllib.request.urlopen(request, timeout=25) as response:
            raw = response.read()
        return json.loads(raw.decode("utf-8")) if raw else {}

    def candles(self, pair):
        data = self.request(KRAKEN + "/OHLC?" + urllib.parse.urlencode({"pair": pair, "interval": 5}))
        result = data.get("result", {})
        rows = next((value for key, value in result.items() if key != "last"), [])
        return [(float(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[6]))
                for r in rows]

    def last_price(self, symbol):
        pair = UNIVERSE[symbol]
        data = self.request(KRAKEN + "/Ticker?" + urllib.parse.urlencode({"pair": pair}))
        result = data.get("result", {})
        quote = next(iter(result.values()), {})
        return float(quote.get("c", [0])[0])

    def account(self):
        return self.request(API_BASE + "/v1/account", predicted=True)

    def positions(self):
        return self.request(API_BASE + "/v1/positions", predicted=True)

    def fills(self):
        return self.request(API_BASE + "/v1/fills", predicted=True)

    def orders(self, client_id=None):
        suffix = ""
        if client_id:
            suffix = "?" + urllib.parse.urlencode({"client_order_id": client_id})
        return self.request(API_BASE + "/v1/orders" + suffix, predicted=True)

    def place(self, body):
        return self.request(API_BASE + "/v1/orders", method="POST", payload=body, predicted=True)


def equity_of(account):
    try:
        return float(account.get("equity", 100000))
    except (AttributeError, TypeError, ValueError):
        return 100000.0


def select_signals(client):
    ranked = []
    for symbol, pair in UNIVERSE.items():
        try:
            signal = signal_from_candles(client.candles(pair))
            if signal:
                ranked.append((symbol, signal))
        except (OSError, ValueError, KeyError, urllib.error.URLError) as exc:
            log_event("signal_error", symbol=symbol, error=type(exc).__name__)
    ranked.sort(key=lambda item: abs(item[1]["score"]), reverse=True)
    return long_only_signals(ranked)


class Trader:
    def __init__(self, client, state, live, commit8):
        self.client = client
        self.state = state
        self.live = live
        self.commit8 = commit8
        self.equity = 100000.0

    def refresh_equity(self):
        if self.live:
            try:
                self.equity = equity_of(self.client.account())
            except (OSError, ValueError, RuntimeError, urllib.error.URLError) as exc:
                log_event("account_error", error=type(exc).__name__, equity=self.equity)
        return self.equity

    def order_body(self, symbol, side, notional=None, effect="open", order_type="market",
                   limit=None, qty=None):
        body = {"client_order_id": self.state.next_id(self.commit8), "symbol": symbol,
                "asset_class": "crypto", "side": side, "type": order_type,
                "time_in_force": "day", "position_effect": effect}
        if qty is not None:
            body["qty"] = format(abs(float(qty)), ".12f")
        elif notional is not None:
            body["notional"] = format(max(1.0, float(notional)), ".8f")
        else:
            raise ValueError("order requires exactly one of notional or qty")
        if limit is not None:
            body["limit_price"] = format(float(limit), ".8f")
        return body

    def submit(self, body, wait=True, allow_retry=True):
        self.last_order_accepted = False
        if not self.live:
            log_event("would_order", symbol=body["symbol"], side=body["side"],
                      notional=body.get("notional", body.get("qty")), client_order_id=body["client_order_id"],
                      status="dry_run", filled_qty="0", equity=self.equity)
            self.last_order_accepted = True
            return {"order": {"status": "dry_run", "filled_qty": "0"}}
        try:
            result = self.client.place(body)
            order = result.get("order", result)
            self.last_order_accepted = order_was_accepted({"order": order})
            log_event("order", symbol=body["symbol"], side=body["side"],
                      notional=body.get("notional", body.get("qty")), client_order_id=body["client_order_id"],
                      status=order.get("status"), filled_qty=order.get("filled_qty", "0"),
                      equity=self.equity)
            final = order
            if wait:
                final = self.poll(body["client_order_id"])
                if final:
                    order.update(final)
                    log_event("order_final", symbol=body["symbol"],
                              client_order_id=body["client_order_id"],
                              status=final.get("status"),
                              filled_qty=final.get("filled_qty", "0"), equity=self.equity)
            if isinstance(result, dict):
                result["order"] = order
            if (allow_retry and body.get("position_effect") == "open" and
                    body.get("type") == "market" and "notional" in body):
                try:
                    intended = float(body["notional"])
                    filled_qty = float(final.get("filled_qty", 0) or 0)
                    avg_price = float(final.get("avg_fill_price", 0) or 0)
                    filled_value = filled_qty * avg_price
                except (TypeError, ValueError):
                    intended = filled_value = 0.0
                status = str(final.get("status", "")).lower()
                if intended and status in {"cancelled", "partial", "partially_filled", "volume_cap"} and filled_value < intended * .60:
                    retry = self.order_body(body["symbol"], body["side"], intended / 2.0)
                    log_event("remainder_retry", symbol=body["symbol"],
                              client_order_id=retry["client_order_id"],
                              notional=retry["notional"], equity=self.equity)
                    self.submit(retry, wait=True, allow_retry=False)
            return result
        except urllib.error.HTTPError as exc:
            log_event("order_error", symbol=body["symbol"], side=body["side"],
                      client_order_id=body["client_order_id"], status=exc.code, equity=self.equity)
            if exc.code == 422 and body["side"] == "sell" and body["position_effect"] == "open":
                self.state.data["shorting"] = False
                self.state.save()
            return {}
        except (OSError, RuntimeError, ValueError) as exc:
            log_event("order_error", symbol=body["symbol"], client_order_id=body["client_order_id"],
                      status=type(exc).__name__, equity=self.equity)
            return {}

    def poll(self, client_id):
        deadline = time.time() + 25.0
        while time.time() < deadline:
            try:
                result = self.client.orders(client_id)
                rows = response_items(result, "orders")
                order = rows[0] if rows else (result.get("order", {}) if isinstance(result, dict) else {})
                status = str(order.get("status", "")).lower()
                if status in {"filled", "cancelled", "rejected", "refused", "done"}:
                    return order
            except (OSError, RuntimeError, ValueError, urllib.error.URLError):
                pass
            time.sleep(5)
        return {}

    def open_tranches(self, ranked, gross=0.85):
        now = time.time()
        if (not ranked or self.state.data.get("mode") == "LOCKED" or
                self.state.data.get("pause_until", 0) > now or
                now - float(self.state.data.get("last_entry_at", 0)) < ENTRY_INTERVAL or
                not can_open_now()):
            return
        held = {}
        for position in self.normalized_positions():
            symbol = position.get("symbol")
            try:
                qty = float(position.get("qty", 0))
                mark = float(position.get("mark_price", 0) or 0)
                value = float(position.get("market_value", 0) or 0)
                held[symbol] = value if value else qty * mark
            except (TypeError, ValueError):
                continue
        remaining_gross = self.equity * gross - sum(abs(value) for value in held.values())
        if remaining_gross <= 0:
            return
        total_strength = sum(abs(item[1]["score"]) for item in ranked) or 1.0
        opened = False
        for symbol, signal in ranked:
            cooldown = float(self.state.data.get("cooldowns", {}).get(symbol, 0))
            if cooldown > now:
                continue
            weight = min(0.55, gross * abs(signal["score"]) / total_strength)
            target = self.equity * weight
            direction = signal["direction"]
            if direction <= 0:
                continue
            shortfall = exposure_shortfall(target, held.get(symbol, 0.0), direction)
            shortfall = min(shortfall, remaining_gross)
            if shortfall <= 0:
                continue
            side = "buy"
            planned = min(shortfall, tranche_cap(symbol) * 3.0)
            tranche_notional = planned / 3.0
            for tranche in range(3):
                if tranche:
                    time.sleep(10)
                body = self.order_body(symbol, side, tranche_notional)
                result = self.submit(body)
                if self.last_order_accepted:
                    opened = True
            remaining_gross -= planned
            if remaining_gross <= 0:
                break
        if opened:
            self.state.data["last_entry_at"] = now
            self.state.save()

    def close_position(self, symbol, side, qty, reason):
        body = self.order_body(symbol, side, effect="close", qty=qty)
        result = self.submit(body)
        log_event("risk_close", symbol=symbol, reason=reason, client_order_id=body["client_order_id"],
                  equity=self.equity, status="submitted" if result else "failed")

    def normalized_positions(self):
        if not self.live:
            return []
        try:
            raw = self.client.positions()
            return response_items(raw, "positions")
        except (OSError, RuntimeError, ValueError, urllib.error.URLError):
            return []

    def manage_risk(self, ranked):
        self.refresh_equity()
        now = time.time()
        mode = self.state.data.get("mode", "RUN")
        if self.equity >= LOCK_EQUITY:
            mode = "LOCKED"
            self.state.data["mode"] = mode
            self.state.save()
            self.close_all("profit_lock")
        elif self.equity <= RUIN_EQUITY:
            mode = "LOCKED"
            self.state.data["mode"] = mode
            self.state.save()
            self.close_all("drawdown_lock")
        elif self.equity <= PAUSE_EQUITY and mode == "RUN" and not self.state.data.get("breached"):
            self.state.data["breached"] = True
            self.state.data["pause_until"] = now + 1800
            self.state.save()
            self.close_all("drawdown_pause")
        if mode == "LOCKED":
            self.heartbeat()
            return
        if self.state.data.get("pause_until", 0) > now:
            log_event("paused", equity=self.equity, until=self.state.data["pause_until"])
            return
        held = self.normalized_positions()
        signals = {symbol: signal for symbol, signal in ranked}
        for position in held:
            symbol = position.get("symbol")
            try:
                qty = abs(float(position.get("qty", position.get("quantity", 0))))
                entry = float(position.get("avg_cost", position.get("avg_entry_price", 0)) or 0)
            except (TypeError, ValueError):
                continue
            if not entry or not qty:
                continue
            mark = self.position_mark(position, symbol, qty, entry)
            if not mark:
                continue
            side = "sell" if float(position.get("qty", qty)) > 0 else "buy"
            change = mark / entry - 1.0 if side == "sell" else entry / mark - 1.0
            reason = "stop" if change <= STOP_PCT else "take_profit" if change >= TAKE_PCT else None
            signal = signals.get(symbol)
            if signal and abs(signal["ret_1h"]) >= 0.004 and sign(signal["score"]) != sign(float(position.get("qty", 1))):
                reason = "signal_flip"
            if reason:
                self.close_position(symbol, side, qty, reason)
                cooldown = 2700 if reason == "stop" else 900
                self.state.data.setdefault("cooldowns", {})[symbol] = now + cooldown
                self.state.save()
        self.heartbeat(run_mode=True)

    def close_all(self, reason):
        for position in self.normalized_positions():
            symbol = position.get("symbol")
            try:
                qty = float(position.get("qty", position.get("quantity", 0)))
            except (TypeError, ValueError):
                continue
            if qty:
                self.close_position(symbol, "sell" if qty > 0 else "buy", abs(qty), reason)

    def position_mark(self, position, symbol, qty, entry):
        try:
            mark = float(position.get("mark_price", 0) or 0)
            if mark > 0:
                return mark
        except (TypeError, ValueError):
            pass
        try:
            mark = self.client.last_price(symbol)
            if mark > 0:
                return mark
        except (KeyError, OSError, RuntimeError, ValueError, urllib.error.URLError):
            pass
        try:
            market_value = abs(float(position.get("market_value", 0) or 0))
            if market_value and qty:
                return market_value / qty
        except (TypeError, ValueError, ZeroDivisionError):
            pass
        return entry

    def heartbeat(self, run_mode=False):
        if not self.live:
            return
        if not heartbeat_allowed() or not heartbeat_due(self.state.data.get("last_heartbeat_at", 0), time.time()):
            return
        if run_mode:
            if self.state.data.get("mode", "RUN") != "RUN":
                return
            if self.state.data.get("pause_until", 0) > time.time() or self.normalized_positions():
                return
        try:
            fill_count = len(response_items(self.client.fills(), "fills")) if self.live else 0
        except (OSError, RuntimeError, ValueError, urllib.error.URLError):
            fill_count = 0
        if run_mode and fill_count >= 12:
            return
        self.state.data["last_heartbeat_at"] = time.time()
        self.state.save()
        body = self.order_body("BTC-USD", "buy", 250.0)
        result = self.submit(body)
        if self.live and result:
            order = result.get("order", {})
            try:
                filled_qty = float(order.get("filled_qty", 0) or 0)
            except (TypeError, ValueError):
                filled_qty = 0.0
            if filled_qty:
                self.close_position("BTC-USD", "sell", filled_qty, "heartbeat")
            else:
                close_body = self.order_body("BTC-USD", "sell", 250.0, effect="close")
                self.submit(close_body)
        log_event("heartbeat", fills=fill_count, equity=self.equity)


def synthetic_candles(direction=1, count=60):
    rows = []
    price = 100.0
    for index in range(count):
        price *= 1.0008 if direction > 0 else 0.9992
        rows.append((index * 300, price, price * 1.001, price * .999, price, 1000.0))
    return rows


def selftest():
    assert round(mppm([0.0, 0.01]), 2) == 1.78
    positive = signal_from_candles(synthetic_candles(1))
    negative = signal_from_candles(synthetic_candles(-1))
    assert positive and positive["direction"] == 1
    assert negative and negative["direction"] == -1
    assert long_only_signals([("up", positive), ("down", negative)]) == [("up", positive)]
    assert response_items({"items": [{"id": 1}]}) == [{"id": 1}]
    assert response_items({"positions": [{"id": 2}]}, "positions") == [{"id": 2}]
    assert exposure_shortfall(100.0, 40.0, 1) == 60.0
    assert exposure_shortfall(100.0, 100.0, 1) == 0.0
    assert exposure_shortfall(100.0, -40.0, -1) == 60.0
    assert not heartbeat_due(1000, 1000 + 1079)
    assert heartbeat_due(1000, 1000 + 1080)
    assert tranche_cap("BTC-USD") == 25000.0
    assert tranche_cap("ETH-USD") == 25000.0
    assert tranche_cap("SOL-USD") == 12000.0
    assert tranche_cap("ADA-USD") == 4000.0
    path = os.path.join("/tmp", "terrace-selftest-state-%d.json" % os.getpid())
    try:
        state = State(path)
        first = state.next_id("deadbeef")
        second = state.next_id("deadbeef")
        assert first == "mf1.deadbeef.1" and second == "mf1.deadbeef.2"
        assert len(first) <= 64
        print("PASS mppm: r=[0,0.01] -> %.2f" % mppm([0.0, 0.01]))
        print("PASS signal: synthetic up/down ranking and EMA agreement")
        print("PASS long-only: negative synthetic signal excluded")
        print("PASS parsing: items envelopes and legacy fallbacks")
        print("PASS exposure: target shortfall and zero-at-target")
        print("PASS heartbeat: 18-minute cadence gate")
        print("PASS tranche caps: BTC/ETH 25000, SOL/XRP/HYPE 12000, other 4000")
        print("PASS tags: mf1.commit8.counter format")
        print("PASS state: persistent monotonic counter")
    finally:
        for suffix in ("", ".tmp"):
            try:
                os.remove(path + suffix)
            except OSError:
                pass
    return 0


def within_close_window():
    now = utc_now()
    return now.hour >= RACE_END_HOUR


def run_cycle(trader):
    trader.refresh_equity()
    if close_window_started():
        trader.close_all("race_end")
        return
    ranked = select_signals(trader.client)
    log_event("signals", count=len(ranked), picks=[item[0] for item in ranked], equity=trader.equity)
    trader.manage_risk(ranked)
    gross = 0.42 if trader.state.data.get("breached") else 0.85
    if trader.state.data.get("mode") != "LOCKED":
        trader.open_tranches(ranked, gross=gross)


def main():
    parser = argparse.ArgumentParser(description="Terrace Tranched Lockstep crypto race bot")
    parser.add_argument("--live", action="store_true", help="place predicted.gg orders")
    parser.add_argument("--once", action="store_true", help="run one signal/risk cycle")
    parser.add_argument("--selftest", action="store_true", help="run offline checks")
    args = parser.parse_args()
    if args.selftest:
        return selftest()
    commit8 = os.environ.get("COMMIT8", "dryrun00")
    if args.live and (not commit8 or len(commit8) != 8):
        parser.error("--live requires COMMIT8 containing exactly 8 characters")
    state_path = os.environ.get("BOT_STATE", "/tmp/terrace-bot-state.json")
    client = HttpClient(args.live)
    trader = Trader(client, State(state_path), args.live, commit8)
    failures = 0
    while True:
        try:
            if within_close_window():
                trader.close_all("race_end")
                break
            run_cycle(trader)
            failures = 0
            if args.once:
                break
            time.sleep(60)
        except KeyboardInterrupt:
            trader.close_all("interrupt")
            break
        except (OSError, RuntimeError, ValueError, urllib.error.URLError) as exc:
            failures += 1
            log_event("cycle_error", error=type(exc).__name__, backoff=min(300, 2 ** min(failures, 8)),
                      equity=trader.equity)
            time.sleep(min(300, 2 ** min(failures, 8)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
