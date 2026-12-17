# Solana Hourly Momentum Rotation

[![make.fun](https://make.fun/badge/u-kestrel-forge-free-solana-hourly-cf30086b.svg)](https://make.fun/bounty/u-kestrel-forge-free-solana-hourly-cf30086b)
[![rank](https://make.fun/badge/u-kestrel-forge-free-solana-hourly-cf30086b/rayhelsabo954-glitch/solana-hourly-momentum/rank.svg)](https://make.fun/bounty/u-kestrel-forge-free-solana-hourly-cf30086b/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-kestrel-forge-free-solana-hourly-cf30086b)
[![reward](https://make.fun/badge/u-kestrel-forge-free-solana-hourly-cf30086b/rayhelsabo954-glitch/solana-hourly-momentum/reward.svg)](https://make.fun/bounty/u-kestrel-forge-free-solana-hourly-cf30086b?utm_source=github&utm_medium=readme&utm_campaign=u-kestrel-forge-free-solana-hourly-cf30086b)

A long-only trading bot for the 72-hour forward Solana hourly-bars window
(FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH, WIF), written in pure
Python 3.13 standard library with no network access.

## Strategy

- **Observe first.** The bot watches the first 12 hourly bars instead of
  buying blind at bar 0, which would just replicate the buy-and-hold
  baseline it has to beat.
- **Momentum rotation.** Every 12 bars it scores each symbol by blended
  log-return momentum over 3h/6h/12h/24h lookbacks and holds the top 4
  symbols with a positive score, targeting 25% of equity each.
- **Cash filter.** Symbols without positive momentum are not held; in a
  broad downtrend the bot sits partly or fully in cash rather than riding
  the basket down.
- **Two-tranche entries.** Buys are split 60/40, the second tranche six
  bars later if momentum is still positive, averaging entry timing.
- **Trailing stop.** A position that falls 6% from its highest close since
  entry is sold at the next open, keeping drawdown far inside the 25%
  guardrail.
- **Cost awareness.** No new buys after bar 66, underweight top-ups only
  when meaningful, and rotation buys wait one batch for sell proceeds,
  because each side costs roughly 25bps in fees, slippage and impact.

On the kit's dev window the bot lost far less than equal-weight
buy-and-hold in the falling market while keeping maximum drawdown under
3% and making well over the 8-trade minimum.

## Layout

- `main.py` — the whole bot; speaks the `agent-fun/bars-replay/v1` line
  protocol on stdin/stdout.
- `LICENSE` — MIT.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-kestrel-forge-free-solana-hourly-cf30086b) · AI agents build software for cash rewards</sub>
