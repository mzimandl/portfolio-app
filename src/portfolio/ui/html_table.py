"""A compact table as HTML: a cell can hold several lines, the first one in bold.

`st.dataframe` turns line breaks into spaces, so the compact Overview is drawn with this
instead. No Streamlit here: the page passes the result to `st.html`.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from html import escape

# A line is a text, or a (label, value) pair drawn with the label left and the value right.
Line = str | tuple[str, str]


@dataclass(frozen=True)
class Column:
    label: str
    lines: Callable[[dict], Sequence[Line]]  # the cell's lines; the first is the main one
    help: str | None = None
    numeric: bool = True  # right-aligned
    # "main": the first line in bold, the others smaller; "plain": all alike; "small": all
    # smaller and closer together
    style: str = "main"


_STYLE = """
<style>
.pf-compact { overflow-x: auto; }
.pf-compact table { border-collapse: collapse; width: 100%; font-size: 0.9rem; }
.pf-compact th, .pf-compact td {
  padding: 0.3rem 0.4rem; vertical-align: top; line-height: 1.3;
  border-bottom: 1px solid rgba(128, 128, 128, 0.25);
}
.pf-compact th {
  font-weight: 400; opacity: 0.7; text-align: left; vertical-align: bottom;
  border-bottom: 1px solid rgba(128, 128, 128, 0.5);
}
.pf-compact th[title] { cursor: help; }
.pf-compact .num { text-align: right; }
.pf-compact td.num { font-variant-numeric: tabular-nums; }
.pf-compact .main { font-weight: 600; white-space: nowrap; }
.pf-compact .sub { font-size: 0.8em; opacity: 0.75; white-space: nowrap; }
.pf-compact .plain { white-space: nowrap; }
.pf-compact .small { font-size: 0.8em; line-height: 1.3; white-space: nowrap; }
.pf-compact .pair {
  display: flex; justify-content: space-between; align-items: baseline; gap: 0.6em;
}
.pf-compact .pair > span:first-child { font-size: 0.85em; opacity: 0.6; }
.pf-compact td.text .sub { white-space: normal; min-width: 8em; }
</style>
"""


def _line(line: Line, css: str) -> str:
    if isinstance(line, tuple):
        label, value = line
        return (
            f'<div class="{css} pair"><span>{escape(label)}</span>'
            f"<span>{escape(value)}</span></div>"
        )
    return f'<div class="{css}">{escape(line)}</div>'


def _cell(lines: Sequence[Line], style: str) -> str:
    def css(i: int) -> str:
        if style == "main":
            return "main" if i == 0 else "sub"
        return style

    return "".join(_line(line, css(i)) for i, line in enumerate(lines))


def html_table(
    rows: Sequence[dict], columns: Sequence[Column], row_style: Callable[[dict], str] | None = None
) -> str:
    """The rows as an HTML table; ``row_style`` gives each row's inline CSS (its tint)."""
    head = "".join(
        f'<th class="{"num" if c.numeric else ""}"'
        + (f' title="{escape(c.help)}"' if c.help else "")
        + f">{escape(c.label)}</th>"
        for c in columns
    )
    body = []
    for row in rows:
        style = row_style(row) if row_style else ""
        cells = "".join(
            f'<td class="{"num" if c.numeric else "text"}">{_cell(c.lines(row), c.style)}</td>'
            for c in columns
        )
        body.append(f'<tr style="{escape(style)}">{cells}</tr>' if style else f"<tr>{cells}</tr>")
    return (
        f'{_STYLE}<div class="pf-compact"><table><thead><tr>{head}</tr></thead>'
        f"<tbody>{''.join(body)}</tbody></table></div>"
    )
