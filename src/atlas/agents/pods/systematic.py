"""The Systematic Factor pod (Stage 39, spec §8): the Stage 22 multi-factor alpha as views.

**Selection** (`select_book`, plan D2, R2-R4). From an alpha frame (`score` = the sector-neutral
composite z, `exp_return_ann`, `confidence`) and the pod's book, each side (long: the top of the
composite, short: the bottom) is chosen per group: the GICS sectors (names without a sector form
their own group, `UNKNOWN_SECTOR`), or the whole cross-section when `sector_balanced` is off.

1. A name is selectable on a side only if its expected return has that side's sign (non-zero)
   and its confidence is positive (R4: no edge, no view). Its rank on a side is its place in its
   group by score (best first; ties by ticker).
2. Quotas (`sector_quotas`): `n_long` (`n_short`) slots split over the groups in proportion to
   their scored names, largest remainder, at most half a group's names per side (the whole
   group when unbalanced). With `n_long = n_short` a sector carries as many longs as shorts.
3. Hold band (R3): a held name stays on its side while it is selectable there and its rank is at
   most `quota + ceil(hold_band x quota)` of its group. Kept names beyond the side's total are
   trimmed, the furthest past their quota first.
4. New names enter within their group's quota (rank <= quota) into the slots the kept names
   leave, best rank first across groups, up to the side's total.
5. Every held name not selected exits, with its reason (`ExitReason`). A held name may flip
   sides (a view on the other side), which is an entry, not an exit.

**Signal journal** (plan R1, D3). Nothing in the lake stores the composite's IC, so the pod
keeps its own: each decision records the cleaned component z-scores and the composite z
(`SignalJournal.record`). At a later decision `journal_ic_history` measures, point in time, the
Spearman IC of every recorded cross-section with its Stage 17 label, the compounded simple
return close(d) -> close(d + h) read through the view, for the entries whose label is known
(`offset(d, h) < day`, Stage 22 `known_ic`). `merge_ic` adds an optional seed history (a
research run's ICs) on the dates the journal lacks. A journal carries a fingerprint of the
alpha and factor settings; one made under other settings is refused, never mixed in.

Units: `exp_return_ann` is an annualised fraction (Stage 22 Grinold: the expected residual,
sector-relative return); scores are z-scores; confidence is in [0, 1].
"""

import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Any

import numpy as np
import pandas as pd

from atlas.agents.pods.base import PodBook
from atlas.core.calendar import TradingCalendar
from atlas.core.config import AtlasConfig, SystematicPodConfig
from atlas.core.errors import ConfigError
from atlas.core.pit import guard_not_label
from atlas.core.types.base import FrozenDict
from atlas.data.view import DataView
from atlas.quant.alpha.base import ALPHA_COLUMNS
from atlas.quant.alpha.calibration import ic_history
from atlas.quant.research.labels import compound_forward

UNKNOWN_SECTOR = "unknown"
"""The group of the names without a GICS sector."""

ALL_NAMES = "all"
"""The single group when `sector_balanced` is off."""


class ExitReason(StrEnum):
    """Why a held name is not selected."""

    NOT_SCORED = "not_scored"  # no alpha today (no data, too few names, not a member)
    NO_EDGE = "no_edge"  # its expected return is zero or on the other side, or no confidence
    OUT_OF_BAND = "out_of_band"  # ranked beyond quota + buffer of its group
    TRIMMED = "trimmed"  # inside the band, but the side holds more than its total


def sector_quotas(
    counts: Mapping[str, int], n: int, caps: Mapping[str, int] | None = None
) -> dict[str, int]:
    """`n` slots split over the groups of `counts` (group -> names) in proportion to their
    names, by largest remainder: floors first, then one slot each by largest fractional part
    (ties: more names, then the group's name), repeated while slots remain; a group never gets
    more than its cap (`caps`, default its count). The total is `min(n, sum of caps)`. Keys are
    returned sorted."""
    if isinstance(n, bool) or n < 0:
        raise ValueError(f"n must be a non-negative int, got {n!r}")
    if any(c < 0 for c in counts.values()):
        raise ValueError(f"every count must be >= 0, got {dict(counts)}")
    limit = dict(counts) if caps is None else dict(caps)
    if set(limit) != set(counts):
        raise ValueError(f"caps must name the same groups as counts: {sorted(limit)}")
    groups = sorted(counts)
    total = sum(counts.values())
    target = min(n, sum(min(limit[g], counts[g]) for g in groups))
    if total == 0 or target == 0:
        return dict.fromkeys(groups, 0)
    raw = {g: n * counts[g] / total for g in groups}
    out = {g: min(math.floor(raw[g]), limit[g], counts[g]) for g in groups}
    order = sorted(groups, key=lambda g: (-(raw[g] - math.floor(raw[g])), -counts[g], g))
    left = target - sum(out.values())
    while left > 0:
        for g in order:
            if left == 0:
                break
            if out[g] < min(limit[g], counts[g]):
                out[g] += 1
                left -= 1
    return out


