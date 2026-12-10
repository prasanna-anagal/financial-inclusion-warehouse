"""Draw the star schema as an entity-relationship diagram (docs/schema_diagram.svg).

Two fact tables share five dimensions, which sit between them. Each line joins a foreign key
in a fact table to the primary key of a dimension, with a crow's foot on the "many" side.

Usage:
    python src/draw_schema.py --out docs/schema_diagram.svg
"""
import argparse
from html import escape

WIDTH = 1300
HEIGHT = 1290
ROW = 24
HEAD = 52

LINE = "#44546a"
FACT_COLOUR = "#173a63"
DIM_COLOUR = "#2f7d6d"

# (key tag, column, type)
FACT_LOAN_MONTH = [
    ("PK FK", "month_end_key", "INTEGER"), ("PK FK", "loan_id", "VARCHAR"), ("FK", "branch_key", "BIGINT"),
    ("FK", "product_key", "INTEGER"), ("FK", "segment_key", "BIGINT"), ("", "instalments_due", "INTEGER"),
    ("", "amount_due_inr", "DECIMAL"), ("", "amount_paid_inr", "DECIMAL"), ("", "days_past_due", "INTEGER"),
    ("", "outstanding_principal_inr", "DECIMAL"), ("", "status", "VARCHAR")]
FACT_PAYMENT = [
    ("PK", "payment_ref", "VARCHAR"), ("FK", "date_key", "INTEGER"), ("FK", "loan_id", "VARCHAR"),
    ("FK", "branch_key", "BIGINT"), ("FK", "product_key", "INTEGER"), ("FK", "segment_key", "BIGINT"),
    ("FK", "channel_key", "INTEGER"), ("", "source_system", "VARCHAR"), ("", "amount_inr", "DECIMAL")]

# Shared dimensions, top to bottom: (name, rows in the table, columns)
DIMENSIONS = [
    ("dim_date", "1,096 rows", [
        ("PK", "date_key", "INTEGER"), ("", "date", "DATE"), ("", "month_start", "DATE"), ("", "month_end", "DATE"),
        ("", "month_label", "VARCHAR"), ("", "fin_year", "VARCHAR"), ("", "fin_quarter", "BIGINT"),
        ("", "calendar_year", "BIGINT"), ("", "calendar_month", "BIGINT"), ("", "fin_year_start", "BIGINT"), ("", "is_month_end", "BOOLEAN")]),
    ("dim_loan", "50,000 rows", [
        ("PK", "loan_id", "VARCHAR"), ("", "borrower_id", "VARCHAR"), ("", "disbursement_date", "DATE"),
        ("", "cohort_month", "VARCHAR"), ("", "principal_inr", "DECIMAL"), ("", "instalment_count", "INTEGER"),
        ("", "branch_key", "BIGINT"), ("", "product_key", "INTEGER"), ("", "segment_key", "BIGINT")]),
    ("dim_branch", "16 rows", [
        ("PK", "branch_key", "BIGINT"), ("", "branch_code", "VARCHAR"), ("", "branch_name", "VARCHAR"), ("", "state", "VARCHAR")]),
    ("dim_product", "3 rows", [
        ("PK", "product_key", "INTEGER"), ("", "product_code", "VARCHAR"), ("", "product_name", "VARCHAR"),
        ("", "repayment_frequency", "VARCHAR"), ("", "interest_basis", "VARCHAR")]),
    ("dim_segment", "4 rows", [("PK", "segment_key", "BIGINT"), ("", "borrower_segment", "VARCHAR")]),
]
CHANNEL = [("PK", "channel_key", "INTEGER"), ("", "channel_code", "VARCHAR"), ("", "channel_name", "VARCHAR"), ("", "is_digital", "BOOLEAN")]

FACT_W = 330
DIM_W = 300
LEFT_X = 30
MID_X = 500
RIGHT_X = 940
FACT_Y = 440


def text(x, y, value, size=14, colour="#1c2430", extra=""):
    return f'<text x="{x}" y="{y}" font-size="{size}" fill="{colour}" {extra}>{escape(value)}</text>'


def height(columns):
    return HEAD + ROW * len(columns)


def table(x, y, w, name, subtitle, columns, colour):
    h = height(columns)
    s = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="#ffffff"/>'
    s += f'<rect x="{x}" y="{y}" width="{w}" height="{HEAD}" fill="{colour}"/>'
    s += text(x + 12, y + 23, name, 17, "#ffffff", 'font-weight="bold"')
    s += text(x + 12, y + 42, subtitle, 12.5, "#e3ebf5")
    for i, (tag, column, kind) in enumerate(columns):
        top = y + HEAD + i * ROW
        if tag:
            s += f'<rect x="{x}" y="{top}" width="{w}" height="{ROW}" fill="#eef3f9"/>'
        s += f'<line x1="{x}" y1="{top + ROW}" x2="{x + w}" y2="{top + ROW}" stroke="#d5dce6" stroke-width="1"/>'
        s += text(x + 10, top + 16.5, tag, 11, colour, 'font-weight="bold"')
        s += text(x + 58, top + 17, column, 14, extra='font-weight="bold"' if tag else "")
        s += text(x + w - 10, top + 17, kind, 11.5, "#6b7787", 'text-anchor="end"')
    s += f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="none" stroke="{colour}" stroke-width="1.6"/>'
    return s


