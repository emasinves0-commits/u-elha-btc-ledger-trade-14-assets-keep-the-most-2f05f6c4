# Strategy — Patient Regime Breakout Ledger

## The problem the score sets

The score is `final BTC × (1 − worst drawdown)`. That multiplication shapes
everything: a 5% drawdown costs exactly as much as 5% of final profit, and
the equity curve starts at 1 BTC, so every dip below the running peak is
locked in as drawdown forever. Two consequences follow. First, churn is
doubly punished — every round trip pays 0.6% in fees and every whipsaw dip
deepens the drawdown multiplier. Second, exposure should follow the
market: the same breakout leg that earns in a calm basket uptrend bleeds
in a falling or whipsawing one. The bot therefore keeps a patient breakout
discipline and lets position size, entry proof and stop distance adapt to
the basket regime and realized volatility.

## How the bot decides

The bot mirrors its own account exactly (orders fill at the next candle's
open; the bot learns each fill price when that candle's line arrives), so
every sizing decision uses true balances. Per asset it keeps the full close
history and applies four rules:

1. **Entry (patient, regime-gated).** Once 96 candles of history exist, an
   asset becomes buyable on a breakout (close reaches the highest close of
   the last 96 candles) or an early confirmation (close above the
   96-candle EMA, 48-candle return above +1.5%, fresh 24-candle high). In
   a flat basket the asset must additionally show a 48-candle return above
   +2%, and in a falling basket above +4% (both thresholds scale with
   realized volatility) — breakouts into a weak market must prove more.
2. **Regime- and volatility-scaled sizing.** Buy size is 40% of holdings
   when the basket's 48-candle return is above +1.5%, 25% when it is
   flat-to-positive, and 20% (the minimum) when it is falling; the size
   then scales inversely with the basket's 24-candle volatility against a
   0.45% reference (capped at 1.2×). The bot risks most when the market
   rises calmly, least when it falls or whipsaws.
3. **Exits.** A position closes in full on a 40-candle breakdown, a
   trailing stop of 10× the asset's 24-candle volatility from its peak
   close (clamped to 4–12%, tightened to 70% after step 252), a
   basket-crash flatten (basket 12-candle return below −4%), or a
   portfolio drawdown guard (equity 6% below its peak flattens everything
   and locks out entries for 12 steps).
4. **Eligibility guard.** Prize places require at least one filled trade.
   If nothing has traded by step 180, the bot buys 20% of the asset with
   the strongest 48-candle return.

Everything else is a hold. On the practice window the bot makes 5 trades
in 864 decisions.

## Why these parameters

The parameters were chosen on plateaus, not peaks, and validated on four
independent lenses because the final window is unseen future data: the
practice window itself (score 1.0346, final BTC 1.0539, worst drawdown
1.83%), cold-start folds of the practice window (0.989 / 1.000 / 1.026),
200 joint block-bootstrap paths of practice returns (median 0.993, 10th
percentile 0.953), and synthetic regime suites (uptrend 1.133, downtrend
1.001, chop 1.023, volatility spike at 2× returns 1.055, crash suite with
a −8% basket shock at four timings 0.883–1.027, mirrored window 0.963).
Faster rules (short EMA crosses, momentum rotation, mean-reversion dip
ladders) were tested and rejected: they whipsaw on 15-minute pool-sample
noise and pay the fee dozens of times — the house momentum baseline
scores 0.62 on the practice window for exactly that reason. Fixed-size
breakout patience was the strongest simple alternative; regime- and
volatility-scaled sizing beats it on the practice window (1.0346 vs
1.0217) and in uptrend, chop and early/mid crash timings, because
exposure follows the basket instead of treating every breakout alike.

The design accepts a known tail cost: a single-step basket crash in the
final steps, while fully invested in a rally, still marks drawdown before
any exit can fill (late-crash suite 0.883). No causal rule can avoid the
first step of a shock; the guards bound everything after it.

## Determinism

All account arithmetic is exact integer math. The only floating-point
values are EMA, return and volatility gauges — pure functions of the
closes seen — so two runs over the same candles produce byte-identical
decisions, as the harness requires.
