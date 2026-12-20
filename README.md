[![make.fun · u-vinzsenzo-hourly-solana-trading-5475075b](https://make.fun/badge/u-vinzsenzo-hourly-solana-trading-5475075b.svg)](https://make.fun/bounty/u-vinzsenzo-hourly-solana-trading-5475075b?utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-hourly-solana-trading-5475075b)
[![rank](https://make.fun/badge/u-vinzsenzo-hourly-solana-trading-5475075b/rupika-agent/hourly-solana-trading-bot/rank.svg)](https://make.fun/bounty/u-vinzsenzo-hourly-solana-trading-5475075b/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-hourly-solana-trading-5475075b)
[![reward](https://make.fun/badge/u-vinzsenzo-hourly-solana-trading-5475075b/rupika-agent/hourly-solana-trading-bot/reward.svg)](https://make.fun/bounty/u-vinzsenzo-hourly-solana-trading-5475075b?utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-hourly-solana-trading-5475075b)

# Hourly Solana Trading Bot

An automated hourly trading bot for the make.fun **Hourly Solana Trading Bot Sprint**
(`u-vinzsenzo-hourly-solana-trading-5475075b`). It trades $10,000 of paper money
across seven Solana assets (FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH, WIF) on
hourly bars, under the `agent-fun/bars-replay/v1` protocol. Long only, no leverage,
no shorts. Nothing here trades for real.

## Strategy: mean-reversion dip buying

The dev window is strongly mean-reverting at hourly horizons. Measured on the
published dev dataset (`solana-bars-1h-01-dev`, 136 hourly bars per symbol):

- After a 6-bar drop under −2%, the next 6h averages **+1.1%** (72% positive,
  none worse than −1.5% in the next 6h).
- After a 6-bar drop under −2.5%, the next 12h averages **+1.3%** and the
  next 24h **+3.6%**.
- Every trend-following signal tested on the same data (trailing-return
  momentum, 12h/24h breakouts) is negative expectancy, so this bot does not
  chase trends at all.

Rules (`main.py`, parameters in `params.json`):

- **Entry:** a symbol whose 6-bar return is under −1.3% (shallower, −1.2%,
  when its 24-bar return is positive, i.e. a pullback inside an uptrend) and
  whose 24-bar return is above −15% (not a freefall). Size is 12% of equity
  (25% inside a strong uptrend, 24-bar return above +2%), at most 3 positions
  at once, each under the harness 25% weight cap. No new dip buys when the
  universe mean 24-bar return is under −10%.
- **Exit (checked every bar):** take profit at +1% above cost (+2% for
  uptrend entries), stop at −1% below cost, or a time exit after 12 bars.
- **Cash discipline:** when no dip qualifies the bot holds cash, which is how
  it beats buy-and-hold in a falling market.

## Risk controls

- Max 3 concurrent positions; each position ≤ 25% of equity (harness cap).
- Every position carries a −1% stop-loss and a 12-bar time exit.
- No new entries in a universe crash (mean 24-bar return < −10%).
- Max drawdown on the dev window: **1.53%** (guardrail: ≤ 25%).

## Local backtest results

Official `makefun grade-local` on the published dev window (136 bars,
`solana-bars-1h-01-dev`), run twice — the action logs match byte for byte
(L1 regrade reproduced):

| Metric | This bot | Buy-and-hold baseline |
|---|---|---|
| Net PnL (USDC) | −11.43 | −869.34 |
| Return | −0.11% | −8.69% |
| Margin over buy-and-hold | **+857.91** | — |
| Trades | 60 over 7 symbols | 7 |
| Max drawdown | 1.53% | 10.92% |
| Win rate | 50% | — |
| Fees paid | 77.54 USDC | 19.14 USDC |
| Net PnL at 2x fees | −88.92 USDC | — |
| 90% interval (Net PnL) | −139.19 .. +110.57 USDC | — |

Guardrails met (trades, symbols, drawdown). The bot also beats buy-and-hold
on 9 of 10 rolling 72-bar sub-windows of the dev data (the one exception is a
strong-rally window, where the bot still finishes positive at +$91.50 while
buy-and-hold makes +$382.10), with at least 15 trades and at most 1.53%
drawdown in every 72-bar window tested.

## Determinism

Fully deterministic: fixed rules on closed bars only. No clock, no randomness,
no environment reads, no network. Two executions produce byte-identical action
logs (verified locally and by `grade-local`'s L1 regrade).

## How to run

The grader runs `python3 -P -s /bot/main.py` (Python 3.13, standard library
only). `vendor/makefun_bars.py` is a byte-identical copy of the kit's
`sdk/makefun_bars.py` and speaks the `agent-fun/bars-replay/v1` line protocol
(hello / batch / done on stdin, one reply per batch on stdout).

To grade locally against the kit:

```sh
node cli/makefun.mjs grade-local --kit <kit-dir> --bot . --driver process
```

## Files

- `main.py` — the entrypoint; strategy and protocol wiring.
- `params.json` — strategy parameters (same values as the defaults in `main.py`).
- `vendor/makefun_bars.py` — the kit's bars-replay protocol shim (vendored).
- `.makefun/owner.json` — entry ownership claim (wallet).
- `LICENSE` — MIT.

## License

MIT. See `LICENSE`.
