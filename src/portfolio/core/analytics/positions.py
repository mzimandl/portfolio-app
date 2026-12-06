"""Replaying the ledger of one instrument into a position."""

from bisect import bisect_left
from dataclasses import dataclass, field
from datetime import date

from portfolio.core.analytics.data import Event, PortfolioData
from portfolio.core.models import Instrument, ValuationMethod
from portfolio.core.models import TransactionKind as K

_NO_QUANTITY = 1e-12


@dataclass
class Lot:
    """Units acquired together and still held. Sales use up the oldest lots first (FIFO)."""

    date: date
    quantity: float
    # What the remaining units cost, in the instrument's currency. A purchase paid in another
    # currency is converted at the market rate of its day, so it does not matter what was
    # paid with: the units are priced in the instrument's currency from then on.
    cost: float
    cost_base: float  # what was really paid, in base currency
    staking: bool = False
    paid: float = 0.0  # what was really paid for the remaining units, in `currency`
    currency: str | None = None  # of the payment; None: base currency


@dataclass(frozen=True)
class SalePart:
    """The units of one sale that came from one purchase."""

    acquired: date | None  # None: more was sold than was held
    quantity: float
    cost: float  # in base currency
    staking: bool = False
    paid: float = 0.0  # what was paid for these units, in `currency`
    currency: str | None = None  # of that payment; None: base currency


@dataclass(frozen=True)
class Sale:
    """Units that left the position on one day, in base currency."""

    date: date
    quantity: float
    proceeds: float
    cost: float  # what the units had cost
    held_days: float  # how long they were held, averaged over the units
    parts: tuple[SalePart, ...] = ()  # which purchases the units came from, oldest first
    cash: float = 0.0  # what was received, in `currency`
    currency: str | None = None  # of the payment received; None: base currency

    @property
    def profit(self) -> float:
        return self.proceeds - self.cost


@dataclass
class Position:
    """State of one instrument after some of its events. Money is in base currency."""

    quantity: float = 0.0
    lots: list[Lot] = field(default_factory=list)  # oldest first
    realised: float = 0.0  # proceeds of sales minus what the sold units had cost
    sales: list[Sale] = field(default_factory=list)
    invested: float = 0.0  # buys and deposits
    returned: float = 0.0  # sells and withdrawals; units paid as a fee, at their cost
    fees: float = 0.0  # in money, and units paid as a fee at their cost
    dividends: float = 0.0
    # Cash put in minus cash taken out, in the instrument's currency, as a running total.
    # A manual valuation is topped up with the cash that moved since it was entered.
    cash_dates: list[date] = field(default_factory=list)
    cash_running: list[float] = field(default_factory=list)

    @property
    def cost_basis(self) -> float:
        """What the units still held cost, at the exchange rates of their purchases."""
        return sum(lot.cost_base for lot in self.lots)

    @property
    def staking_quantity(self) -> float:
        """Units still held that came from staking rewards."""
        return sum(lot.quantity for lot in self.lots if lot.staking)

    @property
    def bought_quantity(self) -> float:
        """Units still held that were bought."""
        return sum(lot.quantity for lot in self.lots if not lot.staking)

    def _sell(
        self,
        day: date,
        quantity: float,
        proceeds: float,
        cash: float = 0.0,
        currency: str | None = None,
    ) -> None:
        """Use up the oldest lots and book the difference to the realised profit."""
        cost = 0.0
        unit_days = 0.0
        remaining = quantity
        parts = []
        while remaining > _NO_QUANTITY and self.lots:
            lot = self.lots[0]
            age = (day - lot.date).days
            if lot.quantity <= remaining + _NO_QUANTITY:
                cost += lot.cost_base
                unit_days += lot.quantity * age
                remaining -= lot.quantity
                parts.append(
                    SalePart(lot.date, lot.quantity, lot.cost_base, lot.staking, lot.paid,
                             lot.currency)
                )  # fmt: skip
                self.lots.pop(0)
                continue
            share = remaining / lot.quantity
            cost += lot.cost_base * share
            unit_days += remaining * age
            parts.append(
                SalePart(lot.date, remaining, lot.cost_base * share, lot.staking,
                         lot.paid * share, lot.currency)
            )  # fmt: skip
            lot.cost -= lot.cost * share
            lot.cost_base -= lot.cost_base * share
            lot.paid -= lot.paid * share
            lot.quantity -= remaining
            remaining = 0.0
        # Selling more than is held has no cost to set against it.
        self.realised += proceeds - cost
        covered = quantity - remaining
        held_days = unit_days / covered if covered > _NO_QUANTITY else 0.0
        if remaining > _NO_QUANTITY:
            parts.append(SalePart(None, remaining, 0.0))
        self.sales.append(
            Sale(day, quantity, proceeds, cost, held_days, tuple(parts), cash, currency)
        )

    def _take_back_staking(self, day: date, quantity: float) -> None:
        """Remove staking units, oldest first. They cost nothing, so no loss is realised."""
        remaining = quantity
        for lot in [lot for lot in self.lots if lot.staking]:
            if remaining <= _NO_QUANTITY:
                break
            taken = min(lot.quantity, remaining)
            lot.quantity -= taken
            remaining -= taken
            if lot.quantity <= _NO_QUANTITY:
                self.lots.remove(lot)
        if remaining > _NO_QUANTITY:
            # More than staking ever gave: the rest are bought units, lost.
            self._sell(day, remaining, 0.0)

    def _pay_with_units(self, quantity: float) -> tuple[float, float]:
        """Remove units paid as a fee, oldest first, without selling them.

        Returns what they had cost, in the instrument's currency and in base currency.
        Units beyond those held cost nothing.
        """
        cost = cost_base = 0.0
        remaining = quantity
        while remaining > _NO_QUANTITY and self.lots:
            lot = self.lots[0]
            if lot.quantity <= remaining + _NO_QUANTITY:
                cost += lot.cost
                cost_base += lot.cost_base
                remaining -= lot.quantity
                self.lots.pop(0)
                continue
            share = remaining / lot.quantity
            cost += lot.cost * share
            cost_base += lot.cost_base * share
            lot.cost -= lot.cost * share
            lot.cost_base -= lot.cost_base * share
            lot.paid -= lot.paid * share
            lot.quantity -= remaining
            remaining = 0.0
        return cost, cost_base

    def _add_cash(self, day: date, amount: float) -> None:
        self.cash_dates.append(day)
        self.cash_running.append((self.cash_running[-1] if self.cash_running else 0.0) + amount)

    def cash_since(self, day: date | None) -> float:
        """Net cash put in on ``day`` or later (everything if ``day`` is None)."""
        if not self.cash_running:
            return 0.0
        total = self.cash_running[-1]
        if day is None:
            return total
        index = bisect_left(self.cash_dates, day)
        return total - (self.cash_running[index - 1] if index else 0.0)


