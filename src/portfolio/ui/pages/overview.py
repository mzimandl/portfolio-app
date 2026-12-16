"""Current state of the portfolio."""

from dataclasses import asdict

import pandas as pd
import streamlit as st

from portfolio.core import repo
from portfolio.core.analytics.allocation import allocation
from portfolio.core.analytics.overview import OverviewRow, lots, overview, sales, summarize
from portfolio.core.i18n import N_, tr
from portfolio.ui import common
from portfolio.ui.html_table import Column, Line, html_table


def _money(label: str, help: str | None = None):
    return st.column_config.NumberColumn(label, format="localized", help=help)


def _columns() -> dict:
    """Column headings of the overview tables, in the current language."""
    return {
        "ticker": tr("Ticker"),
        "name": tr("Name"),
        "type": tr("Type"),
        "currency": tr("Currency"),
        "sector": tr("Sector"),
        "country": tr("Country"),
        "quantity": st.column_config.NumberColumn(tr("Quantity"), format="%.6g"),
        "last_price": _money(tr("Last price")),
        "average_price": _money(tr("Average buy price"), tr("Of the bought units you still hold.")),
        "value": _money(tr("Value")),
        "share": st.column_config.NumberColumn(
            tr("Share"), format="percent", help=tr("Of the value of all investments.")
        ),
        "cost_basis": _money(
            tr("Cost"), tr("What the units you still hold cost. Oldest units are sold first.")
        ),
        "unrealised_profit": _money(
            tr("Unrealised"), tr("Value minus cost of what you still hold.")
        ),
        "price_profit": _money(tr("From price"), tr("Part of the unrealised profit.")),
        "fx_profit": _money(tr("From exchange rate"), tr("Part of the unrealised profit.")),
        "rewards": _money(
            tr("Staking rewards"), tr("Staking units you still hold, at today's price.")
        ),
        "realised_profit": _money(
            tr("Realised"), tr("On units sold: what you got minus what they cost.")
        ),
        "total_profit": _money(tr("Profit"), tr("Unrealised plus realised.")),
        "dividends": _money(tr("Dividends")),
        "fees": _money(tr("Fees")),
        "net_profit": _money(tr("Net profit"), tr("Profit plus dividends minus fees.")),
        "invested": _money(tr("Bought / deposited")),
        "returned": _money(tr("Sold / withdrawn")),
    }


_ROUNDED = (
    "value", "cost_basis", "unrealised_profit", "price_profit", "fx_profit", "rewards",
    "realised_profit", "total_profit", "dividends", "fees", "net_profit", "invested", "returned",
)  # fmt: skip
_TYPE_COLUMNS = [
    "type", "value", "share", "cost_basis", "unrealised_profit", "price_profit", "fx_profit",
    "rewards", "realised_profit", "total_profit", "dividends", "fees", "net_profit",
]  # fmt: skip
_VIEWS = {"compact": N_("Compact"), "detailed": N_("Detailed")}
_SEPARATE_COLUMNS = [
    "ticker", "name", "type", "currency", "value", "cost_basis", "total_profit", "invested",
    "returned", "fees", "net_profit",
]  # fmt: skip


_ROW_HEIGHT = 35  # st.dataframe's default row height in pixels
_SCROLLBAR = 12  # room below the last row for the horizontal scrollbar of a wide table


def _full_height(rows: int) -> int:
    """Height of a wide table that shows every row without scrolling down.

    ``height="content"`` leaves the horizontal scrollbar over the last row."""
    return (rows + 1) * _ROW_HEIGHT + 3 + _SCROLLBAR


def _rounded(row: dict) -> dict:
    return {k: round(v) if k in _ROUNDED and v is not None else v for k, v in row.items()}


def _share(part: float, whole: float) -> str | None:
    return common.percent(part / whole) if whole > 0 else None


_METRIC_HEIGHT = 135  # pixels: a framed number with a percentage below it


def _metric(cell, label: str, value: str, **kw) -> None:
    """A headline number in a framed box, all boxes of the same size."""
    cell.metric(label, value, border=True, height=_METRIC_HEIGHT, **kw)


