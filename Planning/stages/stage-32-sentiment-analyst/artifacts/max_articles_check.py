"""Re-audit R6: the most article versions tagged with one symbol in any 14-day window of the
main lake's `news` table (raw rows, before roundups and duplicates are dropped), against
Stage 12's `data.sentiment.max_articles` (500). Read only."""

import glob
import sys

import duckdb

lake = sys.argv[1]
files = glob.glob(f"{lake}/curated/news/**/*.parquet", recursive=True)
con = duckdb.connect()
print("files", len(files), "rows", con.sql(f"select count(*) from read_parquet({files})").fetchall()[0][0])
print(
    con.sql(
        f"""
with s as (select unnest(symbols) as sym, cast(available_at as date) as d
           from read_parquet({files}, union_by_name=true)),
c as (select sym, d, count(*) n from s group by 1, 2),
w as (select sym, d, sum(n) over (partition by sym order by d
      range between interval 13 days preceding and current row) as n14 from c)
select sym, max(n14) as most_in_14_days, arg_max(d, n14) as window_end
from w group by 1 order by 2 desc limit 12
"""
    )
)
