# Warehouse schema

The Gold layer of the Northline retail warehouse, in the `GOLD` schema of the Snowflake database
`ORGANIZED`. Write Snowflake SQL and qualify every table with its schema, as in `GOLD.FCT_SALES`.
Sales run from 2024-01-01 to the last load (see `CONTROL.C_LOAD_DATES`). Read [rules.md](rules.md)
before writing SQL against it.

Every table also carries the load columns `SRC_SYS_CD`, `BATCH_ID`, `REC_INS_TS` and `REC_UPDT_TS`;
they say how a row was loaded, not anything about the sale. Keys end in `_KY` (surrogate) and
business ids in `_ID`; names end in `_NM`, codes in `_CD`, dates in `_DT` and flags in `_FLG`.

## GOLD.FCT_SALES
One row per transaction line: one item, at one location, on one day. About 7.6 million rows.

| Column | Meaning |
|---|---|
| `TXN_ID` | The basket. One transaction can have several lines |
| `TXN_LINE_NBR` | Line number within the transaction |
| `DAY_KY` | Joins `DIM_DAY.DAY_KY` (YYYYMMDD): the day of the sale |
| `ITEM_KY` | Joins `DIM_ITEM.ITEM_KY`: the item version on the day of the sale |
| `LOCN_KY` | Joins `DIM_LOCN.LOCN_KY`: the location version on the day of the sale |
| `CUSTOMER_KY` | Joins `DIM_CUSTOMER.CUSTOMER_KY`: the loyalty member; `-1` on unidentified shoppers |
| `WH_KY` | Joins `DIM_WH.WH_KY`: the warehouse that shipped a web order; `-1` on store sales |
| `RTN_FLG` | TRUE on a return line |
| `SLS_QTY` | Units sold; negative on a return |
| `UNIT_PRC_AMT` | Unit price |
| `GROSS_SLS_AMT` | Price × units, before discount; negative on a return |
| `DISC_AMT` | Discount on the line; zero on a return |
| `SLS_AMT` | Net sales: gross minus discount |
| `SRC_SYS_CD` | The till or channel the line came from: `XSTORE` or `NCR` (store tills), `OMS` (web orders) |

Amounts are in USD: the two Canadian stores' sales were converted at 1.42 CAD per USD.

## GOLD.FCT_AGG_SALES_WK
`FCT_SALES` summed by week, subclass and location: `WK_KY`, `SUBCLASS_KY`, `LOCN_KY`, `SLS_QTY`,
`SLS_AMT`. Faster for weekly, subclass-level or location-level totals; it has no transactions, items
or gross and discount.

## Calendar
- `GOLD.DIM_DAY`: one row per day. `DAY_KY` (YYYYMMDD), `CAL_DT` (the date), `WK_KY`, `MTH_KY`.
- `GOLD.DIM_WEEK`: `WK_KY` (the Monday that starts the week, as YYYYMMDD), `WK_START_DT`.
- `GOLD.DIM_MONTH`: `MTH_KY` (YYYYMM), `MTH_NBR` (1–12), `YR_KY`.
- `GOLD.DIM_YEAR`: `YR_KY` (the year).

There are no quarter, weekday or ISO-week columns: compute them from `CAL_DT` (see rules.md).

## Product hierarchy
Department → class → subclass → item. Each level joins its parent through the parent's `_KY`.
- `GOLD.DIM_DEPT`: `DEPT_KY`, `DEPT_ID`, `DEPT_NM` (for example `Footwear`, `Mens Apparel`), and
  above it `GROUP_NM` and `DIVISION_NM` (`Softlines`, `Hardlines`, `Consumables`, `Seasonal`).
- `GOLD.DIM_CLASS`: `CLASS_KY`, `CLASS_ID`, `CLASS_NM`, `DEPT_KY`.
- `GOLD.DIM_SUBCLASS`: `SUBCLASS_KY`, `SUBCLASS_ID`, `SUBCLASS_NM`, `CLASS_KY`.
- `GOLD.DIM_ITEM`: one row per item **version**. `ITEM_KY` (surrogate), `ITEM_ID` (the business
  item), `ITEM_NM`, `BRAND_NM`, `SIZE_NM`, `COLOUR_CD`, `UOM_CD`, `ITEM_STATUS_CD`, `SUBCLASS_KY`,
  `EFF_FROM_DT`, `EFF_TO_DT`, `CURR_FLG`. A new version starts when the brand or subclass changes.

Items the source couldn't place sit under the `Unknown` department, class and subclass (key `-1`).

## Location hierarchy
Chain → area → region → district → location. Each level joins its parent through the parent's `_KY`.
- `GOLD.DIM_CHAIN`: `CHAIN_KY`, `CHAIN_ID`, `CHAIN_NM` (one chain, Northline).
- `GOLD.DIM_AREA`: `AREA_KY`, `AREA_ID`, `AREA_NM`, `CHAIN_KY`.
- `GOLD.DIM_REGION`: `REGION_KY`, `REGION_ID`, `REGION_NM` (for example `Northeast`, `Pacific`,
  `Ontario`), `AREA_KY`.
- `GOLD.DIM_DISTRICT`: `DISTRICT_KY`, `DISTRICT_ID`, `DISTRICT_NM`, `REGION_KY`.
- `GOLD.DIM_LOCN`: one row per location **version**. `LOCN_KY` (surrogate), `LOCN_ID` (the store
  number, for example `1126`), `LOCN_NM` (`Northline Billings #1126`), `LOCN_TYP`, `DISTRICT_KY`,
  `CURRENCY_CD`, `COUNTRY_CD` (`US` or `CA`), `CITY_NM`, `COMP_FLG`, `OPEN_DT`, `CLOSE_DT`,
  `EFF_FROM_DT`, `EFF_TO_DT`, `CURR_FLG`. A new version starts when a store moves district or
  changes type.
  - `LOCN_TYP`: `C` company store, `F` franchise store, `W` the web store (`9901`, which sells
    every web order and belongs to a district like any other location).
  - `COMP_FLG`: TRUE for a comparable (like-for-like) location.

## GOLD.DIM_CUSTOMER
The loyalty members: `CUSTOMER_KY` (surrogate), `CUSTOMER_ID` (the business member id, as in
`C0001`), `FULL_NM`, `EMAIL_ADDR`, `PHONE_NBR`, `TIER_CD` (`SILVER` or `GOLD`). One row per member:
there are no versions, no `EFF_FROM_DT` or `CURR_FLG`. About 2,000 members, seeded synthetically
(`SRC_SYS_CD` is `SYNTH`; the `-1` row is `N/A`, `Not a member`).

Only identified shoppers are members: about 6 in 10 sales lines have no member, and their
`CUSTOMER_KY` is `-1` there. Customer analysis therefore covers identified lines only.

## GOLD.DIM_WH
The warehouses that ship web orders: `WH_KY`, `WH_ID`, `WH_NM`, `STATE_CD`, `COUNTRY_CD`. `-1` is the
`Unknown` member that store sales point to.

## CONTROL.C_LOAD_DATES
One row per Gold table: the last business date it is loaded to and when it was loaded.
Columns: `TGT_TABLE` (for example `FCT_SALES`), `LAST_LOAD_DT`, `LAST_BATCH_ID`, `REC_UPDT_TS`.
