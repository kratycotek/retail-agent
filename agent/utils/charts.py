"""Charts the reply asks for, checked against the rows they are drawn from."""

import re

from app.contract import Cell, Chart, Row

MAX_SERIES = 8
"""The categorical palette's slots; past them, colours would repeat."""
PERIOD = re.compile(r"\d{4}-\d{2}(-\d{2})?.*")


def fit_chart(chart: Chart, rows: list[Row]) -> Chart | None:
    """The chart as the rows can draw it, or None when they can't.

    1. Every column it names is in every row, there are two rows or more, and each y is a number.
    2. It has eight series at most, and `series` splits the rows of a single y.
    3. A pie has one y, no `series` and no negative slice.
    4. Dotted series and markers that name nothing in the rows are dropped rather than drawn wrong.
    """
    columns = [chart.x, *chart.y, *([chart.series] if chart.series else [])]
    if (
        len(rows) < 2
        or not chart.y
        or any(column not in row for column in columns for row in rows)
    ):
        return None
    if not all(isinstance(row[y], int | float) for y in chart.y for row in rows):
        return None
    names = _series_names(chart, rows)
    if len(names) > MAX_SERIES or (chart.series and len(chart.y) > 1):
        return None
    if chart.type == "pie" and (
        len(chart.y) > 1 or chart.series or _has_negative(chart.y[0], rows)
    ):
        return None
    xs = {str(row[chart.x]) for row in rows}
    return chart.model_copy(
        update={
            "dotted": [name for name in chart.dotted if name in names],
            "markers": [
                marker
                for marker in chart.markers
                if str(marker.x) in xs
                and (marker.series is None or marker.series in names)
            ],
        }
    )


def in_drawing_order(chart: Chart, rows: list[Row]) -> list[Row]:
    """Time runs left to right whatever order the query used; categories and pies keep its order."""
    if chart.type == "pie" or not _along_time(chart.x, rows):
        return rows
    return sorted(rows, key=lambda row: _time_position(row[chart.x]))


def _series_names(chart: Chart, rows: list[Row]) -> list[str]:
    if not chart.series:
        return chart.y
    return [str(value) for value in dict.fromkeys(row[chart.series] for row in rows)]


def _has_negative(column: str, rows: list[Row]) -> bool:
    return any(
        isinstance(row[column], int | float) and float(row[column] or 0) < 0
        for row in rows
    )


def _along_time(x: str, rows: list[Row]) -> bool:
    """Whether the x values are periods (month numbers, years, dates) rather than names."""
    return all(
        isinstance(row[x], int | float) or PERIOD.fullmatch(str(row[x])) for row in rows
    )


def _time_position(value: Cell) -> tuple[float, str]:
    return (float(value) if isinstance(value, int | float) else 0.0, str(value))
