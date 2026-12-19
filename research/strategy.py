"""Single-leg, USD-denominated research simulator. Never connects to a broker."""
from dataclasses import dataclass
from math import floor, isfinite


@dataclass(frozen=True)
class Policy:
    point: float = .01
    contract: float = 100
    step: float = .01
    commission: float = 3.5  # USD per lot, per side
    slippage: float = 1     # adverse points on each fill
    risk: float = .005
    leverage: float = 30
    stop: int = 500
    trigger: int = 300
    trail: int = 200
    spread: int = 50
    entry: float = .65
    impulse: float = .55
    exit: float = .45
    pullback: float = .60

    def __post_init__(self):
        if not all(isfinite(x) and x >= 0 for x in vars(self).values()):
            raise ValueError("Invalid policy")
        if min(self.point, self.contract, self.step, self.risk, self.leverage,
               self.stop, self.trail) <= 0 or self.risk > 1:
            raise ValueError("Invalid risk or instrument")


class Book:
    def __init__(self, policy=Policy()):
        self.p = policy
        self.cash = self.peak = 10000.
        self.drawdown = self.gains = self.losses = 0.
        self.trades = self.side = 0
        self.last_seq = 0

    def mark(self, price):
        equity = self.cash
        if self.side:
            equity += self.side * (price - self.fill) * self.volume * self.p.contract
        self.peak = max(equity, self.peak)
        self.drawdown = max(self.drawdown, 1 - equity / self.peak)

    def step(self, seq, tick, signal=None, final=False):
        if seq <= self.last_seq:
            raise ValueError("Duplicate or out-of-order decision")
        self.last_seq = seq
        p, d = self.p, self.side
        slip = p.slippage * p.point
        if d:
            price = tick.bid if d == 1 else tick.ask
            self.mark(price)
            reason = None
            if d * (price - self.stop) <= 0:
                reason = "stop"
            elif signal and (signal["macro"][int(d < 0)] < p.exit or
                             signal["child"][1] >= p.pullback):
                reason = "belief"
            elif final:
                reason = "boundary"
            if reason:
                out = price - d * slip
                pnl = (d * (out - self.fill) * p.contract - 2*p.commission) * self.volume
                self.cash += pnl + self.volume * p.commission
                self.trades += 1
                self.gains += max(0, pnl)
                self.losses += max(0, -pnl)
                self.side = 0
                self.mark(price)
                return dict(action="close", reason=reason, price=out, pnl=pnl, volume=self.volume)
            if d * (price - self.fill) >= p.trigger * p.point:
                self.stop = d * max(d*self.stop, d*price - p.trail*p.point)
            return dict(action="hold", stop=self.stop)
        if not signal or final:
            return dict(action="flat")
        bull, bear, _ = signal["macro"]
        if max(bull, bear) < p.entry or signal["child"][0] < p.impulse:
            return dict(action="skip", reason="belief")
        if tick.ask - tick.bid > p.spread * p.point + 1e-10:
            return dict(action="skip", reason="spread")
        d = 1 if bull >= bear else -1
        price = (tick.ask if d == 1 else tick.bid) + d * slip
        loss = (p.stop*p.point + slip)*p.contract + 2*p.commission
        cap = min(self.cash*p.risk/loss, self.cash*p.leverage/(price*p.contract))
        lots = floor(cap/p.step)*p.step
        if lots < p.step:
            return dict(action="skip", reason="risk/margin")
        self.side, self.volume, self.fill = d, lots, price
        self.stop = price - d*p.stop*p.point
        self.cash -= lots*p.commission
        self.mark(tick.bid if d == 1 else tick.ask)
        return dict(action="open", side=d, volume=lots, price=price, stop=self.stop)

    def stats(self):
        return dict(trades=self.trades, cash=self.cash, drawdown=self.drawdown,
                    profit_factor=self.gains/self.losses if self.losses else None,
                    gross_profit=self.gains, gross_loss=self.losses, open_side=self.side)
