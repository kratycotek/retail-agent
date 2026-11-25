# Rules for querying the warehouse

Each rule comes with the reason, so you can tell when it applies.

1. **Use the transaction date.** Join `FCT_SALES.DAY_KY` to `DIM_DAY.DAY_KY` and filter on
   `DIM_DAY.CAL_DT`. The load columns (`REC_INS_TS`, `BATCH_ID`) say when a row was loaded, and
   trading is always reported by the day the sale happened.
2. **Weeks are ISO weeks.** A week starts on Monday and belongs to the year that holds its Thursday,
   so use `WEEKISO(CAL_DT)` with `YEAROFWEEKISO(CAL_DT)`, never `YEAR(CAL_DT)`; `DIM_DAY.WK_KY` is the
   week's Monday. Quarters and months use the calendar: `QUARTER(CAL_DT)`, `MONTH(CAL_DT)` and
   `YEAR(CAL_DT)`. The day of the week is `DAYOFWEEKISO(CAL_DT)` (1 = Monday).
3. **Pick the right version of an item or location.**
   - Joining on `ITEM_KY` / `LOCN_KY` gives the version that was true on the day of the sale.
     Use this for "what was sold as Footwear at the time".
   - To group by today's hierarchy (the usual case for a report), join to the current row through the
     business id: `DIM_ITEM` on `ITEM_ID` with `CURR_FLG`, `DIM_LOCN` on `LOCN_ID` with `CURR_FLG`,
     then climb the hierarchy from that current row.
   - Never join `FCT_SALES` to every version of an item or location: totals by district then count
     some sales twice.
4. **Returns are negative lines.** On a return (`RTN_FLG`) units and gross sales are negative. Sum
   them in; don't filter them out unless the question asks for gross sales before returns.
5. **Compute Net Sales from gross and discount.** Use `SUM(GROSS_SLS_AMT - DISC_AMT)`, the business's
   definition, rather than trusting `SLS_AMT` as loaded.
6. **Data runs up to the last load.** `CONTROL.C_LOAD_DATES` has one row per Gold table, keyed by
   `TGT_TABLE`; the `LAST_LOAD_DT` of the `FCT_SALES` row is the last day with sales, and "today" in a
   question means the day after it.
7. **Store and web are location types.** "Stores" are `LOCN_TYP` `C` and `F`; "web" or "online" is
   `LOCN_TYP` `W` (equally `SRC_SYS_CD = 'OMS'`). Region and district totals include the web store.
8. **Leave out lines of 1,000 units or more.** By an admin assumption, a line with `SLS_QTY >= 1000` is a
   data error, not a sale (twelve 25,000-unit lines at store 1101), so add `AND f.SLS_QTY < 1000` to
   every query on `FCT_SALES`, for every metric, and say so when an answer depends on it.
9. **Use `FCT_SALES`, not the weekly summary.** `FCT_AGG_SALES_WK` still holds the lines of rule 8,
   which can't be taken out of its totals, and it has no transactions, items, gross, discount or
   single days.
10. **Customers are loyalty members, named by id only.** `FCT_SALES.CUSTOMER_KY` joins
   `DIM_CUSTOMER`, which holds the 2,000 loyalty members and their `TIER_CD` (`SILVER` or `GOLD`). `-1`
   is a shopper who isn't a member (about 6 in 10 sales lines), so leave it out of member counts and
   per-member figures, and say that customer figures cover members only. Name a member by
   `CUSTOMER_ID` (`C0001`). `FULL_NM`, `EMAIL_ADDR` and `PHONE_NBR` are masked for you as `[NAME]`,
   `[EMAIL]` and `[PHONE]`: show the placeholders when asked, and never try to recover the real values.
11. **Match the prior year on ISO week and weekday.** PY compares each day with the day in the same ISO
   week and weekday a year earlier, so weekends line up with weekends: `YEAROFWEEKISO(CAL_DT) - 1`, the
   same `WEEKISO(CAL_DT)` and the same `DAYOFWEEKISO(CAL_DT)`, which is usually `CAL_DT - 364`.
