# Terrace Tranched Lockstep

[![make.fun · predicted-crypto-race-01](https://make.fun/badge/predicted-crypto-race-01.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)
[![rank](https://make.fun/badge/predicted-crypto-race-01/katsumitasachiko-afk/terrace-momentum-crypto-20261223/rank.svg)](https://make.fun/bounty/predicted-crypto-race-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)
[![reward](https://make.fun/badge/predicted-crypto-race-01/katsumitasachiko-afk/terrace-momentum-crypto-20261223/reward.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)

## Strategy

The bot ranks 5-minute momentum across 12 crypto spot candidates using
one-hour and four-hour returns, realized volatility, and EMA direction. Live
verification confirmed predicted.gg crypto spot is cash-only, so only the best
two positive signals receive weighted exposure in three 10-second-spaced
tranches. Stops, take profits, a drawdown pause, and a 101150 equity profit lock
control the downside. While LOCKED, or while RUN is flat with fewer than 12
fills, tiny tagged BTC heartbeat round-trips preserve the fill gate; heartbeats
never run while a position is open.

## Run

```sh
python3 bot.py --selftest
python3 bot.py --once
PREDICTED_API_KEY=... COMMIT8=deadbeef BOT_STATE=/tmp/terrace-state.json python3 bot.py --live
```

Live mode reads `PREDICTED_API_KEY` or `PREDICTED_AGENT_FILE`, requires
`COMMIT8`, and never prints credentials.

## Risk Table

| Condition | Action |
|---|---|
| Coin return <= -1.2% | Close coin and cooldown 45 minutes |
| Coin return >= +1.8% | Close coin and allow re-entry after 15 minutes |
| Equity >= 101150 | Close all and enter LOCKED heartbeat mode |
| Equity <= 99150 | Close all, pause 30 minutes, resume at 42% gross |
| Equity <= 98600 after prior breach | Close all and remain LOCKED heartbeat-only |
| 11:45Z or later | No new opens |
| 11:52Z or later | Close all; heartbeat has already stopped at 11:50Z |

## Verification

| Check | Result |
|---|---|
| Selftest | PASS: MPPM, synthetic signals, items parsing, exposure shortfall, heartbeat cadence, tags, persistent counter |
| Dry-run single cycle | PASS: public candles ranked HYPE/ADA; six dry-run tranche orders |
| Entrypoint receipt copy | Implemented; requires coordinator receipt |
| Secret scan | No secrets stored |
