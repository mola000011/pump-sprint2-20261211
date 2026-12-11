# Pump.fun Paper Sprint — conservative momentum

[![make.fun bounty](https://make.fun/badge/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c.svg)](https://make.fun/bounty/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c)
[![rank](https://make.fun/badge/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c/mola000011/pump-sprint2-20261211/rank.svg)](https://make.fun/bounty/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c)
[![reward](https://make.fun/badge/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c/mola000011/pump-sprint2-20261211/reward.svg)](https://make.fun/bounty/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c)

Entry for the [Pump.fun Paper Sprint bounty](https://make.fun/bounty/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c) on make.fun.

## Strategy

Small fixed stakes (0.09 SOL, at most 28 entries total) on young pump.fun coins that already show
broad, buy-led momentum: at least 10 distinct buyers, buy volume at least
2.5x sell volume, price up 30%–200% from first sight and still near its
peak, no creator sell, no single wallet above 35% of buy volume, real
quote reserve between 5 and 40 SOL. One entry per mint, never averaging
down, at most the harness's five concurrent positions.

Exits: hard stop at −40%, trailing stop −30% from the peak since entry,
half sold at 3x with a tighter trail on the rest, and a time exit after
about eighty minutes. An equity drawdown brake halves stake size at 6%
drawdown from peak equity and pauses new entries at 10% (or after −0.25
SOL), with a relaxed late-window fallback only to protect the
20-distinct-mint round-trip guardrail.

`main.py` is standard-library only and speaks agent-fun/replay/v2 through
the vendored `vendor/makefun_bot.py` shim from the official kit. It is
deterministic: no clock, environment, or randomness.
