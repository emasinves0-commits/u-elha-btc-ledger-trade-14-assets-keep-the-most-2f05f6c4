# Patient Breakout Ledger — entry for make.fun bounty
# u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4
# (BTC Ledger: Trade 14 Assets, Keep the Most BTC; harness btc-ledger/v1).
#
# Strategy in one paragraph: stay in BTC cash until an asset proves a real
# trend, then hold a patient basket. An asset becomes buyable when its close
# breaks the highest close of the last 96 candles (24 hours), or earlier when
# it closes above its 96-candle EMA with a 48-candle return above 1.5% and a
# fresh 24-candle high. Each buy spends 25% of total holdings. A position is
# closed in full when the close breaks the lowest close of the last 40
# candles, or falls 7% below its highest close since entry. If nothing has
# traded by step 180, the bot buys 20% of the strongest asset so the entry
# always has the one filled trade prize eligibility requires. Everything
# else is a hold: in this market the fee (0.3% per leg) and the score's
# drawdown multiplier punish churn far more than patience.
#
# Protocol (agent-fun/btc-ledger/v1): one JSON candle per line on stdin,
# exactly one JSON decision per line on stdout, answered before the next
# line is read. Prices are integer strings in pBTC per whole unit. The bot
# mirrors its own account (fills land at the next candle's open) with exact
# integer arithmetic; only the EMA and return gauges use floats, and both
# are pure functions of the closes seen, so two runs agree byte for byte.

import json
import math
import sys

STEP_MS = 15 * 60_000
START_PBTC = 10**12
QTY_PER_UNIT = 10**12
ENTRY_N = 96          # breakout lookback (candles)
EXIT_N = 40           # breakdown lookback (candles)
ALLOC_PCT = 25        # percent of total holdings per buy
STOP = 0.07           # trailing stop from the position's peak close
EMA_SPAN = 96
EARLY_RET = 0.015     # 48-candle return needed for an early (pre-breakout) entry
EARLY_HIGH_N = 24     # fresh-high lookback for an early entry
FALLBACK_STEP = 180   # buy something by here if nothing has traded yet
HOLD = {"action": "hold"}


def after_fee(x):
    return x * 9970 // 10000


def value(qty, price):
    return qty * price // QTY_PER_UNIT


