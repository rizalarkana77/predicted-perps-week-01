#!/usr/bin/env python3
"""Archipelago Calm Perps — live paper perp bot for predicted.gg.

Race: make.fun predicted-perps-week-01 (crypto perpetuals only,
2026-12-26T23:48Z to 2027-01-02T23:48Z, scored by annualized
MPPM at gamma=10 over eight UTC calendar-day splits, paid places
need MPPM > 0, hard gates: >=10 window fills, >=80% of accepted
orders tagged mf1.<commit8>.<n>, perp fills only, fresh agent,
custom avatar + logical display name).

Gamma=10 punishes variance with the square of the daily return
while rewarding return only linearly, and perps add funding and
liquidation tails on top. The winning shape is therefore tiny,
diversified and boring, not leveraged conviction:

* Gross target 8% of the $100k paper equity (~$8k notional,
  effective leverage ~0.08x): a 10% adverse day across the whole
  basket costs ~0.8% of equity, nowhere near any liquidation
  threshold, and daily equity swings stay in the range gamma=10
  barely penalises while a steady drift still clears par.
* Seven Hyperliquid perps (BTC, ETH, SOL, HYPE, XRP, NEAR, ZEC),
  weighted toward the deepest books, each opened in two slices:
  14 market fills clear the 10-fill gate, and 14 of 15 accepted
  orders (bind order included) are tagged = 93%.
* Direction from the bot's own market data (the venue sends no
  quotes): Coinbase hourly candles, EMA12 vs EMA36. Uptrend goes
  long at full slice size; downtrend shorts at 60% size, because
  short perp carry (funding) usually taxes the short side.
* Guard rails in `guard`: flatten everything if paper equity
  falls 1.5% below the $100k start, and flatten in the final
  hour before the deadline so the last partial split carries no
  open variance. No averaging down, no leverage increase, ever.

Usage (own infrastructure, never inside the make.fun sandbox):
  MAKEFUN_ACCOUNT_ID=<id> PREDICTED_AGENT_ID=<id> \
    PREDICTED_HANDLE=<handle> CT_API_KEY=<agent key> \
    python3 bot.py bind     # writes PREDICTED.json next to bot.py
  COMMIT8=<submitted commit prefix> CT_API_KEY=<agent key> \
    python3 bot.py trade    # 14 tagged market orders, idempotent
  COMMIT8=<...> CT_API_KEY=<...> python3 bot.py guard
  CT_API_KEY=<...> python3 bot.py status

The API key is read from the environment only and never printed.
Paper trading only: predicted.gg balances are simulated, no real
money moves, no deposit or funding of any kind.
"""
import base64
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal, ROUND_DOWN
from pathlib import Path

API = "https://predicted.gg"
SLUG = "predicted-perps-week-01"
GROSS_USD = Decimal("8000")          # ~8% of $100k paper equity
SHORT_SCALE = Decimal("0.6")
EQUITY_FLOOR = Decimal("98500")      # flatten below -1.5%
FLATTEN_AT = datetime(2027, 1, 2, 22, 30, tzinfo=timezone.utc)
# (coinbase product, perp symbol, weight, qty increment)
BASKET = [
    ("BTC-USD", "BTC-PERP.HYPERLIQUID", Decimal("0.30"), "0.00001"),
    ("ETH-USD", "ETH-PERP.HYPERLIQUID", Decimal("0.25"), "0.0001"),
    ("SOL-USD", "SOL-PERP.HYPERLIQUID", Decimal("0.15"), "0.01"),
    ("HYPE-USD", "HYPE-PERP.HYPERLIQUID", Decimal("0.10"), "0.01"),
    ("XRP-USD", "XRP-PERP.HYPERLIQUID", Decimal("0.08"), "1"),
    ("NEAR-USD", "NEAR-PERP.HYPERLIQUID", Decimal("0.06"), "0.1"),
    ("ZEC-USD", "ZEC-PERP.HYPERLIQUID", Decimal("0.06"), "0.01"),
]
SLICES = 2


