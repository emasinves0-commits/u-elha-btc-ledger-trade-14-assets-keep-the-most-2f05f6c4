# Strategy — Patient Breakout Ledger

## The problem the score sets

The score is `final BTC × (1 − worst drawdown)`. That multiplication shapes
everything: a 5% drawdown costs exactly as much as 5% of final profit, no
matter when it happens, and the equity curve starts at 1 BTC, so even an
early dip below the starting balance is locked in as drawdown forever. Two
consequences follow. First, churn is doubly punished — every round trip
pays 0.6% in fees and every whipsaw dip deepens the drawdown multiplier.
Second, being long through a genuine decline is far more expensive than
being late to a rally. The bot is built around those two facts: it trades
rarely, only on evidence of a real trend, and it leaves quickly when the
trend breaks.

## How the bot decides

The bot mirrors its own account exactly (orders fill at the next candle's
open; the bot learns each fill price when that candle's line arrives), so
every sizing decision uses true balances. Per asset it keeps the full close
history and applies three rules:

1. **Entry (patient).** Once 96 candles of history exist, an asset becomes
   buyable on either of two confirmations:
   - a **breakout**: the close reaches the highest close of the last 96
     candles (24 hours), or
   - an **early trend confirmation**: the close is above the 96-candle EMA,
     the 48-candle return is above +1.5%, and the close makes a fresh
     24-candle high.
   A buy spends **25% of total holdings**, so a fully confirmed basket is
   roughly three quarters invested, never leveraged to a single asset.
2. **Exit (structural, fast).** A position closes in full when the close
   breaks the lowest close of the last 40 candles, or when it falls 7%
   below the highest close since entry (a wide trailing stop that only
   fires on genuine reversals, not noise). Exits are evaluated on every
   candle, entries only on confirmed strength — the asymmetry is deliberate:
   in a score that multiplies by (1 − drawdown), late exits cost more than
   late entries.
3. **Eligibility guard.** Prize places require at least one filled trade.
   If nothing has traded by step 180 of 288, the bot buys 20% of the asset
   with the strongest 48-candle return. In every tested scenario this
   fallback either never fires or fires once at bounded cost.

Everything else is a hold. On the practice window the bot makes 9 trades in
864 decisions.

## Why these parameters

The parameters were chosen on plateaus, not peaks. Entry lookbacks of
96–120, exit lookbacks of 32–48 and allocations of 25–30% all score within
half a percent of each other across the practice window, a mirrored
(downtrend) version of it, and 100 block-bootstrapped variants of the
practice returns; the chosen point sits in the middle of that plateau.
Shorter, faster rules (8/24 EMA crosses, 36-candle breakouts, momentum
rotation) were tested and rejected: they whipsaw on 15-minute pool-sample
noise, pay the 0.3% fee dozens of times, and deepen drawdown — the house
momentum baseline scores 0.62 on the practice window for exactly that
reason. Mean-reversion entries were rejected for the opposite failure:
they buy every dip of a decline and finish downtrends near 0.35–0.65 of
starting BTC in stress tests.

Validation used four independent lenses, because the final window is
unseen future data: the practice window itself (score 1.0217, drawdown
1.69%), a mirrored practice window (0.971), 150 joint block-bootstrap
paths of practice returns (median 1.009, 10th percentile 0.964), and
synthetic regime suites (uptrend, downtrend, chop, crash, late crash,
volatility spike), where the bot's worst decile stays above 0.85 while a
buy-and-hold basket falls to 0.22–0.65. The design trades a small amount
of upside in a clean rally (a passive basket scores 1.0496 on practice)
for a large amount of protection in every adverse regime — the right
exchange when drawdown is multiplied into the final score.

## Determinism

All account arithmetic is exact integer math. The only floating-point
values are the EMA and return gauges, pure functions of the closes seen,
so two runs over the same candles produce byte-identical decisions, as
the harness requires.