class Bot:
    def __init__(self):
        self.btc = START_PBTC
        self.qty = {}
        self.latest = {}
        self.closes = {}
        self.pending = []  # [asset, side, amount, decided_step]
        self.peak_close = {}
        self.t0 = None
        self.trades = 0

    def equity(self):
        total = self.btc
        for asset, q in self.qty.items():
            if q > 0:
                total += value(q, self.latest[asset])
        return total

    def _apply_fills(self, asset, open_price, step):
        """Fill this asset's orders decided last step at this candle's open."""
        still = []
        for order in self.pending:
            o_asset, side, amount, decided = order
            if o_asset == asset and decided == step - 1:
                if side == "buy":
                    q = after_fee(amount) * QTY_PER_UNIT // open_price
                    if q > 0:
                        self.btc -= amount
                        if self.qty.get(asset, 0) == 0:
                            self.peak_close[asset] = open_price
                        self.qty[asset] = self.qty.get(asset, 0) + q
                        self.trades += 1
                else:
                    self.btc += after_fee(value(amount, open_price))
                    self.qty[asset] -= amount
                    self.trades += 1
                    if self.qty[asset] == 0:
                        self.peak_close.pop(asset, None)
            elif decided >= step - 1:
                still.append(order)
            # older orders missed their fill step (no candle): rejected, drop
        self.pending = still

    def _order(self, step, asset, side, pct):
        """Mirror the engine's sizing; return True when the order is sent."""
        want = self.equity() * pct // 100
        if side == "buy":
            waiting = sum(amt for _, s, amt, _ in self.pending if s == "buy")
            if want > self.btc - waiting:
                return False
            self.pending.append([asset, "buy", want, step])
            return True
        selling = sum(amt for a2, s, amt, _ in self.pending if s == "sell" and a2 == asset)
        left = self.qty.get(asset, 0) - selling
        if left <= 0:
            return False
        q = want * QTY_PER_UNIT // self.latest[asset]
        if q == 0:
            return False
        self.pending.append([asset, "sell", min(q, left), step])
        return True

    def _ema(self, closes):
        alpha = 2.0 / (EMA_SPAN + 1)
        ema = float(closes[0])
        for c in closes[1:]:
            ema = alpha * c + (1 - alpha) * ema
        return ema

    def _ret48(self, closes):
        if len(closes) <= 48:
            return None
        return closes[-1] / closes[-49] - 1.0

    def decide(self, line):
        try:
            c = json.loads(line)
        except (ValueError, RecursionError):
            return HOLD
        if not isinstance(c, dict):
            return HOLD
        asset, t = c.get("asset"), c.get("t")
        open_s, close_s = c.get("open"), c.get("close")
        if not isinstance(asset, str) or type(t) is not int:
            return HOLD
        if not (isinstance(open_s, str) and open_s.isascii() and open_s.isdigit()):
            return HOLD
        if not (isinstance(close_s, str) and close_s.isascii() and close_s.isdigit()):
            return HOLD
        if len(open_s) > 20 or len(close_s) > 20:
            return HOLD
        open_p, close_p = int(open_s), int(close_s)
        if open_p <= 0 or close_p <= 0:
            return HOLD
        if self.t0 is None:
            self.t0 = t
        step = (t - self.t0) // STEP_MS
        if step < 0:
            return HOLD
        self._apply_fills(asset, open_p, step)
        self.latest[asset] = close_p
        closes = self.closes.setdefault(asset, [])
        closes.append(close_p)
        held = self.qty.get(asset, 0) > 0
        if held:
            peak = self.peak_close.get(asset, close_p)
            if close_p > peak:
                self.peak_close[asset] = close_p
                peak = close_p
            # trailing stop: a 7% fall from the peak close ends the trade
            if close_p < peak * (1 - STOP):
                if self._order(step, asset, "sell", 100):
                    return {"action": "sell", "pct": 100}
                return HOLD
            # breakdown: close under the lowest close of the last 40 candles
            if len(closes) > EXIT_N and close_p <= min(closes[-EXIT_N - 1:-1]):
                if self._order(step, asset, "sell", 100):
                    return {"action": "sell", "pct": 100}
                return HOLD
            return HOLD
        # entries, only once a full 96-candle history exists: a breakout of
        # the 96-candle high, or an early trend confirmation (close above
        # the 96-candle EMA, 48-candle return over 1.5%, fresh 24-candle high)
        if len(closes) > ENTRY_N:
            if close_p >= max(closes[-ENTRY_N - 1:-1]):
                if self._order(step, asset, "buy", ALLOC_PCT):
                    return {"action": "buy", "pct": ALLOC_PCT}
                return HOLD
            r48 = self._ret48(closes)
            if (r48 is not None and r48 > EARLY_RET and close_p > self._ema(closes)
                    and close_p >= max(closes[-EARLY_HIGH_N - 1:-1])):
                if self._order(step, asset, "buy", ALLOC_PCT):
                    return {"action": "buy", "pct": ALLOC_PCT}
                return HOLD
        # prize eligibility needs one filled trade: force one late if needed
        if step >= FALLBACK_STEP and self.trades == 0 and not self.pending:
            best, best_r = None, None
            for x, xs in self.closes.items():
                if len(xs) > 48:
                    r = xs[-1] / xs[-49] - 1.0
                    if best_r is None or r > best_r:
                        best, best_r = x, r
            if best == asset and self._order(step, asset, "buy", 20):
                return {"action": "buy", "pct": 20}
        return HOLD


def main():
    bot = Bot()
    out = sys.stdout
    src = sys.stdin.buffer
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        out.write(json.dumps(bot.decide(line), separators=(",", ":")) + "\n")
        out.flush()


main()
