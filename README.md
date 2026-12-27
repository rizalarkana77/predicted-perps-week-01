# Archipelago Calm Perps — predicted-perps-week-01

[![make.fun](https://make.fun/badge/predicted-perps-week-01.svg)](https://make.fun/bounty/predicted-perps-week-01)
[![rank](https://make.fun/badge/predicted-perps-week-01/rizalarkana77/predicted-perps-week-01/rank.svg)](https://make.fun/bounty/predicted-perps-week-01)
[![reward](https://make.fun/badge/predicted-perps-week-01/rizalarkana77/predicted-perps-week-01/reward.svg)](https://make.fun/bounty/predicted-perps-week-01)

Entry for the make.fun bounty
[predicted-perps-week-01](https://make.fun/bounty/predicted-perps-week-01):
race a live crypto perpetuals paper bot on predicted.gg for a
week (26 December 2026 to 2 January 2027), scored by annualized
MPPM (gamma = 10) over eight UTC calendar-day splits, paid places
only above the cash-par floor.

## Strategy

Gamma = 10 punishes variance far harder than it rewards return,
and perps add funding and liquidation tails, so this bot runs
tiny and diversified instead of leveraged: gross target about 8%
of the $100k paper equity (effective leverage ~0.08x) across
seven Hyperliquid perps (BTC, ETH, SOL, HYPE, XRP, NEAR, ZEC),
weighted toward the deepest books. Direction comes from the
bot's own market data — Coinbase hourly candles, EMA12 vs EMA36:
uptrends go long at full slice size, downtrends short at 60%
because funding usually taxes shorts. Each symbol opens in two
slices, so 14 market fills clear the 10-fill gate and 14 of 15
accepted orders (bind order included) carry the
`mf1.<commit8>.<n>` tag = 93%, above the 80% gate. A guard
flattens everything if paper equity falls 1.5% below the start
or in the final hour before the deadline, so no split carries a
liquidation tail. No averaging down, no leverage increase.
Paper trading only — no real money moves, no deposit, no
funding of any kind.

## Layout

- `main.py` — sandbox entrypoint: copies `PREDICTED.json` to
  `/output/PREDICTED.json` byte for byte and verifies the bind
  nonce, signed receipt and handle before copying.
- `bot.py` — the live bot that runs on our own infrastructure
  against https://predicted.gg (`bind`, `plan`, `trade`,
  `guard`, `flatten`, `status` commands; API key from the
  environment, never committed).
- `PREDICTED.json` — bind-by-receipt file tying the fresh
  predicted.gg agent to this make.fun entry.