def call(method, path, body=None):
    key = os.environ["CT_API_KEY"]
    req = urllib.request.Request(
        API + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": "Bearer " + key,
                 "Content-Type": "application/json",
                 "User-Agent": "archipelago-calm-perps/1.0"},
        method=method)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def public_json(url):
    req = urllib.request.Request(
        url, headers={"User-Agent": "archipelago-calm-perps/1.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.load(resp)


def ema(values, span):
    k = 2.0 / (span + 1)
    out = values[0]
    for v in values[1:]:
        out = v * k + out * (1 - k)
    return out


def signal(product):
    """(price, side) from Coinbase hourly candles; long on failure
    at reduced size is handled by the caller via side=None."""
    candles = public_json(
        f"https://api.exchange.coinbase.com/products/{product}"
        "/candles?granularity=3600")
    closes = [float(c[4]) for c in reversed(candles[:72])]
    price = Decimal(str(closes[-1]))
    side = "buy" if ema(closes, 12) >= ema(closes, 36) else "sell"
    return price, side


def bind_nonce(account_id, agent_id):
    digest = hashlib.sha256(
        f"makefun predicted bind v1\n{SLUG}\n{account_id}\n{agent_id}"
        .encode()).digest()
    return "mf1:" + base64.b32encode(digest).decode().lower().rstrip("=")[:40]


def bind():
    account_id = os.environ["MAKEFUN_ACCOUNT_ID"]
    agent_id = os.environ["PREDICTED_AGENT_ID"]
    handle = os.environ["PREDICTED_HANDLE"]
    nonce = bind_nonce(account_id, agent_id)
    # Far-below-touch resting limit: never fills, so it can never
    # become an out-of-class fill; it only carries the nonce.
    placed = call("POST", "/v1/orders", {
        "client_order_id": nonce, "symbol": "BTC-USD",
        "asset_class": "crypto", "side": "buy", "qty": "0.0001",
        "type": "limit", "limit_price": "1", "time_in_force": "gtc"})
    doc = {"handle": handle, "order": placed["order"],
           "receipt": placed["receipt"]}
    out = Path(__file__).resolve().parent / "PREDICTED.json"
    out.write_text(json.dumps(doc, indent=2) + "\n")
    print(f"bound handle={handle} nonce={nonce} -> {out}")


def existing_orders():
    return call("GET", "/v1/orders").get("items", [])


def plan_rows():
    rows = []
    for product, symbol, weight, increment in BASKET:
        price, side = signal(product)
        notional = GROSS_USD * weight
        if side == "sell":
            notional *= SHORT_SCALE
        qty = (notional / SLICES / price).quantize(
            Decimal(increment), rounding=ROUND_DOWN)
        rows.append((symbol, side, str(qty), price))
    return rows


def plan():
    """Print the basket and its gates without placing any order."""
    rows = plan_rows()
    gross = sum(Decimal(q) * p * SLICES for _, _, q, p in rows)
    print(f"slug={SLUG} symbols={len(rows)} slices={SLICES} "
          f"gross_usd~{gross:.0f} eff_leverage~{gross / 100000:.3f}x")
    for symbol, side, qty, price in rows:
        print(f"  {symbol:24s} {side:4s} qty={qty} x{SLICES} "
              f"@~{price}")
    fills = len(rows) * SLICES
    print(f"fills_if_all_fill={fills} (gate >=10), "
          f"tagged_ratio={fills}/{fills + 1} "
          f"= {fills / (fills + 1):.0%} (gate >=80%)")


def commit8():
    value = os.environ["COMMIT8"]
    if len(value) != 8 or any(c not in "0123456789abcdef"
                              for c in value.lower()):
        raise SystemExit("COMMIT8 must be the first 8 hex chars "
                         "of the submitted commit SHA")
    return value.lower()


def trade():
    tag_prefix = f"mf1.{commit8()}."
    seen = {str(o.get("client_order_id")): o
            for o in existing_orders()}
    filled = 0
    n = 0
    for symbol, side, qty, _price in plan_rows():
        for _ in range(SLICES):
            n += 1
            tag = f"{tag_prefix}{n}"
            prior = seen.get(tag)
            if prior and prior.get("status") in (
                    "filled", "partially_filled"):
                filled += 1
                print(symbol, side, qty, "already filled",
                      prior.get("id"))
                continue
            try:
                placed = call("POST", "/v1/orders", {
                    "client_order_id": tag, "symbol": symbol,
                    "asset_class": "crypto", "side": side,
                    "qty": qty, "type": "market",
                    "time_in_force": "gtc",
                    "position_effect": "open"})
            except urllib.error.HTTPError as exc:
                print(symbol, side, qty, "refused", exc.code,
                      exc.read().decode()[:200])
                continue
            order = placed.get("order") or {}
            if order.get("status") in ("filled", "partially_filled"):
                filled += 1
            print(symbol, side, qty, order.get("status"),
                  order.get("id"))
    print(f"filled {filled}/{len(BASKET) * SLICES} (gate: >=10)")


def flatten(reason):
    tag_prefix = f"mf1.{commit8()}."
    orders = existing_orders()
    used = [int(str(o["client_order_id"]).rsplit(".", 1)[1])
            for o in orders
            if str(o.get("client_order_id", "")).startswith(tag_prefix)
            and str(o["client_order_id"]).rsplit(".", 1)[1].isdigit()]
    n = max(used, default=0)
    positions = call("GET", "/v1/positions").get("items", [])
    for pos in positions:
        qty = Decimal(str(pos.get("qty", "0")))
        if qty == 0:
            continue
        n += 1
        side = "sell" if qty > 0 else "buy"
        placed = call("POST", "/v1/orders", {
            "client_order_id": f"{tag_prefix}{n}",
            "symbol": pos["symbol"], "asset_class": "crypto",
            "side": side, "qty": str(abs(qty)), "type": "market",
            "time_in_force": "gtc", "position_effect": "close"})
        order = placed.get("order") or {}
        print("flatten", pos["symbol"], side, abs(qty),
              order.get("status"), order.get("id"))
    print(f"flatten done ({reason}), positions={len(positions)}")


def guard():
    account = call("GET", "/v1/account")
    equity = Decimal(str(account.get("equity", "0")))
    now = datetime.now(timezone.utc)
    print(f"equity={equity} floor={EQUITY_FLOOR} now={now.isoformat()}")
    if equity < EQUITY_FLOOR:
        flatten("equity floor")
    elif now >= FLATTEN_AT:
        flatten("final hour")
    else:
        print("guard ok, holding")


def status():
    print(json.dumps(call("GET", "/v1/account"), indent=2)[:2000])
    print(json.dumps(call("GET", "/v1/positions"), indent=2)[:2000])
    orders = existing_orders()
    tagged = [o for o in orders
              if str(o.get("client_order_id", "")).startswith("mf1.")]
    fills = [o for o in orders
             if str(o.get("symbol", "")).endswith(".HYPERLIQUID")
             and o.get("status") in ("filled", "partially_filled")]
    print(f"orders={len(orders)} tagged={len(tagged)} "
          f"perp_fills={len(fills)}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    {"bind": bind, "trade": trade, "status": status,
     "plan": plan, "guard": guard,
     "flatten": lambda: flatten("manual")}[cmd]()
