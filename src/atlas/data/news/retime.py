"""Re-time legacy news rows to the vendor's update, and their sentiment scores with them.

Before the Codex audit (2026-12-03, finding A1) the first ingest of an article stamped it
`available_at = published_at` even when the vendor reported a later `updated_at`, while the stored
headline and summary are those of that later update. Such a row is visible before its text
existed. `ingest_news` now stamps a first fetch at `max(published_at, updated_at)`; this module
applies the same rule to the rows already stored (Phase 4 checkpoint, Tier 2 item 2):

    available_at := max(available_at, updated_at)        (a null `updated_at` changes nothing)

A later version of an article was stored at its own known-time, which is at or after its
`updated_at`, so only rows stamped before their update move. The versions of an article
(`article_id`, `published_at`) must keep their order with strictly increasing `available_at`;
otherwise `DataError` and nothing is written. Rows move to a later instant and never between
partitions (both tables are partitioned by the year of `published_at`).

`news_sentiment` is keyed by (`article_id`, `published_at`, `available_at`) and its scores are
looked up by (`article_id`, `available_at`) (`atlas.data.sentiment.aggregate`), so each score
moves with its news row. A score whose key matches no news row is kept as it is and counted.

Not exported from `atlas.data.news` on purpose: it imports the sentiment table, which itself
imports `atlas.data.news`.
"""

from dataclasses import dataclass
from typing import Final

import pandas as pd

from atlas.core.errors import DataError
from atlas.core.logging import get_logger
from atlas.core.storage import AVAILABLE_AT, Lake
from atlas.data.news.base import NEWS
from atlas.data.sentiment.lexicon import NEWS_SENTIMENT

_log = get_logger(__name__)

_VERSION_KEY: Final = ("article_id", "published_at")
MAPPING_COLUMNS: Final = ("article_id", "published_at", "old_available_at", AVAILABLE_AT)
"""Columns of the mapping `retime_news` returns: the key of each moved row before and after."""


@dataclass(frozen=True)
class RetimeReport:
    """What `retime_lake` found and moved: rows read and rows re-timed per table, and
    `sentiment_unmatched`, scores whose key matches no news row (left as they are)."""

    news_rows: int
    news_retimed: int
    sentiment_rows: int
    sentiment_retimed: int
    sentiment_unmatched: int