@dataclass(frozen=True)
class Selection:
    """One decision's book of names: `longs` / `shorts` (sorted), the held names `kept` by the
    band, the names `entered` (new, or flipped from the other side), the held names `exited`
    (name -> `ExitReason`), and per group the `quotas` and the selected `counts`
    (`(long, short)` each)."""

    longs: tuple[str, ...]
    shorts: tuple[str, ...]
    kept: frozenset[str]
    entered: frozenset[str]
    exited: Mapping[str, ExitReason]
    quotas: Mapping[str, tuple[int, int]]
    counts: Mapping[str, tuple[int, int]]

    @property
    def traded(self) -> int:
        """Names traded: entries (flips included) plus exits."""
        return len(self.entered) + len(self.exited)


@dataclass(frozen=True)
class _Side:
    """One side's picks: the names, the held names kept, the held names trimmed."""

    names: tuple[str, ...]
    kept: frozenset[str]
    trimmed: frozenset[str]


def _group_of(sectors: pd.Series, symbols: pd.Index, balanced: bool) -> dict[str, str]:
    if not balanced:
        return dict.fromkeys(symbols, ALL_NAMES)
    out: dict[str, str] = {}
    for s in symbols:
        sector = sectors.get(s) if s in sectors.index else None
        if sector is None or (isinstance(sector, float) and math.isnan(sector)):
            out[s] = UNKNOWN_SECTOR
        else:
            out[s] = str(sector)
    return out


def _pick_side(
    alpha: pd.DataFrame,
    groups: Mapping[str, str],
    quotas: Mapping[str, int],
    held: frozenset[str],
    *,
    sign: int,
    total: int,
    hold_band: float,
) -> _Side:
    """One side (`sign` +1 long, -1 short) of the module docstring's steps 1-4."""
    score = alpha["score"].to_numpy(dtype="float64")
    exp = alpha["exp_return_ann"].to_numpy(dtype="float64")
    conf = alpha["confidence"].to_numpy(dtype="float64")
    symbols = list(alpha.index)
    eligible = {s for s, e, c in zip(symbols, exp, conf, strict=True) if sign * e > 0 and c > 0}
    key = dict(zip(symbols, score, strict=True))
    rank: dict[str, int] = {}
    members: dict[str, list[str]] = {}
    for s in symbols:
        members.setdefault(groups[s], []).append(s)
    for names in members.values():
        names.sort(key=lambda s: (-sign * key[s], s))
        for i, s in enumerate(names, start=1):
            rank[s] = i

    def band(g: str) -> int:
        return quotas[g] + math.ceil(hold_band * quotas[g])

    kept = [s for s in sorted(held) if s in eligible and rank[s] <= band(groups[s])]
    trimmed: list[str] = []
    if len(kept) > total:
        # Furthest past its quota first; then the weaker score, then the later ticker.
        order = sorted(
            kept, key=lambda s: (rank[s] - quotas[groups[s]], -sign * key[s], s), reverse=True
        )
        trimmed = order[: len(kept) - total]
        kept = [s for s in kept if s not in trimmed]
    per_group = {g: sum(1 for s in kept if groups[s] == g) for g in quotas}
    slots = {g: max(quotas[g] - per_group[g], 0) for g in quotas}
    candidates = sorted(
        (s for s in symbols if s in eligible and s not in kept and rank[s] <= quotas[groups[s]]),
        key=lambda s: (rank[s], -abs(key[s]), s),
    )
    capacity = total - len(kept)
    chosen = list(kept)
    for s in candidates:
        if capacity == 0:
            break
        g = groups[s]
        if slots[g] > 0:
            chosen.append(s)
            slots[g] -= 1
            capacity -= 1
    return _Side(names=tuple(sorted(chosen)), kept=frozenset(kept), trimmed=frozenset(trimmed))