def _headline(rows: list[OverviewRow], *, investments: bool) -> None:
    total = summarize(rows)["total"]
    cost = total["cost_basis"]
    if investments:
        cells = [*st.columns(4), *st.columns(4)]
        _metric(cells[0], tr("Value"), common.number(total["value"]))
        _metric(cells[1], tr("Cost of holdings"), common.number(cost))
        _metric(
            cells[2],
            tr("Unrealised profit"),
            common.number(total["unrealised_profit"], signed=True),
            delta=_share(total["unrealised_profit"], cost),
            help=tr("Value minus cost of what you still hold. The percentage is of that cost."),
        )
        _metric(
            cells[3], tr("Realised profit"), common.number(total["realised_profit"], signed=True)
        )
        _metric(cells[4], tr("Dividends"), common.number(total["dividends"]))
        _metric(cells[5], tr("Fees"), common.number(total["fees"]))
        _metric(cells[6], tr("Net profit"), common.number(total["net_profit"], signed=True))
    else:
        cells = st.columns(4)
        _metric(cells[0], tr("Value"), common.number(total["value"]))
        _metric(cells[1], tr("Still deposited"), common.number(cost))
        _metric(
            cells[2],
            tr("Profit"),
            common.number(total["total_profit"], signed=True),
            delta=_share(total["total_profit"], cost),
            help=tr("Value minus the money still deposited; the percentage is relative to it."),
        )
    if total["missing"]:
        st.warning(
            tr("No price or exchange rate for: {tickers}. They count as zero in the totals.",
               tickers=", ".join(total["missing"]))
        )  # fmt: skip


_GAIN = "background-color: rgba(46, 160, 67, 0.30)"
_LOSS = "background-color: rgba(218, 54, 51, 0.30)"


def _tint(profit: float | None) -> str:
    if profit is None or pd.isna(profit) or profit == 0:
        return ""
    return _GAIN if profit > 0 else _LOSS


def _tinted(rows: list[dict], by: str = "total_profit"):
    """The rows as a table whose lines are light green in profit and light red in loss."""
    return pd.DataFrame(rows).style.apply(lambda row: [_tint(row.get(by))] * len(row), axis=1)


# --- compact view ---------------------------------------------------------------------------
# The same rows as HTML, several numbers to a cell, so that the table fits the page.

_PARTS = (
    ("price_profit", N_("price")), ("fx_profit", N_("exchange rate")), ("rewards", N_("staking")),
)  # fmt: skip


def _signed(value: float | None) -> str:
    return common.number(value, signed=True)


def _quantity(value: float | None) -> str:
    """Up to six decimals, without trailing zeros."""
    text = common.number(value, 6)
    decimal = common.number(0.5, 1)[1]
    return text.rstrip("0").rstrip(decimal) if decimal in text else text


def _instrument_lines(row: dict) -> list[Line]:
    return [row["ticker"], *([row["name"]] if row.get("name") else []),
            f"{row['type']} · {row['currency']}"]  # fmt: skip


def _price_lines(row: dict) -> list[Line]:
    lines: list[Line] = []
    if row.get("last_price") is not None:
        lines.append((tr("now"), common.number(row["last_price"], 2)))
    if row.get("average_price") is not None:
        lines.append((tr("bought at"), common.number(row["average_price"], 2)))
    return lines


def _value_lines(row: dict) -> list[Line]:
    share = row.get("share")
    lines: list[Line] = [common.number(row["value"])]
    return lines if share is None else [*lines, common.percent(share, signed=False)]


def _of_cost(profit: float | None, cost: float | None) -> list[Line]:
    return [common.percent(profit / cost)] if profit is not None and cost and cost > 0 else []


def _part_lines(row: dict) -> list[Line]:
    return [
        (tr(label), _signed(row[key]))
        for key, label in _PARTS
        if row.get(key) is not None and round(row[key]) != 0
    ]


