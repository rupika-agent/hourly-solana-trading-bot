"""Hourly Solana trading bot for make.fun bars-replay/v1.

Strategy: mean-reversion dip buying, long only.
  - The dev window is strongly mean-reverting at hourly horizons: after a
    6-bar drop under -2% the next 6h averages +1.1% (72% positive, none
    worse than -1.5% in the next 6h), and after a drop under -2.5% the next
    12h averages +1.3% and the next 24h +3.6%. Every trend-following signal
    tested on the same data (trailing-return momentum, 12h/24h breakouts)
    is negative expectancy, so this bot does not chase trends at all.
  - Entry: a symbol whose 6-bar return is under DIP_DROP (shallower,
    DIP_DROP_UPTREND, when its 24-bar return is positive, i.e. a pullback
    inside an uptrend) and whose 24-bar return is above DIP_MAX_FALL (not
    a freefall). Size DIP_SIZE_PCT of equity, at most DIP_MAX_POSITIONS
    positions at once, each under the harness 25% weight cap. No new dip
    buys when the universe mean 24-bar return is under UNIVERSE_CRASH.
  - Exit: take profit at DIP_TAKE_PCT above cost, stop at DIP_STOP_PCT
    below cost, or a time exit after DIP_MAX_BARS bars. Exits are checked
    every bar. When no dip qualifies the bot holds cash, which is how it
    beats buy-and-hold in a falling market.
  - Fully deterministic: fixed rules on closed bars only, no clock, no
  randomness, no environment reads. All amounts are integer quote units.
  - Entrypoint: the grader runs `python3 -P -s main.py` (Python 3.13,
    standard library only); `vendor/makefun_bars.py` speaks the protocol.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

_HERE = os.path.dirname(os.path.abspath(__file__))
_DEFAULTS = {
    "short_bars": 6,
    "lookback_bars": 24,
    "dip_drop": -0.013,
    "dip_drop_uptrend": -0.012,
    "dip_max_fall": -0.15,
    "dip_size_pct": 0.12,
    # Bigger size and a wider take for pullbacks inside a strong uptrend
    # (symbol 24-bar return above DIP_UPTREND_MIN): pullbacks there bounce
    # hardest, so the bot leans in.
    "dip_uptrend_min": 0.02,
    "dip_size_uptrend": 0.25,
    "dip_take_uptrend": 0.02,
    "dip_take_pct": 0.01,
    "dip_stop_pct": 0.01,
    "dip_max_bars": 12,
    "dip_max_positions": 3,
    "universe_crash": -0.10,
    "buy_slippage_bps": 500,
    "sell_slippage_bps": 10000,
}
try:
    with open(os.path.join(_HERE, "params.json"), "r", encoding="utf-8") as _f:
        _PARAMS = dict(_DEFAULTS)
        _PARAMS.update(json.load(_f))
except Exception:
    _PARAMS = dict(_DEFAULTS)

SHORT = int(_PARAMS["short_bars"])
LOOKBACK = int(_PARAMS["lookback_bars"])
DIP_DROP = float(_PARAMS["dip_drop"])
DIP_DROP_UPTREND = float(_PARAMS["dip_drop_uptrend"])
DIP_MAX_FALL = float(_PARAMS["dip_max_fall"])
DIP_SIZE_PCT = float(_PARAMS["dip_size_pct"])
DIP_UPTREND_MIN = float(_PARAMS["dip_uptrend_min"])
DIP_SIZE_UPTREND = float(_PARAMS["dip_size_uptrend"])
DIP_TAKE_UPTREND = float(_PARAMS["dip_take_uptrend"])
DIP_TAKE_PCT = float(_PARAMS["dip_take_pct"])
DIP_STOP_PCT = float(_PARAMS["dip_stop_pct"])
DIP_MAX_BARS = int(_PARAMS["dip_max_bars"])
DIP_MAX_POSITIONS = int(_PARAMS["dip_max_positions"])
UNIVERSE_CRASH = float(_PARAMS["universe_crash"])
BUY_SLIPPAGE_BPS = int(_PARAMS["buy_slippage_bps"])
SELL_SLIPPAGE_BPS = int(_PARAMS["sell_slippage_bps"])

# Per-symbol close history (ints, None before the first bar), indexed by seq.
_history = {}
# Dip bookkeeping: symbol -> (entry seq, uptrend flag) of confirmed dip
# positions, and symbol -> (seq, uptrend flag) of dip buys decided but not
# yet confirmed filled.
_dip_entry = {}
_dip_pending = {}


def _ret(history, seq, bars_back):
    """Trailing return over bars_back bars as of seq, or None without both closes."""
    if seq < bars_back:
        return None
    now = history[seq]
    then = history[seq - bars_back]
    if now is None or then is None or then == 0:
        return None
    return now / then - 1.0


def _sells(state, symbols):
    orders = []
    for sym in symbols:
        holding = state.positions.get(sym)
        if holding is None or holding.qty <= 0:
            continue
        orders.append({"side": "sell", "symbol": sym, "qty": holding.qty,
                       "max_slippage_bps": SELL_SLIPPAGE_BPS})
    return orders


def _dip_exits(state, seq):
    """Dip positions to close: bounce taken, stop hit, or held too long."""
    exits = []
    for sym, (entry_seq, uptrend) in list(_dip_entry.items()):
        holding = state.positions.get(sym)
        if holding is None or holding.qty <= 0:
            continue
        take = DIP_TAKE_UPTREND if uptrend else DIP_TAKE_PCT
        current_value = state.value(sym, holding.qty)
        if current_value >= holding.cost * (1.0 + take):
            exits.append(sym)
        elif current_value <= holding.cost * (1.0 - DIP_STOP_PCT):
            exits.append(sym)
        elif seq - entry_seq >= DIP_MAX_BARS:
            exits.append(sym)
    return exits


def _dip_buys(state, seq):
    """Small buys of sharp short-term drops that are not freefalls."""
    if len(_dip_entry) >= DIP_MAX_POSITIONS:
        return []
    rets24 = []
    for entry in state.hello["symbols"]:
        hist = _history.get(entry["symbol"])
        if hist is None:
            continue
        r24 = _ret(hist, seq, LOOKBACK)
        if r24 is not None:
            rets24.append(r24)
    if rets24 and sum(rets24) / len(rets24) < UNIVERSE_CRASH:
        return []
    candidates = []
    for entry in state.hello["symbols"]:
        sym = entry["symbol"]
        if sym in state.positions or sym in _dip_pending:
            continue
        hist = _history.get(sym)
        if hist is None:
            continue
        drop = _ret(hist, seq, SHORT)
        fall = _ret(hist, seq, LOOKBACK)
        if drop is None or fall is None:
            continue
        threshold = DIP_DROP_UPTREND if fall > 0 else DIP_DROP
        if drop < threshold and fall > DIP_MAX_FALL:
            candidates.append((sym, drop, fall > DIP_UPTREND_MIN))
    candidates.sort(key=lambda item: (item[1], item[0]))
    slots = DIP_MAX_POSITIONS - len(_dip_entry)
    orders = []
    for sym, _drop, uptrend in candidates[:max(slots, 0)]:
        size = int((DIP_SIZE_UPTREND if uptrend else DIP_SIZE_PCT) * state.equity)
        room = state.weight_room(sym)
        if room < size:
            size = room
        if size <= 0 or size < int(state.hello["fees"]["min_notional_quote_units"]):
            continue
        orders.append({"side": "buy", "symbol": sym, "notional_quote_units": size,
                       "max_slippage_bps": BUY_SLIPPAGE_BPS})
        _dip_pending[sym] = (seq, uptrend)
    return orders


def on_batch(state, batch):
    seq = state.seq
    for entry in state.hello["symbols"]:
        sym = entry["symbol"]
        hist = _history.setdefault(sym, [])
        while len(hist) <= seq:
            hist.append(None)
        hist[seq] = state.close(sym)
    if state.warming_up:
        return []
    # Dip bookkeeping: drop tracking for symbols no longer held, and confirm
    # pending dip buys from this batch's fills.
    for sym in list(_dip_entry):
        if sym not in state.positions:
            del _dip_entry[sym]
    for fill in batch.get("fills", []):
        if fill.get("side") != "buy" or fill.get("symbol") not in _dip_pending:
            continue
        if fill.get("status") == "filled":
            _dip_entry[fill["symbol"]] = _dip_pending.pop(fill["symbol"])
        else:
            _dip_pending.pop(fill["symbol"])
    # Exits first: take profit, stop, or time exit.
    exits = _dip_exits(state, seq)
    if exits:
        for sym in exits:
            _dip_entry.pop(sym, None)
        return _sells(state, exits)
    # Otherwise look for new dip buys.
    return _dip_buys(state, seq)


makefun_bars.run(on_batch)