def apply(
    position: Position, event: Event, instrument: Instrument, data: PortfolioData
) -> tuple[float, float]:
    """Update the position. Returns (money put in, money taken out) in base currency.

    Those two are what the investor paid and received on that day, used to measure returns:
    fees count as money put in, dividends as money taken out.
    """
    kind = event.kind
    position.fees += event.fee
    if kind in (K.BUY, K.SELL):
        cash = event.quantity * event.price
        base = cash * event.rate
        local = _to_instrument_currency(cash, base, event, instrument, data)
        if kind is K.BUY:
            position.quantity += event.quantity
            position.lots.append(
                Lot(event.date, event.quantity, local, base, paid=cash, currency=event.currency)
            )
            position.invested += base
            position._add_cash(event.date, local)
            return base + event.fee, 0.0
        position.quantity -= event.quantity
        position._sell(event.date, event.quantity, base, cash, event.currency)
        position.returned += base
        position._add_cash(event.date, -local)
        return event.fee, base
    if kind in (K.DEPOSIT, K.WITHDRAWAL):
        base = event.amount * event.rate
        local = _to_instrument_currency(event.amount, base, event, instrument, data)
        if kind is K.DEPOSIT:
            position.invested += base
            position._add_cash(event.date, local)
            return base + event.fee, 0.0
        position.returned += base
        position._add_cash(event.date, -local)
        return event.fee, base
    if kind is K.DIVIDEND:
        base = event.amount * event.rate
        position.dividends += base
        return event.fee, base
    if kind is K.STAKING_REWARD:
        position.quantity += event.quantity
        position.lots.append(Lot(event.date, event.quantity, 0.0, 0.0, staking=True))
    elif kind is K.STAKING_CORRECTION:
        position.quantity -= event.quantity
        position._take_back_staking(event.date, event.quantity)
    elif kind is K.COIN_FEE:
        # As if the units were sold at what they had cost and that money paid as the fee:
        # no profit is realised, the fee is their cost, and no money changes hands.
        position.quantity -= event.quantity
        cost, cost_base = position._pay_with_units(event.quantity)
        position.fees += cost_base
        position.returned += cost_base
        position._add_cash(event.date, -cost)
    elif kind is K.SPLIT:
        position.quantity *= event.split_ratio
        for lot in position.lots:
            lot.quantity *= event.split_ratio
    return event.fee, 0.0


def _to_instrument_currency(
    cash: float, base: float, event: Event, instrument: Instrument, data: PortfolioData
) -> float:
    if event.currency == instrument.currency:
        return cash
    rate = data.fx_at(instrument.currency, event.date)
    return base / rate if rate else cash


def value_of(
    position: Position,
    instrument: Instrument,
    data: PortfolioData,
    day: date,
    *,
    later_splits: float = 1.0,
) -> float | None:
    """Value in base currency on ``day``; None when a price or exchange rate is missing.

    ``later_splits`` is the product of split ratios after ``day``. Downloaded prices are
    expressed in today's units, so an older quantity has to be scaled the same way.
    """
    if instrument.valuation is ValuationMethod.MANUAL:
        valuations = data.valuations.get(instrument.id)
        found = valuations.at_with_date(day) if valuations else None
        if found is None:
            local = position.cash_since(None)
        else:
            valued_on, valuation = found
            local = valuation + position.cash_since(valued_on)
    else:
        if abs(position.quantity) < _NO_QUANTITY:
            return 0.0
        prices = data.prices.get(instrument.id)
        price = prices.at(day) if prices else None
        if price is None:
            return None
        local = position.quantity * later_splits * price
    rate = data.fx_at(instrument.currency, day)
    return None if rate is None else local * rate


def position_at(data: PortfolioData, instrument_id: int, as_of: date) -> Position:
    instrument = data.instruments[instrument_id]
    position = Position()
    for event in data.events.get(instrument_id, []):
        if event.date > as_of:
            break
        apply(position, event, instrument, data)
    return position
