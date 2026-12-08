"""Weight-comparison XLSX renderer.

Renders the shared weight-matrix result model as an XLSX workbook using the
same dates, ordering, units, and calculated values as the matrix report.
"""

from __future__ import annotations

from bovis.domain.weighing import WeightMatrixResult
from bovis.infrastructure.reporting.xlsx import build_workbook


def build_weight_comparison_workbook(result: WeightMatrixResult) -> bytes:
    """Render a weight matrix result as XLSX bytes with kg and kg/day units.

    The workbook mirrors the matrix report exactly: the same sorted dates, the
    same ordered cattle rows, per-interval GMD columns, average GMD, and total
    gain.
    """
    header: list[object] = ["Cattle ID", "Cattle Number"]
    for day in result.dates:
        header.append(f"Weight {day.isoformat()} (kg)")
    for _ in result.dates[:-1]:
        header.append("GMD interval (kg/day)")
    header.extend(["Average GMD (kg/day)", "Total Gain (kg)"])

    rows: list[list[object]] = [header]
    for row in result.rows:
        values: list[object] = [row.cattle_id, row.cattle_number]
        values.extend(row.weights)
        values.extend(row.interval_gmds)
        values.append(row.average_gmd)
        values.append(row.total_gain)
        rows.append(values)
    return build_workbook(sheet_name="Weight Comparison", rows=rows)


__all__ = ["build_weight_comparison_workbook"]
