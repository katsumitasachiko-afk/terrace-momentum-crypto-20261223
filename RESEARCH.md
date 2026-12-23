# Research

## 1. Requirements and Gate

The entry must be a post-open agent with zero pre-window fills, crypto fills only,
at least 10 fills during the race, and at least 80% of accepted orders tagged
`mf1.<commit8>.<n>`. The bind order is the one allowed untagged accepted order.
The entry needs a custom avatar and name, and a `PREDICTED.json` bind receipt;
the sandbox entrypoint must copy that receipt byte-for-byte to `/output`.

The race runs from 2026-12-22 12:00Z through 2026-12-23 12:00Z and is scored
in two 12-hour splits. The score is annualized MPPM at gamma 10:
`(365/(1-10))*ln(mean_t((1+r_t)/(1+rf_t))^-9)`. Paid places require positive
MPPM; liquidation or ruin is -100. The first split is exactly zero for this
fresh agent, so split two is the only return opportunity.

## 2. Rank and Field

The live field snapshot at 03:14Z showed 1,016 submissions, 164 positive,
median -0.011, rank 1 at 29.7, rank 10 at 3.44, rank 25 at 1.70, rank 50 at
0.65, and rank 100 at 0.11. A small split-two return of about +1% maps to
roughly `182 * 0.01 = 1.82` annualized MPPM, which is near the paid-place
bar implied by the observed leaderboard.

Titles are saturated around momentum (402), crypto (353), steady (199), trend
(149), bot (109), northstar (99), split (94), desk (92), gamma/mppm (~80),
basket (78), harbor (64), profit-lock (63), calm (57), tide (56), and ema
(54). Rival sources and rival implementations are withheld; only titles and
live scores were readable, so the comparison is deliberately limited to those
signals rather than invented competitor details.

## 3. Binding Rules Summary

Orders use the predicted.gg order schema, crypto spot instruments, and a normal
User-Agent. The key is read only from `PREDICTED_API_KEY` or the JSON file named
by `PREDICTED_AGENT_FILE`. Live verification confirmed predicted.gg crypto spot
is cash-only: a sell-open probe was refused with 422 `order_refused`, reason
`cash_only`. The bot is therefore strictly long-only; sell orders exist only to
close held long quantities. Every bot-created order is tagged with the required
client id. The API may partially fill a market order at a volume cap, so the
bot polls and uses fresh ids for bounded remainder attempts.

## 4. Judging and Parts Inventory

Priority is: pass all gates; maximize positive MPPM across both splits; use
lower maximum drawdown as the tie-break; and remain above the par floor. The
inventory is: [x] research, [x] bind-copy entrypoint, [x] owner wallet,
[x] tagged order ids, [x] 10-fill heartbeat path, [x] two-coin signal,
[x] tranche spacing, [x] stop/take-profit controls, [x] profit lock,
[x] drawdown pause, [x] end-of-window liquidation, [x] selftest, [x] README,
[x] license.

## 5. Candidate Strategies

| Archetype | MPPM / fees / gates | Editorial and operational risk |
|---|---|---|
| Cash plus heartbeat | Low return, low fees, excellent gates | Cannot contend if the field stays positive |
| BTC-only trend | Moderate return, low churn, easy gates | Concentration and BTC-specific reversal |
| Two-coin tranched momentum plus lock | High enough upside, controlled fees, explicit gate path | Signal noise and API timing require careful state |
| Volatile single-coin full size | High upside, high fee and ruin exposure | One bad alt move can destroy par and tie-break |
| Equal-weight basket | Diversified, but fee-heavy and diluted | Too many fills and weak signal concentration |
| Dip-buy ladder | Can capture rebound, but slow and cash intensive | Broad down days can turn ladder into falling exposure |
| Short the weakest | Not viable: live cash-only refusal; no short fees | A down market leaves this design in cash |

The selected design is **two-coin tranched momentum plus lock**: select two
positive signals only, enter in three separated tranches, cap gross exposure,
and stop opening when equity reaches the paid-place bar. Its three-word angle is **Terrace
Tranched Lockstep**. It avoids the most saturated single labels by expressing
the mechanism through tranche timing and a lock rather than naming itself
momentum, crypto, or profit-lock.

Criterion 1 is satisfied by `select_signals()` and the weighted, 55%-capped
two-coin tranche allocator in `run_cycle()`. Criterion 2 is satisfied by
`manage_risk()`, which closes at the exact stop/take thresholds, locks at
101150, and switches to tagged heartbeat round-trips while locked.