def _compact_columns(first: Column, *, instruments: bool) -> list[Column]:
    """Columns of the compact tables of investments: ``first`` names the row."""
    holding = [
        Column(tr("Quantity"), lambda r: [_quantity(r["quantity"])], style="plain"),
        Column(tr("Price"), _price_lines,
               tr("The last price, and the average buy price of the units you still hold, "
                  "in the instrument's currency."), style="plain"),
    ]  # fmt: skip
    return [
        first,
        *(holding if instruments else []),
        Column(tr("Value"), _value_lines, tr("And its share of the value of all investments.")),
        Column(tr("Cost"), lambda r: [common.number(r["cost_basis"])],
               tr("What the units you still hold cost. Oldest units are sold first.")),
        Column(tr("Unrealised"),
               lambda r: [_signed(r["unrealised_profit"]),
                          *_of_cost(r["unrealised_profit"], r["cost_basis"])],
               tr("Value minus cost of what you still hold; the percentage is of that cost.")),
        Column(tr("Of which"), _part_lines,
               tr("The unrealised profit by where it came from: price, exchange rate and "
                  "staking rewards held at today's price. Parts that are zero are left out."),
               style="small"),
        Column(tr("Realised"), lambda r: [_signed(r["realised_profit"])],
               tr("On units sold: what you got minus what they cost.")),
        Column(tr("Dividends"), lambda r: [common.number(r["dividends"])]),
        Column(tr("Fees"), lambda r: [common.number(r["fees"])]),
        Column(tr("Net profit"), lambda r: [_signed(r["net_profit"]),
                                            (tr("profit"), _signed(r["total_profit"]))],
               tr("Profit plus dividends minus fees. Below, the profit: unrealised plus "
                  "realised.")),
    ]  # fmt: skip


def _separate_columns() -> list[Column]:
    return [
        Column(tr("Instrument"), _instrument_lines, numeric=False),
        Column(tr("Value"), lambda r: [common.number(r["value"])]),
        Column(tr("Profit"), lambda r: [_signed(r["total_profit"]),
                                        *_of_cost(r["total_profit"], r["cost_basis"])],
               tr("Value minus the money still deposited; the percentage is relative to it.")),
        Column(tr("Still deposited"), lambda r: [common.number(r["cost_basis"]),
                                                 (tr("deposited"), common.number(r["invested"])),
                                                 (tr("withdrawn"), common.number(r["returned"]))]),
    ]  # fmt: skip


def _compact(rows: list[dict], columns: list[Column]) -> None:
    st.html(html_table(rows, columns, lambda row: _tint(row.get("total_profit"))))


def _sales(loaded: common.Loaded, include_inactive: bool) -> None:
    rows = [
        {
            "date": sale.date,
            "ticker": sale.ticker,
            "type": sale.type,
            "quantity": sale.quantity,
            "received": round(sale.proceeds),
            "cost": round(sale.cost),
            "profit": round(sale.profit),
            "held": round(sale.held_days),
        }
        for sale in sales(loaded.data, loaded.today, include_inactive=include_inactive)
        if not common.is_separate(sale.type)
    ]
    if not rows:
        return
    st.subheader(tr("Sales"))
    st.caption(
        tr(
            "Every sale and what it realised: what you received minus what those units had "
            "cost, oldest units first. Units lost (sold at price 0) show their cost as a loss."
        )
    )
    st.dataframe(
        _tinted(rows, "profit"),
        column_config={
            "date": tr("Date"),
            "ticker": tr("Ticker"),
            "type": tr("Type"),
            "quantity": st.column_config.NumberColumn(tr("Quantity"), format="%.6g"),
            "received": _money(tr("Received")),
            "cost": _money(tr("Cost")),
            "profit": _money(tr("Profit")),
            "held": tr("Held (days)"),
        },
        hide_index=True,
        height="content",
    )


def _with_share(row: dict, whole: float) -> dict:
    value = row.get("value")
    return row | {"share": value / whole if value is not None and whole > 0 else None}


def _groups(rows: list[OverviewRow], field: str, whole: float, key=None) -> list[dict]:
    """Sums per type or currency (or what ``key`` gives), with each group's share of the
    whole value."""
    sums = summarize(rows, key=key or (lambda row: getattr(row, field)))
    return [
        _with_share(
            _rounded({field: name} | {k: v for k, v in group.items() if k != "missing"}), whole
        )
        for name, group in sorted(sums.items())
    ]