def select_book(
    alpha: pd.DataFrame,
    sectors: pd.Series,
    book: PodBook,
    settings: SystematicPodConfig,
) -> Selection:
    """The pod's names for one decision (module docstring): `alpha` an alpha frame (index
    symbol; `score`, `exp_return_ann`, `confidence`), `sectors` symbol -> GICS sector (`None`
    when unknown), `book` the pod's current positions."""
    missing = [c for c in ALPHA_COLUMNS if c not in alpha.columns]
    if missing:
        raise ValueError(f"the alpha frame needs columns {ALPHA_COLUMNS}, missing {missing}")
    frame = alpha[list(ALPHA_COLUMNS)].astype("float64")
    frame = frame[np.isfinite(frame.to_numpy()).all(axis=1)].sort_index()
    groups = _group_of(sectors, frame.index, settings.sector_balanced)
    counts: dict[str, int] = {}
    for g in groups.values():
        counts[g] = counts.get(g, 0) + 1
    # At most half a sector's names per side; the whole group when unbalanced.
    half = settings.sector_balanced
    caps = {g: (c // 2 if half else c) for g, c in counts.items()}
    q_long = sector_quotas(counts, settings.n_long, caps)
    q_short = sector_quotas(counts, settings.n_short, caps)
    held_long = frozenset(s for s in book.held if book.side(s) > 0)
    held_short = frozenset(s for s in book.held if book.side(s) < 0)
    longs = _pick_side(
        frame,
        groups,
        q_long,
        held_long & set(frame.index),
        sign=1,
        total=settings.n_long,
        hold_band=settings.hold_band,
    )
    shorts = _pick_side(
        frame,
        groups,
        q_short,
        held_short & set(frame.index),
        sign=-1,
        total=settings.n_short,
        hold_band=settings.hold_band,
    )
    selected = set(longs.names) | set(shorts.names)
    kept = longs.kept | shorts.kept
    exp_of = dict(zip(frame.index, frame["exp_return_ann"].to_numpy(), strict=True))
    conf_of = dict(zip(frame.index, frame["confidence"].to_numpy(), strict=True))
    exited: dict[str, ExitReason] = {}
    for s in sorted(book.held - selected):
        if s not in frame.index:
            exited[s] = ExitReason.NOT_SCORED
        elif s in longs.trimmed or s in shorts.trimmed:
            exited[s] = ExitReason.TRIMMED
        else:
            side = book.side(s)
            if side * exp_of[s] > 0 and conf_of[s] > 0:
                exited[s] = ExitReason.OUT_OF_BAND
            else:
                exited[s] = ExitReason.NO_EDGE
    group_names = sorted(counts)
    per_group = {
        g: (
            sum(1 for s in longs.names if groups[s] == g),
            sum(1 for s in shorts.names if groups[s] == g),
        )
        for g in group_names
    }
    return Selection(
        longs=longs.names,
        shorts=shorts.names,
        kept=frozenset(kept),
        entered=frozenset(selected - kept),
        exited=FrozenDict(exited),
        quotas=FrozenDict({g: (q_long[g], q_short[g]) for g in group_names}),
        counts=FrozenDict(per_group),
    )


# --- the signal journal (R1, D3) -----------------------------------------------------------------


def journal_fingerprint(config: AtlasConfig) -> str:
    """A digest of the settings a recorded cross-section depends on: `quant.alpha.multifactor`
    (components, weights, horizon...) and `quant.factors` (winsorising, style factors)."""
    payload = {
        "multifactor": config.quant.alpha.multifactor.model_dump(mode="json"),
        "factors": config.quant.factors.model_dump(mode="json"),
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.blake2b(raw, digest_size=16).hexdigest()


def _clean_entry(frame: pd.DataFrame) -> pd.DataFrame:
    guard_not_label(frame, "journal entry")
    if not frame.index.is_unique:
        dupes = sorted(set(frame.index[frame.index.duplicated()]))
        raise ValueError(f"a journal entry names {dupes[:5]} twice")
    out = pd.DataFrame(frame.to_numpy(dtype="float64"), index=frame.index, columns=frame.columns)
    out.index = pd.Index([str(s) for s in out.index], name="symbol", dtype="object")
    out.columns = pd.Index([str(c) for c in out.columns], dtype="object")
    return out.sort_index()


@dataclass(frozen=True, eq=False)
class SignalJournal:
    """The pod's recorded cross-sections: `fingerprint` (`journal_fingerprint` of the settings
    they were made under) and `entries` (decision day -> frame, index symbol, one float column
    per component and `composite`). Immutable: `record` and `trim` return a new journal."""

    fingerprint: str
    entries: Mapping[date, pd.DataFrame] = field(default_factory=lambda: FrozenDict({}))

    def __post_init__(self) -> None:
        clean = {d: _clean_entry(f) for d, f in sorted(self.entries.items())}
        object.__setattr__(self, "entries", FrozenDict(clean))

    @classmethod
    def empty(cls, fingerprint: str) -> "SignalJournal":
        """A journal with no entry."""
        return cls(fingerprint)

    @property
    def days(self) -> tuple[date, ...]:
        """The recorded decision days, oldest first."""
        return tuple(self.entries)

    def record(self, day: date, frame: pd.DataFrame) -> "SignalJournal":
        """The journal with `frame` recorded for `day` (replacing that day's entry: recording
        a day twice is idempotent). A forward-return label raises `LookAheadError`."""
        return SignalJournal(self.fingerprint, {**self.entries, day: frame})

    def trim(self, day: date, *, window_months: int) -> "SignalJournal":
        """The journal without the entries `trailing_ic` can no longer use at `day` or later:
        those dated on or before `day` minus `window_months` months."""
        start = (pd.Timestamp(day) - pd.DateOffset(months=window_months)).date()
        return SignalJournal(self.fingerprint, {d: f for d, f in self.entries.items() if d > start})

    def require(self, fingerprint: str) -> None:
        """`ConfigError` unless the journal was made under the settings of `fingerprint`."""
        if fingerprint != self.fingerprint:
            raise ConfigError(
                f"the signal journal was recorded under other settings ({self.fingerprint}, "
                f"now {fingerprint}): start a new journal rather than mixing them"
            )

    def to_dict(self) -> dict[str, Any]:
        """Plain JSON values: `fingerprint` and `entries` (ISO day -> symbol -> column ->
        value, `None` for NaN)."""
        entries: dict[str, dict[str, dict[str, float | None]]] = {}
        for d, frame in self.entries.items():
            entries[d.isoformat()] = {
                str(sym): {
                    str(col): (None if math.isnan(v) else float(v))
                    for col, v in zip(frame.columns, row, strict=True)
                }
                for sym, row in zip(frame.index, frame.to_numpy(), strict=True)
            }
        return {"fingerprint": self.fingerprint, "entries": entries}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "SignalJournal":
        """The journal of `to_dict`."""
        entries = {}
        for day, rows in data["entries"].items():
            frame = pd.DataFrame.from_dict(rows, orient="index").astype("float64")
            entries[date.fromisoformat(day)] = frame
        return cls(str(data["fingerprint"]), entries)


def journal_ic_history(
    journal: SignalJournal, view: DataView, horizon: int, *, min_names: int
) -> pd.DataFrame:
    """The Spearman IC of each column of every journal entry whose `horizon`-session label is
    known at `view` (`offset(d, horizon) < view.day`) with that label (Stage 17
    `compound_forward` of the daily returns read through `view`): index `date` (ascending),
    one column per recorded column; NaN where fewer than `min_names` names have both. Empty
    when no entry's label is known."""
    calendar = TradingCalendar(config=view.config.calendar)
    known = [d for d in journal.days if calendar.offset(d, horizon) < view.day]
    columns = list(dict.fromkeys(c for f in journal.entries.values() for c in f.columns))
    if not known:
        return pd.DataFrame(
            columns=columns, index=pd.DatetimeIndex([], name="date"), dtype="float64"
        )
    symbols = sorted({s for d in known for s in journal.entries[d].index})
    lookback = len(calendar.sessions(known[0], view.day))
    daily = view.returns(symbols, lookback)
    daily = daily.loc[daily.index >= pd.Timestamp(known[0])]
    labels = compound_forward(daily, known, horizon)
    return ic_history(
        {d: journal.entries[d] for d in known}, labels, method="spearman", min_names=min_names
    )


def merge_ic(seed: pd.DataFrame | None, journal_ic: pd.DataFrame | None) -> pd.DataFrame | None:
    """The seed IC history with the journal's ICs added (the journal's row wins on a date
    both have): index `date` ascending, the union of the columns; `None` when both are empty.
    A forward-return label raises `LookAheadError`."""
    frames: list[pd.DataFrame | None] = []
    for frame in (seed, journal_ic):
        if frame is None or frame.empty:
            frames.append(None)
            continue
        guard_not_label(frame, "IC history")
        out = frame.astype("float64").copy()
        out.index = pd.DatetimeIndex(pd.to_datetime(out.index), name="date")
        frames.append(out)
    old, new = frames
    if old is None and new is None:
        return None
    if old is None:
        assert new is not None
        return new.sort_index()
    if new is None:
        return old.sort_index()
    merged = pd.concat([old.loc[~old.index.isin(new.index)], new])
    return merged.sort_index()


__all__ = [
    "ALL_NAMES",
    "UNKNOWN_SECTOR",
    "ExitReason",
    "Selection",
    "SignalJournal",
    "journal_fingerprint",
    "journal_ic_history",
    "merge_ic",
    "sector_quotas",
    "select_book",
]
