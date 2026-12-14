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
research run's ICs) on the dates before the journal's first entry (audit A8: from then on the
journal covers the period, and a seed IC next to it would count the same returns twice). A
journal carries a fingerprint of the alpha and factor settings; one made under other settings
is refused, never mixed in.

**The pod** (`SystematicFactorPod`, plan D4). Each decision: the cleaned components of the
universe (Stage 22 `component_frame`), the IC history (`merge_ic` of the seed and the
journal's point-in-time ICs), the Stage 22 `MultiFactorModel` frame from them, `select_book`,
one view per selected name (`exp_return` = `exp_return_ann`, `confidence`, `horizon_days` =
the model horizon) and one exit per held name not selected; then the day's cross-section is
recorded in the journal (idempotent per day: the day's own entry has no known label, so it
never feeds its own draft, and a re-draft gives the same proposal and journal).

Units: `exp_return_ann` is an annualised fraction (Stage 22 Grinold: the expected residual,
sector-relative return); scores are z-scores; confidence is in [0, 1].
"""

import copy
import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from atlas.agents.pods.base import Pod, PodBook, PodContext, ProposalReport, proposal_id_for
from atlas.core.audit import AuditLog
from atlas.core.calendar import TradingCalendar
from atlas.core.config import AtlasConfig, PodConfig, SystematicPodConfig
from atlas.core.errors import ConfigError
from atlas.core.pit import guard_not_label
from atlas.core.types import PodProposal, View
from atlas.core.types.base import FrozenDict
from atlas.data.view import DataView
from atlas.quant.alpha.base import ALPHA_COLUMNS
from atlas.quant.alpha.calibration import ic_history, trailing_ic
from atlas.quant.alpha.multifactor import COMPOSITE, MultiFactorModel, combine, component_frame
from atlas.quant.factors import FactorStore
from atlas.quant.research.labels import compound_forward

if TYPE_CHECKING:
    from atlas.agents.pods.registry import PodFactory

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
    more than its cap (`caps` >= 0, default its count). The total is `min(n, sum of caps)`.
    Keys are returned sorted."""
    if isinstance(n, bool) or n < 0:
        raise ValueError(f"n must be a non-negative int, got {n!r}")
    if any(c < 0 for c in counts.values()):
        raise ValueError(f"every count must be >= 0, got {dict(counts)}")
    limit = dict(counts) if caps is None else dict(caps)
    if set(limit) != set(counts):
        raise ValueError(f"caps must name the same groups as counts: {sorted(limit)}")
    if any(c < 0 for c in limit.values()):
        raise ValueError(f"every cap must be >= 0, got {limit}")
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


def merge_ic(
    seed: pd.DataFrame | None,
    journal_ic: pd.DataFrame | None,
    *,
    journal_start: date | None = None,
) -> pd.DataFrame | None:
    """The seed IC history with the journal's ICs added: index `date` ascending, the union of
    the columns; `None` when both are empty. The seed is used only before `journal_start`
    (the journal's first recorded day, audit A8): from that day the journal covers the
    period, and a seed IC next to the journal's would count the same returns twice. Without
    a start the whole seed is used and the journal's row wins on a date both have. A
    forward-return label raises `LookAheadError`."""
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
    if old is not None and journal_start is not None:
        old = old.loc[old.index < pd.Timestamp(journal_start)]
        if old.empty:
            old = None
    if old is None and new is None:
        return None
    if old is None:
        assert new is not None
        return new.sort_index()
    if new is None:
        return old.sort_index()
    merged = pd.concat([old.loc[~old.index.isin(new.index)], new])
    return merged.sort_index()


# --- the pod (D4) ---------------------------------------------------------------------------------


def _seed_rows_used(seed: pd.DataFrame | None, journal_start: date | None) -> int:
    """How many seed rows `merge_ic` uses: those dated before the journal's start (all of
    them before the journal has any entry)."""
    if seed is None:
        return 0
    if journal_start is None:
        return len(seed)
    return int((pd.DatetimeIndex(pd.to_datetime(seed.index)) < pd.Timestamp(journal_start)).sum())


def _finite_or_none(value: float) -> float | None:
    return None if math.isnan(value) else float(value)


@dataclass(frozen=True)
class _IcStats:
    """The composite's trailing IC at one decision and what the model makes of it."""

    source: str  # "prior" (too few known ICs) or "history"
    used: float  # the Grinold IC (>= 0)
    reliability: float  # in [0, 1]
    mean: float  # NaN when too few known ICs
    t_stat: float
    n_obs: int


class SystematicFactorPod(Pod):
    """The Systematic Factor pod (module docstring; spec §8): deterministic, no LLM.

    `atlas`: the settings the pod scores with (`quant.alpha.multifactor`, `quant.factors`,
    `quant.research.min_names` for the journal's ICs); a view made under other alpha or
    factor settings is refused (`ConfigError`), so the journal never mixes settings (R10).
    `ic_seed` (optional): an IC history (index decision dates; columns components and/or
    `composite`, e.g. a Stage 22 research run's) used on the dates the journal lacks.
    `journal` (optional): a journal to continue (same settings). `factor_store` (optional):
    the factor cache `component_frame` may read style scores from."""

    def __init__(
        self,
        pod_id: str,
        config: PodConfig,
        *,
        atlas: AtlasConfig,
        ic_seed: pd.DataFrame | None = None,
        journal: SignalJournal | None = None,
        factor_store: FactorStore | None = None,
        **kwargs: Any,
    ) -> None:
        if config.systematic is None:
            raise ConfigError(f"pod {pod_id!r} needs a `systematic` section")
        model_universe = atlas.quant.alpha.multifactor.universe
        if config.universe != model_universe:
            raise ConfigError(
                f"pod {pod_id!r}: universe {config.universe!r} differs from the alpha model's "
                f"universe {model_universe!r} (quant.alpha.multifactor.universe)"
            )
        super().__init__(pod_id, config, **kwargs)
        self._settings = config.systematic
        self._atlas = atlas
        self._fingerprint = journal_fingerprint(atlas)
        self._ic_seed = ic_seed
        self._factor_store = factor_store
        if journal is not None:
            journal.require(self._fingerprint)
        self._journal = journal if journal is not None else SignalJournal.empty(self._fingerprint)
        self._diagnostics: Mapping[str, Any] = FrozenDict({})

    @property
    def settings(self) -> SystematicPodConfig:
        """The pod's selection rules."""
        return self._settings

    @property
    def journal(self) -> SignalJournal:
        """The signal journal (the recorded cross-sections)."""
        return self._journal

    @property
    def ic_seed(self) -> pd.DataFrame | None:
        """The seed IC history used on the dates the journal lacks (`None`: no seed)."""
        return self._ic_seed

    def set_journal(self, journal: SignalJournal) -> None:
        """Continue from `journal` (e.g. restored with `SignalJournal.from_dict`); one made
        under other settings raises `ConfigError`."""
        journal.require(self._fingerprint)
        self._journal = journal

    def diagnostics(self) -> Mapping[str, Any]:
        """The latest draft's signal statistics (the report's details; empty before one): a
        copy, so a reader cannot change the pod's."""
        return FrozenDict(copy.deepcopy(dict(self._diagnostics)))

    def _ic_stats(self, ic: pd.DataFrame | None, view: DataView) -> _IcStats:
        """The composite's trailing IC as `MultiFactorModel.predict_components` uses it."""
        cfg = self._atlas.quant.alpha.multifactor
        prior = _IcStats("prior", cfg.ic_prior, cfg.prior_confidence, math.nan, math.nan, 0)
        if ic is None:
            return prior
        trailing = trailing_ic(
            ic,
            view.day,
            cfg.horizon,
            window_months=cfg.ic_window_months,
            min_obs=cfg.ic_min_obs,
            calendar=TradingCalendar(config=view.config.calendar),
        )
        if COMPOSITE not in trailing.index:
            return prior
        row = trailing.to_dict("index")[COMPOSITE]
        mean, t, n = float(row["mean"]), float(row["t_stat"]), int(row["n_obs"])
        if math.isnan(mean):
            return _IcStats("prior", cfg.ic_prior, cfg.prior_confidence, mean, t, n)
        used = max(mean, 0.0)
        reliability = 0.0 if math.isnan(t) else min(max(t / cfg.t_full, 0.0), 1.0)
        if used == 0.0:
            reliability = 0.0
        return _IcStats("history", used, reliability, mean, t, n)

    def draft(self, ctx: PodContext) -> ProposalReport:
        """The pod's views and exits for `ctx.day` (module docstring); records the day's
        cross-section in the journal."""
        view, day = ctx.view, ctx.day
        if journal_fingerprint(view.config) != self._fingerprint:
            raise ConfigError(
                f"{self.pod_id}: the view's quant.alpha.multifactor / quant.factors settings "
                "differ from the pod's: build the pod with the settings it scores with"
            )
        book = self.book_on(day)
        cfg = self._atlas.quant.alpha.multifactor
        panel = component_frame(view, config=cfg, factor_store=self._factor_store)
        journal_ic = journal_ic_history(
            self._journal, view, cfg.horizon, min_names=self._atlas.quant.research.min_names
        )
        start = self._journal.days[0] if self._journal.days else None
        ic = merge_ic(self._ic_seed, journal_ic, journal_start=start)
        model = MultiFactorModel(config=cfg, ic_history=ic, factor_store=self._factor_store)
        frame = model.predict_components(view, panel)
        weights, weight_source = model.weights(view, cfg)
        stats = self._ic_stats(ic, view)
        selection = select_book(frame, panel.sectors, book, self._settings)
        exp = dict(zip(frame.index, frame["exp_return_ann"].to_numpy("float64"), strict=True))
        conf = dict(zip(frame.index, frame["confidence"].to_numpy("float64"), strict=True))
        views = tuple(
            View(
                ticker=s,
                exp_return=float(exp[s]),
                confidence=float(conf[s]),
                horizon_days=cfg.horizon,
            )
            for s in selection.longs + selection.shorts
        )
        exits = tuple(sorted(selection.exited))
        signal_on = stats.used > 0 and not frame.empty
        details = self._details(
            frame, panel.values.columns, weights, weight_source, stats, selection, signal_on
        )
        if not panel.values.empty:
            z = combine(
                panel.values,
                panel.sectors,
                weights,
                min_coverage=cfg.min_coverage,
                min_names=cfg.min_names,
            ).z
            entry = panel.values.assign(**{COMPOSITE: z})
            self._journal = self._journal.record(day, entry)
        self._journal = self._journal.trim(day, window_months=cfg.ic_window_months)
        details["journal_days"] = len(self._journal.days)
        details["seed_obs"] = _seed_rows_used(self._ic_seed, start)
        details["ic"]["journal_obs"] = int(
            journal_ic[COMPOSITE].notna().sum() if COMPOSITE in journal_ic.columns else 0
        )
        details["ic"]["seed_obs"] = details.pop("seed_obs")
        proposal = PodProposal(
            id=proposal_id_for(self.pod_id, day),
            pod=self.pod_id,
            as_of=day,
            views=views,
            exits=exits,
            rationale=self._rationale(selection, stats, len(frame), signal_on),
        )
        frozen = FrozenDict(details)
        self._diagnostics = frozen
        return ProposalReport(proposal=proposal, details=frozen)

    def _details(
        self,
        frame: pd.DataFrame,
        components: pd.Index,
        weights: Mapping[str, float],
        weight_source: str,
        stats: _IcStats,
        selection: Selection,
        signal_on: bool,
    ) -> dict[str, Any]:
        return {
            "signal": "on" if signal_on else "off",
            "scored": len(frame),
            "components": [str(c) for c in components],
            "horizon_days": self._atlas.quant.alpha.multifactor.horizon,
            "ic": {
                "source": stats.source,
                "used": float(stats.used),
                "reliability": float(stats.reliability),
                "mean": _finite_or_none(stats.mean),
                "t_stat": _finite_or_none(stats.t_stat),
                "n_obs": stats.n_obs,
            },
            "weights": {str(k): float(v) for k, v in sorted(weights.items())},
            "weight_source": weight_source,
            "quotas": {g: list(q) for g, q in selection.quotas.items()},
            "counts": {g: list(c) for g, c in selection.counts.items()},
            "longs": list(selection.longs),
            "shorts": list(selection.shorts),
            "kept": sorted(selection.kept),
            "entered": sorted(selection.entered),
            "exits": {s: r.value for s, r in sorted(selection.exited.items())},
            "traded": selection.traded,
        }

    @staticmethod
    def _rationale(selection: Selection, stats: _IcStats, scored: int, signal_on: bool) -> str:
        head = (
            f"Systematic factor: {len(selection.longs)} long, {len(selection.shorts)} short "
            f"of {scored} scored names"
        )
        ic = f"IC {stats.used:.4f} from the {stats.source}, reliability {stats.reliability:.2f}"
        if not signal_on:
            head = f"Systematic factor signal off ({scored} scored names): no view"
        return (
            f"{head}; {ic}; {len(selection.kept)} kept by the hold band, "
            f"{len(selection.entered)} entered, {len(selection.exited)} exits."
        )


def systematic_factory(
    *,
    ic_seed: pd.DataFrame | None = None,
    journal: SignalJournal | None = None,
    factor_store: FactorStore | None = None,
    audit: AuditLog | None = None,
) -> "PodFactory":
    """A `PodFactory` for the Systematic Factor pod (no gateway: the pod is deterministic),
    built with the whole `AtlasConfig` as its alpha and factor settings; `ic_seed`, `journal`,
    `factor_store` and `audit` are passed to `SystematicFactorPod`."""

    def build(pod_id: str, config: PodConfig, atlas: AtlasConfig) -> Pod:
        return SystematicFactorPod(
            pod_id,
            config,
            atlas=atlas,
            ic_seed=ic_seed,
            journal=journal,
            factor_store=factor_store,
            audit=audit,
        )

    return build


__all__ = [
    "ALL_NAMES",
    "UNKNOWN_SECTOR",
    "ExitReason",
    "Selection",
    "SignalJournal",
    "SystematicFactorPod",
    "journal_fingerprint",
    "journal_ic_history",
    "merge_ic",
    "sector_quotas",
    "select_book",
    "systematic_factory",
]
