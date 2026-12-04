# Patient Regime Breakout Ledger — entry for make.fun bounty
# u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4
# (BTC Ledger: Trade 14 Assets, Keep the Most BTC; harness btc-ledger/v1).
#
# Strategy in one paragraph: keep the patient breakout discipline, and let
# exposure follow the market. An asset becomes buyable on a 96-candle
# breakout or an early trend confirmation (close above the 96-candle EMA,
# 48-candle return above +1.5%, fresh 24-candle high); in a flat or falling
# basket the asset must additionally prove a stronger 48-candle return
# (thresholds scale with realized volatility). Buy size follows the basket
# regime (40% of holdings in a basket uptrend, 25% flat, 20% falling) and
# scales inversely with basket volatility. Positions close on a 40-candle
# breakdown, a volatility-scaled trailing stop (10x the asset's 24-candle
# volatility, clamped 4-12%, tightened late in the window), a basket-crash
# flatten, or a portfolio drawdown guard. If nothing has traded by step
# 180, the bot buys 20% of the strongest asset so the entry always has the
# one filled trade prize eligibility requires. The score multiplies final
# BTC by (1 - worst drawdown), so the design risks most when the market
# rises calmly and least when it falls or whipsaws.
#
# Protocol (agent-fun/btc-ledger/v1): one JSON candle per line on stdin,
# exactly one JSON decision per line on stdout, answered before the next
# line is read. Prices are integer strings in pBTC per whole unit. The bot
# mirrors its own account (fills land at the next candle's open) with exact
# integer arithmetic; EMA/return/volatility gauges are pure functions of
# the closes seen, so two runs agree byte for byte.

import json
import math
import sys

STEP_MS = 15 * 60_000
START_PBTC = 10**12
QTY_PER_UNIT = 10**12
UNIVERSE = ("ETH", "SOL", "RAY")
ENTRY_N = 96
EXIT_N = 40
ALLOC_TREND = 40
ALLOC_MID = 25
ALLOC_CHOP = 20
TREND_THR = 0.015
VOL_REF = 0.0045
STOP_MULT = 10.0
STOP_MIN = 0.04
STOP_MAX = 0.12
LATE_STEP = 252
LATE_STOP_FRAC = 0.7
CRASH12 = -0.04
DD_GUARD = 0.06
DD_LOCKOUT = 12
FALLBACK_STEP = 180
EARLY_RET = 0.015
CHOP_RET = 0.02
DEEP_DOWN = -0.03
DEEP_RET = 0.04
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
        self.pending = []
        self.peak_close = {}
        self.t0 = None
        self.trades = 0
        self.peak_eq = START_PBTC
        self.lockout_until = -1

    def equity(self):
        total = self.btc
        for asset, q in self.qty.items():
            if q > 0:
                total += value(q, self.latest[asset])
        return total

    def _apply_fills(self, asset, open_price, step):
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
        self.pending = still

    def _order(self, step, asset, side, pct):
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

    def _ema(self, closes, span=96):
        alpha = 2.0 / (span + 1)
        ema = float(closes[0])
        for c in closes[1:]:
            ema = alpha * c + (1 - alpha) * ema
        return ema

    def _ret(self, asset, look):
        closes = self.closes.get(asset, [])
        if len(closes) <= look:
            return None
        return closes[-1] / closes[-look - 1] - 1.0

    def _basket_ret(self, look):
        rs = [self._ret(a, look) for a in UNIVERSE if self._ret(a, look) is not None]
        return sum(rs) / len(rs) if rs else 0.0

    def _basket_vol(self, look=24):
        rs = []
        for a in UNIVERSE:
            closes = self.closes.get(a, [])
            if len(closes) > look:
                rs += [math.log(closes[i] / closes[i - 1]) for i in range(len(closes) - look, len(closes))]
        if not rs:
            return VOL_REF
        return (sum(r * r for r in rs) / len(rs)) ** 0.5 or VOL_REF

    def _asset_vol(self, asset, look=24):
        closes = self.closes.get(asset, [])
        if len(closes) <= look:
            return VOL_REF
        rs = [math.log(closes[i] / closes[i - 1]) for i in range(len(closes) - look, len(closes))]
        return (sum(r * r for r in rs) / len(rs)) ** 0.5 or VOL_REF

    def _stop_now(self, asset, step):
        s = max(STOP_MIN, min(STOP_MAX, STOP_MULT * self._asset_vol(asset)))
        if step >= LATE_STEP:
            s *= LATE_STOP_FRAC
        return s

    def _alloc_now(self):
        b = self._basket_ret(48)
        base = ALLOC_TREND if b > TREND_THR else (ALLOC_MID if b >= 0 else ALLOC_CHOP)
        scale = min(1.2, VOL_REF / self._basket_vol())
        return max(20, min(60, int(round(base * scale))))

    def decide(self, line):
        try:
            c = json.loads(line)
        except (ValueError, RecursionError):
            return HOLD
        if not isinstance(c, dict):
            return HOLD
        asset, t = c.get("asset"), c.get("t")
        open_s, close_s = c.get("open"), c.get("close")
        if asset not in UNIVERSE or type(t) is not int:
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
        if held and close_p > self.peak_close.get(asset, close_p):
            self.peak_close[asset] = close_p
        eq = self.equity()
        if eq > self.peak_eq:
            self.peak_eq = eq
        dd = 1.0 - eq / self.peak_eq
        if dd > DD_GUARD and step > self.lockout_until:
            self.lockout_until = step + DD_LOCKOUT
        if held:
            if self._basket_ret(12) < CRASH12:
                if self._order(step, asset, "sell", 100):
                    return {"action": "sell", "pct": 100}
                return HOLD
            if close_p < self.peak_close.get(asset, close_p) * (1 - self._stop_now(asset, step)):
                if self._order(step, asset, "sell", 100):
                    return {"action": "sell", "pct": 100}
                return HOLD
            if len(closes) > EXIT_N and close_p <= min(closes[-EXIT_N - 1:-1]):
                if self._order(step, asset, "sell", 100):
                    return {"action": "sell", "pct": 100}
                return HOLD
            if dd > DD_GUARD:
                if self._order(step, asset, "sell", 100):
                    return {"action": "sell", "pct": 100}
            return HOLD
        if step <= self.lockout_until:
            return HOLD
        if len(closes) > ENTRY_N:
            sig = False
            if close_p >= max(closes[-ENTRY_N - 1:-1]):
                sig = True
            else:
                r = self._ret(asset, 48)
                if r is not None and r > EARLY_RET and close_p > self._ema(closes) and close_p >= max(closes[-25:-1]):
                    sig = True
            if sig:
                b = self._basket_ret(48)
                vs = self._basket_vol() / VOL_REF
                if b < DEEP_DOWN * vs:
                    r = self._ret(asset, 48)
                    if not (r is not None and r > DEEP_RET * vs):
                        return HOLD
                elif abs(b) < TREND_THR * vs:
                    r = self._ret(asset, 48)
                    if not (r is not None and r > CHOP_RET * vs):
                        return HOLD
                alloc = self._alloc_now()
                if self._order(step, asset, "buy", alloc):
                    return {"action": "buy", "pct": alloc}
                return HOLD
        if step >= FALLBACK_STEP and self.trades == 0 and not self.pending:
            best, best_r = None, None
            for x in UNIVERSE:
                r = self._ret(x, 48)
                if r is not None and (best_r is None or r > best_r):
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