def row_y(table_y, index):
    return table_y + HEAD + index * ROW + ROW / 2


def path(d):
    return f'<path d="{d}" fill="none" stroke="{LINE}" stroke-width="1.6"/>'


def connectors(sources, targets, fact_edge, dim_edge):
    """Right-angled lines from foreign key rows to primary key rows that never cross."""
    way = 1 if dim_edge > fact_edge else -1
    # Lines going up turn in order from the top; lines going down turn in order from the bottom.
    up = [i for i in range(len(sources)) if targets[i] <= sources[i]]
    down = [i for i in range(len(sources)) if targets[i] > sources[i]][::-1]
    turn = {}
    for group in (up, down):
        for rank, i in enumerate(group):
            turn[i] = fact_edge + way * (34 + rank * 19)
    s = ""
    for i, (y1, y2) in enumerate(zip(sources, targets)):
        s += path(f"M{fact_edge} {y1}H{turn[i]}V{y2}H{dim_edge}")
        # Crow's foot on the fact side (many), bar on the dimension side (one).
        s += path(f"M{fact_edge} {y1 - 7}L{fact_edge + way * 13} {y1}L{fact_edge} {y1 + 7}")
        s += path(f"M{dim_edge - way * 11} {y2 - 7}V{y2 + 7}")
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="docs/schema_diagram.svg")
    a = ap.parse_args()

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" width="{WIDTH}" height="{HEIGHT}" font-family="Arial, Helvetica, sans-serif">',
             f'<rect width="{WIDTH}" height="{HEIGHT}" fill="#ffffff"/>',
             text(LEFT_X, 40, "Star schema", 24, extra='font-weight="bold"'),
             text(LEFT_X, 64, "Two fact tables sharing the same dimensions", 14, "#56627a")]

    y = 30
    targets = []
    for name, rows, columns in DIMENSIONS:
        parts.append(table(MID_X, y, DIM_W, name, "Dimension, " + rows, columns, DIM_COLOUR))
        targets.append(row_y(y, 0))
        y += height(columns) + 26

    parts.append(table(LEFT_X, FACT_Y, FACT_W, "fact_loan_month", "Fact, 574,118 rows", FACT_LOAN_MONTH, FACT_COLOUR))
    parts.append(table(RIGHT_X, FACT_Y, FACT_W, "fact_repayment_txn", "Fact, 1,113,708 rows", FACT_PAYMENT, FACT_COLOUR))
    parts.append(connectors([row_y(FACT_Y, i) for i in range(5)], targets, LEFT_X + FACT_W, MID_X))
    parts.append(connectors([row_y(FACT_Y, i) for i in range(1, 6)], targets, RIGHT_X, MID_X + DIM_W))

    for x, fact, grain in ((LEFT_X, FACT_LOAN_MONTH, "one row per loan per month-end"),
                           (RIGHT_X, FACT_PAYMENT, "one row per accepted payment")):
        parts.append(text(x, FACT_Y - 14, "Grain: " + grain, 15, FACT_COLOUR, 'font-weight="bold"'))

    # The channel dimension belongs to payments only, so it sits under that fact table.
    channel_y = FACT_Y + height(FACT_PAYMENT) + 80
    parts.append(table(RIGHT_X, channel_y, FACT_W, "dim_channel", "Dimension, 3 rows", CHANNEL, DIM_COLOUR))
    cx, top = RIGHT_X + FACT_W / 2, FACT_Y + height(FACT_PAYMENT)
    parts.append(path(f"M{cx} {top}V{channel_y}"))
    parts.append(path(f"M{cx - 7} {top}L{cx} {top + 13}L{cx + 7} {top}"))
    parts.append(path(f"M{cx - 7} {channel_y - 11}H{cx + 7}"))
    parts.append(text(cx + 14, top + 44, "channel_key", 12.5, "#56627a"))

    ky = HEIGHT - 92
    parts.append(text(LEFT_X, ky, "PK  primary key", 13.5, "#3d4a5a"))
    parts.append(text(LEFT_X, ky + 24, "FK  foreign key", 13.5, "#3d4a5a"))
    parts.append(path(f"M{LEFT_X} {ky + 52}H{LEFT_X + 70}"))
    parts.append(path(f"M{LEFT_X} {ky + 45}L{LEFT_X + 13} {ky + 52}L{LEFT_X} {ky + 59}"))
    parts.append(path(f"M{LEFT_X + 59} {ky + 45}V{ky + 59}"))
    parts.append(text(LEFT_X + 82, ky + 57, "many to one", 13.5, "#3d4a5a"))

    parts.append("</svg>")
    with open(a.out, "w", encoding="utf-8") as f:
        f.write("\n".join(parts))
    print("wrote", a.out)


if __name__ == "__main__":
    main()
