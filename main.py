"""Conservative momentum paper trader for pump.fun replay (agent-fun/replay/v2).

Angle: small fixed stakes on young coins that already show broad, buy-led
momentum, with a trailing stop, a hard stop, a time exit and an equity
drawdown brake. This is deliberately not a breadth/core+filler book: at most
the harness's five concurrent positions, one entry per mint, no averaging
down, no chasing parabolic tops, and stake size halves (then entries pause)
as drawdown from peak equity grows. A relaxed fallback late in the window
protects the 20-distinct-mint round-trip guardrail if strict filters starve.

Deterministic: no clock, no environment, no randomness; candidates are
ranked by a fixed score with mint as tie-break.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL
STAKE = 90_000_000            # 0.09 SOL per entry
MIN_STAKE = 20_000_000        # 0.02 SOL floor (guardrail round trip is 0.01)
BUY_SLIPPAGE_BPS = 800
SELL_SLIPPAGE_BPS = 1000
MAX_AGE_SLOTS = 1200          # only young coins (~10 min at 0.4 s/slot)
MAX_HOLD_SLOTS = 12000         # time exit (~80 min at 0.4 s/slot)
MIN_RESERVE = 5 * SOL         # real quote reserve needed for a full stake cap
MAX_RESERVE = 40 * SOL        # skip late-curve coins near completion
MIN_BUYERS = 10
MIN_TRADES = 15
MIN_BUY_SELL_RATIO = 2.5
MIN_RISE = 1.3               # price vs first seen: momentum must exist
MAX_RISE = 3.0                # ...but never chase a parabolic top
MAX_PEAK_DROP = 0.85          # still near its peak when we enter
MAX_BUYER_SHARE = 0.35        # one wallet must not dominate buy volume
HARD_STOP = 0.60              # exit at -40% from entry price
TRAIL = 0.70                  # trailing stop: -30% from peak since entry
TAKE_PROFIT = 3.0             # sell half at 3x, trail the rest tighter
TRAIL_AFTER_TP = 0.85
DD_HALVE = 0.06               # drawdown brake thresholds on peak equity
DD_PAUSE = 0.10
LOSS_PAUSE = 250_000_000      # stop new entries after -0.25 SOL equity
FALLBACK_AFTER_SLOTS = 20_000  # relax filters if guardrail count is behind
GUARDRAIL_MINTS = 24
MAX_ENTRIES = 28  # cap total entries: fees punish churn


class Coin:
    __slots__ = ("mint", "creator", "created_slot", "first_price", "peak_price",
                 "buy_vol", "sell_vol", "buyers", "buyer_vol", "creator_sold",
                 "trades", "last_trade_slot")

    def __init__(self, mint, creator, slot, price):
        self.mint = mint
        self.creator = creator
        self.created_slot = slot
        self.first_price = price
        self.peak_price = price
        self.buy_vol = 0
        self.sell_vol = 0
        self.buyers = set()
        self.buyer_vol = {}
        self.creator_sold = False
        self.trades = 0
        self.last_trade_slot = slot


coins = {}
entered = {}       # mint -> dict(entry_price, peak, entry_slot, took_profit)
traded_mints = set()
start_slot = None
peak_equity = None


def price_of(curve):
    if curve is None or curve.virtual_token_reserves <= 0:
        return 0.0
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def equity(state):
    total = state.cash
    for mint, holding in state.positions.items():
        p = price_of(state.curves.get(mint))
        total += int(holding.token_amount * p * 0.9875)  # net of ~1.25% fees
    return total


def observe(state, batch):
    for e in batch["events"]:
        mint = e["mint"]
        curve = state.curves.get(mint)
        price = price_of(curve)
        if e["event"] == "CreateEvent":
            if mint not in coins:
                coins[mint] = Coin(mint, e.get("creator"), e["slot"], price)
            continue
        if e["event"] != "TradeEvent":
            continue
        coin = coins.get(mint)
        if coin is None:
            coin = coins[mint] = Coin(mint, None, e["slot"], price)
        if coin.first_price <= 0 and price > 0:
            coin.first_price = price
        if price > coin.peak_price:
            coin.peak_price = price
        amount = int(e.get("sol_amount") or 0)
        coin.trades += 1
        coin.last_trade_slot = e["slot"]
        if e.get("is_buy"):
            coin.buy_vol += amount
            user = e.get("user")
            if user:
                coin.buyers.add(user)
                coin.buyer_vol[user] = coin.buyer_vol.get(user, 0) + amount
        else:
            coin.sell_vol += amount
            if coin.creator and e.get("user") == coin.creator:
                coin.creator_sold = True


def entry_score(coin, price):
    rise = price / coin.first_price if coin.first_price > 0 else 0.0
    ratio = coin.buy_vol / max(1, coin.sell_vol)
    return (min(rise, 3.0) + min(ratio, 5.0) * 0.3
            + min(len(coin.buyers), 40) * 0.02)


def passes(coin, curve, price, slot, relaxed):
    if coin.creator_sold or curve.complete:
        return False
    if slot - coin.created_slot > MAX_AGE_SLOTS:
        return False
    if slot - coin.last_trade_slot > 60:
        return False
    reserve = curve.real_quote_reserves
    if reserve < (2 * SOL if relaxed else MIN_RESERVE) or reserve > MAX_RESERVE:
        return False
    if coin.first_price <= 0 or price <= 0:
        return False
    rise = price / coin.first_price
    if relaxed:
        return len(coin.buyers) >= 4 and coin.buy_vol > coin.sell_vol and rise <= MAX_RISE
    if not (MIN_RISE <= rise <= MAX_RISE):
        return False
    if price < coin.peak_price * MAX_PEAK_DROP:
        return False
    if len(coin.buyers) < MIN_BUYERS or coin.trades < MIN_TRADES:
        return False
    if coin.buy_vol < MIN_BUY_SELL_RATIO * max(1, coin.sell_vol):
        return False
    if coin.buyer_vol and max(coin.buyer_vol.values()) > MAX_BUYER_SHARE * coin.buy_vol:
        return False
    return True


def on_batch(state, batch):
    global start_slot, peak_equity
    slot = batch["slot"]
    if start_slot is None:
        start_slot = slot
    observe(state, batch)
    caps = state.hello["caps"]
    tx = state.tx_fee_lamports()
    orders = []
    pending_sell = {p.order["mint"] for p in state.pending.values()
                    if p.order["side"] == "sell"}
    pending_buy = {p.order["mint"] for p in state.pending.values()
                   if p.order["side"] == "buy"}

    # --- exits first: hard stop, trailing stop, take-profit half, time exit
    for mint in sorted(state.positions):
        holding = state.positions[mint]
        curve = state.curves.get(mint)
        price = price_of(curve)
        pos = entered.setdefault(mint, {"entry_price": price, "peak": price,
                                        "entry_slot": slot, "took_profit": False})
        if price > pos["peak"]:
            pos["peak"] = price
        if mint in pending_sell or price <= 0 or pos["entry_price"] <= 0:
            continue
        rel = price / pos["entry_price"]
        trail = TRAIL_AFTER_TP if pos["took_profit"] else TRAIL
        sell_all = (rel <= HARD_STOP or price <= pos["peak"] * trail
                    or slot - pos["entry_slot"] >= MAX_HOLD_SLOTS
                    or (curve is not None and curve.complete))
        if sell_all:
            orders.append({"side": "sell", "mint": mint,
                           "token_amount": holding.token_amount,
                           "max_slippage_bps": SELL_SLIPPAGE_BPS})
        elif not pos["took_profit"] and rel >= TAKE_PROFIT and holding.token_amount > 1:
            pos["took_profit"] = True
            orders.append({"side": "sell", "mint": mint,
                           "token_amount": holding.token_amount // 2,
                           "max_slippage_bps": SELL_SLIPPAGE_BPS})
        if len(orders) >= caps["max_orders_per_batch"]:
            return orders

    # --- drawdown brake
    eq = equity(state)
    capital = int(state.hello["capital"]["lamports"])
    if peak_equity is None or eq > peak_equity:
        peak_equity = eq
    drawdown = 1.0 - eq / peak_equity if peak_equity else 0.0
    behind = len(traded_mints) < GUARDRAIL_MINTS
    relaxed = behind and slot - start_slot > FALLBACK_AFTER_SLOTS
    if not relaxed and (drawdown >= DD_PAUSE or eq <= capital - LOSS_PAUSE):
        return orders
    stake = STAKE // 2 if drawdown >= DD_HALVE else STAKE
    if relaxed:
        stake = min(stake, MIN_STAKE)

    # --- entries: ranked young momentum, one per mint, small fixed stake
    slots_free = caps["max_open_positions"] - state.committed_position_count()
    free = state.free_cash_lamports()
    if len(traded_mints) >= MAX_ENTRIES:
        return orders
    candidates = []
    for mint, coin in coins.items():
        if mint in entered or mint in pending_buy or mint in state.positions:
            continue
        curve = state.curves.get(mint)
        if curve is None:
            continue
        price = price_of(curve)
        if passes(coin, curve, price, slot, relaxed):
            candidates.append((-entry_score(coin, price), mint, price))
    candidates.sort()
    for _neg_score, mint, price in candidates:
        if slots_free <= 0 or len(orders) >= caps["max_orders_per_batch"]:
            break
        amount = min(stake, state.max_buy_lamports(mint))
        if amount < MIN_STAKE or free < amount + tx:
            continue
        orders.append({"side": "buy", "mint": mint, "quote_lamports": amount,
                       "max_slippage_bps": BUY_SLIPPAGE_BPS})
        entered[mint] = {"entry_price": price, "peak": price,
                         "entry_slot": slot, "took_profit": False}
        traded_mints.add(mint)
        free -= amount + tx
        slots_free -= 1
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
