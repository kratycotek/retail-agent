# Metric definitions

The business's own definitions, from the Module 3 report requirements. Use these formulas exactly.
Each definition sits on one line.

## Base measures
- **Gross Sales**: sum of `GROSS_SLS_AMT`.
- **Discount**: sum of `DISC_AMT`.
- **Net Sales**: Gross Sales minus Discount.
- **Units**: sum of `SLS_QTY`.
- **Transactioncount**: count of distinct `TXN_ID`.
- **Active Locations**: count of distinct locations with non-zero Net Sales in the period.

## Derived measures
- **ABV** (Average Basket Value): Net Sales ÷ Transactioncount.
- **UPT** (Units per Transaction): Units ÷ Transactioncount.
- **ASP** (Average Selling Price): Net Sales ÷ Units.
- **Discount %**: Discount ÷ Gross Sales. A rise is usually bad news.
- **Sales per Location**: Net Sales ÷ Active Locations.
- **Running Total in Quarter**: cumulative sum from the first day of the quarter.
- **Contribution %**: a row's Net Sales ÷ Net Sales of all rows at the total level.

## Prior year
- **PY**: the same metric on the matching day a year earlier: the same ISO week and weekday, usually 364 days before, so 1 Jan 2026 compares with 2 Jan 2025.
- **YoY**: this year minus PY.
- **YoY %**: YoY ÷ PY.
- **Like for Like**: for a period still in progress, compare only the days that have happened this year.

## Item performance bands (Report 2)
- **Performance Band**: rank items by Net Sales over the period, highest first, and take a running share of total Net Sales. Band A is the first 80%, Band B the next 15%, Band C the last 5%, and Band D items with zero or negative Net Sales.
- **Band recalculation**: bands are recalculated for whatever is filtered, so an item can be Band A for the chain and Band C in one district.
- **Sales Mix %**: a band's Net Sales ÷ Net Sales of all bands in the same group.
- **Units Mix %**: the same as Sales Mix %, on Units.
- **Discount Penetration**: Net Sales on lines that carry a discount ÷ Net Sales.
