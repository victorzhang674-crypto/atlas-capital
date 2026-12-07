"""Phase 4 checkpoint probe: legacy news rows whose stored available_at precedes the vendor's updated_at (Codex A1)."""
import duckdb, sys
lake = sys.argv[1]
con = duckdb.connect()
q = f"read_parquet('{lake}/curated/news/**/*.parquet', hive_partitioning=true, union_by_name=true)"
print(con.sql(f"""
select provider,
       count(*) as rows,
       count(distinct article_id) as articles,
       sum(case when updated_at > available_at then 1 else 0 end) as updated_after_available,
       sum(case when updated_at > available_at + interval 1 hour then 1 else 0 end) as gt_1h,
       sum(case when updated_at > available_at + interval 1 day then 1 else 0 end) as gt_1d,
       min(published_at) as first_pub, max(published_at) as last_pub
from {q} group by provider order by provider
"""))
print(con.sql(f"""
select article_id, count(*) n from {q} group by article_id having count(*)>1 order by n desc limit 3
"""))