def _against_target(rows: list[OverviewRow], base: str) -> None:
    with common.connection() as conn:
        targets = {name: float(share) / 100 for name, share in repo.list_targets(conn).items()}
    if not targets:
        return
    st.subheader(tr("Against the target"))
    values: dict[str, float] = {}
    for row in rows:
        values[row.type] = values.get(row.type, 0.0) + (row.value or 0.0)
    new_money = st.number_input(
        tr("New money to invest ({currency})", currency=base),
        min_value=0, value=0, step=1000, key="overview_new_money",
    )  # fmt: skip
    table = [
        {
            "type": row.name,
            "value": round(row.value),
            "share": row.share,
            "target": row.target,
            "difference": None if row.share is None else row.share - row.target,
            "to_target": round(row.to_target),
            "buy": round(row.buy) if new_money else None,
        }
        for row in allocation(values, targets, new_money)
    ]
    st.dataframe(
        table,
        column_config={
            "type": tr("Type"),
            "value": _money(tr("Value")),
            "share": st.column_config.NumberColumn(tr("Share"), format="percent"),
            "target": st.column_config.NumberColumn(
                tr("Target"), format="percent", help=tr("Set in Settings.")
            ),
            "difference": st.column_config.NumberColumn(
                tr("Difference"),
                format="percent",
                help=tr("Share minus target, in percentage points."),
            ),
            "to_target": _money(
                tr("To be on target"),
                tr(
                    "What to buy to reach the target share at today's value; negative means "
                    "there is that much too many."
                ),
            ),
            "buy": _money(
                tr("Buy now"),
                tr(
                    "How to split the new money: it goes to the types that would still be "
                    "below their target, in proportion to how far below. Nothing is sold."
                ),
            ),
        },
        hide_index=True,
        height="content",
    )


def _spread(loaded: common.Loaded, rows: list[OverviewRow], whole: float, compact: bool) -> None:
    """By currency, sector and country."""
    profiles = {
        loaded.data.instruments[i].ticker: profile for i, profile in loaded.profiles.items()
    }

    def label(field: str):
        def of(row: OverviewRow) -> str:
            profile = profiles.get(row.ticker)
            return (getattr(profile, field) if profile else None) or f"({row.type})"

        return of

    st.subheader(tr("Spread"))
    by_currency, by_sector, by_country = st.tabs(
        [tr("By currency"), tr("By sector"), tr("By country")]
    )
    for tab, field, note in (
        (by_currency, "currency", tr("The currency each instrument is quoted in.")),
        (by_sector, "sector", None),
        (by_country, "country", tr("Where each company is based.")),
    ):
        with tab:
            if note:
                st.caption(note)
            groups = _groups(rows, field, whole, None if field == "currency" else label(field))
            if compact:
                first = Column(_columns()[field], lambda r, f=field: [r[f]], numeric=False)
                _compact(groups, _compact_columns(first, instruments=False))
            else:
                st.dataframe(
                    _tinted(groups),
                    column_config=_columns(),
                    column_order=[field, *_TYPE_COLUMNS[1:]],
                    hide_index=True,
                    height=_full_height(len(groups)),
                )
    st.caption(
        tr(
            "Sector and country come from Yahoo for shares. Funds and coins have none of "
            "their own and are listed by type in brackets; you can set theirs in Settings."
        )
    )


