#!/usr/bin/env python3
"""Solana hourly bars bot: observe, then rotate into positive momentum.

Strategy (72h forward window, no warm-up assumed but warm-up handled):
- Observe the first 12 hourly bars. Entering blind at bar 0 is exactly the
  buy-and-hold baseline this entry must beat, minus extra rotation costs.
- Every 12 bars after that (12, 24, 36, 48, 60) score every symbol by a
  blended log-return momentum over the lookbacks available so far
  (3h/6h/12h/24h, weights 0.5/1/1/1). Hold the top 4 symbols whose score is
  positive, targeting 25% of equity each (the per-symbol cap). If fewer
  than 4 score positive, the rest stays in cash: in a broad downtrend the
  cash filter is what beats an always-invested baseline, and in an uptrend
  four concentrated winners can outrun an equal-weight basket.
- Between rebalances, a held symbol that falls 6% from its highest close
  since entry is sold at the next open (trailing stop), capping drawdown
  well inside the 25% guardrail. It can re-enter at the next rebalance if
  its momentum score is positive again.
- Buys are split into two tranches (60% at the rebalance, the rest 6 bars
  later if momentum is still positive), averaging entry timing.
- Sells fill at the next open and never fund same-reply buys, so rotation
  buys are sent on the following batch once the proceeds are in cash.
- Trade-count guardrail: orders sent are counted; at the bar-60 rebalance,
  if fewer than 8 orders have been sent, the target list is widened to the
  top 4 by score regardless of sign and underweight positions are topped
  up, so the entry meets the minimum-trades bar with real rebalancing.
- No new buys are decided after bar 66: a late round trip cannot recover
  its ~25bps-per-side fee/slippage/impact cost before the flatten.

Deterministic: no clock, no environment, no randomness. Speaks the
agent-fun/bars-replay/v1 line protocol on stdin/stdout directly.
"""

import json
import math
import sys

OBSERVE_BARS = 12
REBALANCE_EVERY = 12
TOP_N = 4
TARGET_WEIGHT = 0.25
TRAILING_STOP = 0.06
LOOKBACKS = ((3, 0.5), (6, 1.0), (12, 1.0), (24, 1.0))
MAX_SLIPPAGE_BPS = 10_000
LAST_BUY_BAR = 66
MIN_TRADES = 8