def retime_news(frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """`frame` (news rows) with `available_at := max(available_at, updated_at)`, and the mapping
    of the rows that moved (`MAPPING_COLUMNS`). The input is not modified; row order, the other
    columns and the dtypes are kept. `DataError` names an article whose versions would no
    longer be strictly increasing in `available_at` in their stored order."""
    out = frame.copy()
    old = out[AVAILABLE_AT]
    updated = out["updated_at"]
    later = updated.notna() & (updated > old)
    if not bool(later.any()):
        return out, _empty_mapping(frame)
    new = old.where(~later, updated).astype(old.dtype)
    _check_order(out[list(_VERSION_KEY)], old, new)
    out[AVAILABLE_AT] = new
    mapping = pd.DataFrame(
        {
            "article_id": out.loc[later, "article_id"],
            "published_at": out.loc[later, "published_at"],
            "old_available_at": old[later],
            AVAILABLE_AT: new[later],
        }
    ).reset_index(drop=True)
    return out, mapping


def retime_sentiment(scores: pd.DataFrame, mapping: pd.DataFrame) -> pd.DataFrame:
    """`scores` (`news_sentiment` rows) with every row whose key is an old key of `mapping`
    moved to the new `available_at`. `DataError` names an article whose moved score would land
    on a key already stored."""
    out = scores.copy()
    if mapping.empty or out.empty:
        return out
    moved = _moves(out, mapping)
    target = moved.notna()
    if not bool(target.any()):
        return out
    out[AVAILABLE_AT] = out[AVAILABLE_AT].where(~target, moved).astype(scores[AVAILABLE_AT].dtype)
    clash = out.duplicated(subset=[*_VERSION_KEY, AVAILABLE_AT], keep=False)
    if bool(clash.any()):
        ids = sorted(set(out.loc[clash, "article_id"]))
        raise DataError(f"news_sentiment: a re-timed score lands on a stored key: {ids[:5]}")
    return out


def retime_lake(lake: Lake) -> RetimeReport:
    """Re-time the stored `news` rows of `lake` and their `news_sentiment` scores (module
    docstring). Each table that changes is rewritten whole (`mode="overwrite"`: the key holds
    `available_at`, so an upsert would keep the old rows); the scores are written first, so a
    run stopped between the two writes can simply run again. A second run finds nothing to move
    and writes nothing. `DataError` without a `news` table, or for an order violation (nothing
    is written then)."""
    if not lake.has_table(NEWS.name):
        raise DataError("retime: the lake has no news table")
    news = lake.read_table(NEWS.name)
    retimed, mapping = retime_news(news)
    scores_read = 0
    scores_moved = 0
    unmatched = 0
    if lake.has_table(NEWS_SENTIMENT.name):
        scores = lake.read_table(NEWS_SENTIMENT.name)
        scores_read = len(scores)
        unmatched = _unmatched(scores, retimed, mapping)
        moved = retime_sentiment(scores, mapping)
        scores_moved = int((moved[AVAILABLE_AT] != scores[AVAILABLE_AT]).sum())
        if scores_moved:
            lake.write_table(NEWS_SENTIMENT.name, moved, mode="overwrite")
    if not mapping.empty:
        lake.write_table(NEWS.name, retimed, mode="overwrite")
    report = RetimeReport(
        news_rows=len(news),
        news_retimed=len(mapping),
        sentiment_rows=scores_read,
        sentiment_retimed=scores_moved,
        sentiment_unmatched=unmatched,
    )
    _log.info(
        "news.retime",
        news_rows=report.news_rows,
        news_retimed=report.news_retimed,
        sentiment_rows=report.sentiment_rows,
        sentiment_retimed=report.sentiment_retimed,
        sentiment_unmatched=report.sentiment_unmatched,
    )
    return report


def _empty_mapping(frame: pd.DataFrame) -> pd.DataFrame:
    stamp = frame[AVAILABLE_AT].dtype
    return pd.DataFrame(
        {
            "article_id": pd.Series([], dtype="object"),
            "published_at": pd.Series([], dtype=frame["published_at"].dtype),
            "old_available_at": pd.Series([], dtype=stamp),
            AVAILABLE_AT: pd.Series([], dtype=stamp),
        }
    )


def _check_order(keys: pd.DataFrame, old: pd.Series, new: pd.Series) -> None:
    """Every article's versions, sorted by their old stamp, must have strictly increasing new
    stamps (no reordering, no two versions on one instant)."""
    probe = keys.assign(_old=old, _new=new).sort_values([*_VERSION_KEY, "_old"], kind="stable")
    same = probe.duplicated(subset=list(_VERSION_KEY), keep="first")
    step = probe["_new"].diff()
    bad = same & ~(step > pd.Timedelta(0))
    if bool(bad.any()):
        ids = sorted(set(probe.loc[bad, "article_id"]))
        raise DataError(
            f"news: re-timing would reorder or merge versions of {len(ids)} article(s): {ids[:5]}"
        )


def _moves(scores: pd.DataFrame, mapping: pd.DataFrame) -> pd.Series:
    """The new `available_at` of each score row (NaT where the row does not move)."""
    left = scores[list(_VERSION_KEY)].assign(old_available_at=scores[AVAILABLE_AT])
    left["_row"] = range(len(left))
    joined = left.merge(
        mapping, on=[*_VERSION_KEY, "old_available_at"], how="left", validate="many_to_one"
    ).sort_values("_row")
    return pd.Series(joined[AVAILABLE_AT].to_numpy(), index=scores.index)


def _unmatched(scores: pd.DataFrame, news: pd.DataFrame, mapping: pd.DataFrame) -> int:
    """Scores whose key is neither a stored news key nor an old key of `mapping`."""
    cols = [*_VERSION_KEY, AVAILABLE_AT]
    known = pd.concat(
        [
            news[cols],
            mapping[[*_VERSION_KEY, "old_available_at"]].rename(
                columns={"old_available_at": AVAILABLE_AT}
            ),
        ],
        ignore_index=True,
    ).drop_duplicates()
    hit = scores[cols].merge(known, on=cols, how="left", indicator=True)
    return int((hit["_merge"] == "left_only").sum())