def _lots(loaded: common.Loaded, include_inactive: bool) -> None:
    held = [
        lot
        for lot in lots(loaded.data, loaded.today, include_inactive=include_inactive)
        if not common.is_separate(lot.type)
    ]
    if not held:
        return
    with st.expander(tr("Purchases still held")):
        st.caption(
            tr(
                "What you hold, purchase by purchase, oldest first. Sales used up the oldest "
                "units, so these are what remains. The age is what a holding-period rule for "
                "tax would look at."
            )
        )
        staking = st.toggle(tr("Show staking rewards"), key="overview_lots_staking")
        rows = [
            {
                "bought": lot.date,
                "ticker": lot.ticker,
                "type": lot.type,
                "age": lot.age_days / 365.25,
                "quantity": lot.quantity,
                "cost": round(lot.cost),
                "value": None if lot.value is None else round(lot.value),
                "profit": None if lot.profit is None else round(lot.profit),
            }
            for lot in held
            if staking or not lot.staking
        ]
        st.dataframe(
            _tinted(rows, "profit"),
            column_config={
                "bought": tr("Bought"),
                "ticker": tr("Ticker"),
                "type": tr("Type"),
                "age": st.column_config.NumberColumn(tr("Age (years)"), format="%.1f"),
                "quantity": st.column_config.NumberColumn(tr("Quantity"), format="%.6g"),
                "cost": _money(tr("Cost")),
                "value": _money(tr("Value")),
                "profit": _money(tr("Profit")),
            },
            hide_index=True,
        )


def _table(rows: list[OverviewRow], columns: list[str], compact: list[Column] | None) -> None:
    """The instruments, as HTML with ``compact`` columns, else as a table of ``columns``."""
    whole = sum(row.value or 0.0 for row in rows)
    if compact:
        _compact([_with_share(asdict(row), whole) for row in rows], compact)
        return
    st.dataframe(
        _tinted([_with_share(_rounded(asdict(row)), whole) for row in rows]),
        column_config=_columns(),
        column_order=columns,
        hide_index=True,
        height=_full_height(len(rows)),
    )


def render() -> None:
    st.title(tr("Overview"))
    loaded = common.portfolio()
    base = loaded.data.base_currency
    left, right = st.columns([3, 2])
    include_inactive = left.toggle(tr("Include inactive instruments"), key="overview_inactive")
    compact = (
        right.radio(
            tr("View"),
            ["compact", "detailed"],
            format_func=lambda view: tr(_VIEWS[view]),
            horizontal=True,
            key="overview_view",
            label_visibility="collapsed",
            help=tr(
                "Compact: several numbers to a cell, to fit the page. Detailed: every number "
                "in its own column; a click on a heading sorts by it."
            ),
        )
        == "compact"
    )
    rows = overview(loaded.data, loaded.today, include_inactive=include_inactive)
    if not rows:
        st.info(tr("No transactions yet. Add instruments in Settings, then transactions."))
        return
    investments = [row for row in rows if not common.is_separate(row.type)]
    separate = [row for row in rows if common.is_separate(row.type)]

    if investments:
        _headline(investments, investments=True)
        st.caption(
            tr(
                "All amounts in {currency}. Sales use up the oldest units first. "
                "Net profit = unrealised + realised + dividends − fees.",
                currency=base,
            )
            + (
                " " + tr("{what} is not included here.", what=common.separate_label())
                if separate
                else ""
            )
        )

        whole = sum(row.value or 0.0 for row in investments)
        st.subheader(tr("By type"))
        by_type = _groups(investments, "type", whole)
        if compact:
            first = Column(tr("Type"), lambda r: [r["type"]], numeric=False)
            _compact(by_type, _compact_columns(first, instruments=False))
        else:
            st.dataframe(
                _tinted(by_type), column_config=_columns(), column_order=_TYPE_COLUMNS,
                hide_index=True,
                height=_full_height(len(by_type)),
            )  # fmt: skip
        _against_target(investments, base)
        _spread(loaded, investments, whole, compact)

        st.subheader(tr("Instruments"))
        instrument = Column(tr("Instrument"), _instrument_lines, numeric=False)
        _table(
            investments,
            list(_columns()),
            _compact_columns(instrument, instruments=True) if compact else None,
        )
        _sales(loaded, include_inactive)
        _lots(loaded, include_inactive)

    if separate:
        st.header(common.separate_label())
        _headline(separate, investments=False)
        if not investments:
            st.caption(tr("All amounts in {currency}.", currency=base))
        _table(separate, _SEPARATE_COLUMNS, _separate_columns() if compact else None)