class Bot:
    def __init__(self, hello):
        self.hello = hello
        self.symbols = [s["symbol"] for s in hello["symbols"]]
        self.meta = {s["symbol"]: s for s in hello["symbols"]}
        self.warmup = int(hello.get("warmup_bars", 0))
        self.closes = {s: [] for s in self.symbols}  # latest close per batch
        self.cash = int(hello["capital"]["quote_units"])
        self.equity = self.cash
        self.positions = {}  # symbol -> qty (int)
        self.high_since_entry = {}
        self.pending_want = None  # buys to send next batch, after sells fill
        self.topup = None  # (bar, want): second tranche, 6 bars after first
        self.orders_sent = 0
        self.next_id = 1

    def order_id(self):
        cid = "o%d" % self.next_id
        self.next_id += 1
        return cid

    def value(self, symbol, qty):
        closes = self.closes[symbol]
        if not closes or closes[-1] is None or qty == 0:
            return 0
        meta = self.meta[symbol]
        return (
            qty
            * closes[-1]
            * 10 ** int(self.hello["capital"]["quote_scale"])
            // 10 ** (int(meta["qty_scale"]) + int(meta["price_scale"]))
        )

    def score(self, symbol):
        closes = [c for c in self.closes[symbol] if c is not None]
        if len(closes) < 4:
            return None
        total = 0.0
        weight = 0.0
        for lookback, w in LOOKBACKS:
            if len(closes) > lookback:
                total += w * math.log(closes[-1] / closes[-1 - lookback])
                weight += w
        if weight == 0:
            return None
        return total / weight

    def buys_for(self, want, rel_bar, fraction=1.0):
        if rel_bar > LAST_BUY_BAR:
            return []
        caps = self.hello["caps"]
        min_notional = int(self.hello["fees"]["min_notional_quote_units"])
        target = int(TARGET_WEIGHT * self.equity)
        max_weight_value = int(caps["max_weight_bps"]) * self.equity // 10_000
        orders = []
        cash_left = self.cash
        for symbol in want:
            if len(orders) >= int(caps["max_orders_per_bar"]):
                break
            closes = self.closes[symbol]
            if not closes or closes[-1] is None:
                continue
            held_value = self.value(symbol, self.positions.get(symbol, 0))
            room = min(target, max_weight_value) - held_value
            amount = min(int(room * fraction), cash_left)
            if amount < min_notional:
                continue
            # Only top up when meaningfully underweight, to avoid churn.
            if held_value > 0 and amount < target // 8:
                continue
            orders.append(
                {
                    "side": "buy",
                    "client_id": self.order_id(),
                    "symbol": symbol,
                    "notional_quote_units": str(amount),
                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                }
            )
            cash_left -= amount
        return orders

    def sells_for(self, symbols):
        orders = []
        for symbol in symbols:
            qty = self.positions.get(symbol, 0)
            if qty > 0:
                orders.append(
                    {
                        "side": "sell",
                        "client_id": self.order_id(),
                        "symbol": symbol,
                        "qty": str(qty),
                        "max_slippage_bps": MAX_SLIPPAGE_BPS,
                    }
                )
        return orders

    def on_batch(self, batch):
        seq = int(batch["seq"])
        bars = {b["symbol"]: b for b in batch["bars"]}
        for symbol in self.symbols:
            bar = bars.get(symbol)
            if bar is not None:
                self.closes[symbol].append(int(bar["c"]))
            else:
                prev = self.closes[symbol][-1] if self.closes[symbol] else None
                self.closes[symbol].append(prev)
        account = batch["account"]
        self.cash = int(account["cash_quote_units"])
        self.equity = int(account["equity_quote_units"])
        self.positions = {
            p["symbol"]: int(p["qty"]) for p in account["positions"] if int(p["qty"]) > 0
        }
        for symbol in list(self.high_since_entry):
            if symbol not in self.positions:
                del self.high_since_entry[symbol]
        for symbol in self.positions:
            close = self.closes[symbol][-1]
            if close is not None:
                self.high_since_entry[symbol] = max(
                    self.high_since_entry.get(symbol, close), close
                )

        rel = seq - self.warmup
        orders = []
        if rel >= 0:
            if self.pending_want is not None:
                want = self.pending_want
                self.pending_want = None
                orders = self.buys_for(want, rel, fraction=0.6)
                if orders:
                    self.topup = (rel + 6, want)
            elif self.topup is not None and rel >= self.topup[0]:
                _, want = self.topup
                self.topup = None
                want = [s for s in want if (self.score(s) or 0) > 0 or s in self.positions]
                orders = self.buys_for(want, rel)
            else:
                stopped = [
                    s
                    for s in self.positions
                    if self.closes[s][-1] is not None
                    and s in self.high_since_entry
                    and self.closes[s][-1]
                    < self.high_since_entry[s] * (1.0 - TRAILING_STOP)
                ]
                is_rebalance = (
                    rel >= OBSERVE_BARS and (rel - OBSERVE_BARS) % REBALANCE_EVERY == 0
                )
                if is_rebalance:
                    scores = {}
                    for symbol in self.symbols:
                        value = self.score(symbol)
                        if value is not None:
                            scores[symbol] = value
                    ranked = sorted(scores, key=lambda s: (-scores[s], s))
                    want = [s for s in ranked[:TOP_N] if scores[s] > 0]
                    # Minimum-trades guardrail at the last full rebalance.
                    if rel >= 60 and self.orders_sent < MIN_TRADES:
                        want = ranked[:TOP_N]
                    sells = [s for s in self.positions if s not in want]
                    for s in stopped:
                        if s in self.positions and s not in sells:
                            sells.append(s)
                            if s in want:
                                want.remove(s)
                    if sells:
                        orders = self.sells_for(sells)
                        self.pending_want = want
                    else:
                        orders = self.buys_for(want, rel, fraction=0.6)
                        if orders:
                            self.topup = (rel + 6, want)
                elif stopped:
                    orders = self.sells_for(stopped)
        self.orders_sent += len(orders)
        return orders


def main():
    bot = None
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch":
            orders = bot.on_batch(msg)
            out.write(
                json.dumps(
                    {"type": "reply", "seq": msg["seq"], "orders": orders},
                    separators=(",", ":"),
                )
                + "\n"
            )
            out.flush()
        elif kind == "done":
            return


if __name__ == "__main__":
    main()
