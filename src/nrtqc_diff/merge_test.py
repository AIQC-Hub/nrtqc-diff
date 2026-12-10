"""
The merge test behind ctddump's interleaved passes settings.

ctddump's ``markpass`` marks a profile ``mixed`` by ``zigzag`` when, after
the sort by pressure, a variable alternates between two smooth passes on
different levels. Its three settings (``zigzag_min_offset`` a,
``zigzag_min_run`` m, ``zigzag_max_smoothness`` c) were chosen on merges
built from real profiles with a known answer. This module runs that test on
the current data, so the release holds it: real profiles stored in order,
left as they are and merged in the ways a merge happens, each run through
the zigzag test at each setting of :data:`MERGE_TEST_SETTINGS`.

The test is a port of nrtqc-diff's reference (A20), which ctddump 0.41
ported in turn (``src/passes.rs``, ``zigzag``): the same offsets, the same
resolution, the same runs. Nothing here reads more than the levels of a few
hundred profiles per product.
"""

from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import polars as pl

from nrtqc_diff.config import BuildConfig, DatasetSpec
from nrtqc_diff.reports import _label_columns as label_columns

#: The profiles a source is drawn from: stored in order (``pres_order``
#: ``monotonic``), not marked ``mixed`` or ``up`` by ctddump, with this many
#: levels in nrtqclib's output.
MERGE_TEST_ORDER: str = "monotonic"
MERGE_TEST_MIN_LEVELS: int = 40
MERGE_TEST_MAX_LEVELS: int = 2000

#: Sources drawn per product, and the seed of the draw.
MERGE_TEST_SAMPLE: int = 500
MERGE_TEST_SEED: int = 22

#: How far apart in value the two passes of a cast are (``passes_*``), in
#: the variable's unit, added to temperature and salinity alike.
MERGE_TEST_OFFSETS: List[float] = [0.02, 0.05, 0.1]

#: The windows of a nearby cast (``nearby_*``): the next profile of the same
#: platform taken after more than the first and at most the second number
#: of hours.
MERGE_TEST_NEARBY_HOURS: List[Tuple[float, float]] = [(0.0, 3.0), (3.0, 24.0)]

#: The settings tried, as (a, m, c). The chosen one, ctddump's default since
#: 0.41, is :data:`MERGE_TEST_CHOSEN`.
MERGE_TEST_SETTINGS: List[Tuple[float, int, float]] = [
    (0.01, 10, 0.5),
    (0.02, 8, 0.5),
    (0.02, 10, 0.5),
    (0.02, 10, 1.0),
    (0.02, 15, 0.5),
    (0.05, 10, 0.5),
]
MERGE_TEST_CHOSEN: Tuple[float, int, float] = (0.02, 10, 0.5)


def _offset_key(d: float) -> str:
    return f"passes_{d:g}".replace(".", "_")


def _nearby_key(lo: float, hi: float) -> str:
    return f"nearby_{hi:g}h" if lo == 0 else f"nearby_{lo:g}_{hi:g}h"


#: The kinds of merge, in their order, with what each is.
MERGE_TEST_KINDS: Dict[str, str] = {
    "single": "A real profile stored in order, left as it is. Any mark is "
    "wrong, or a real merge delivered sorted: an upper limit on wrong marks.",
    "denser": "The profile merged with a copy of itself half a level off "
    "(the median step), its values interpolated: a denser smooth profile. "
    "Must never be marked.",
    **{
        _offset_key(d): f"The same, with the copy {d:g} higher in temperature "
        "and salinity: two passes of one cast that far apart."
        for d in MERGE_TEST_OFFSETS
    },
    **{
        _nearby_key(lo, hi): (
            f"The profile sorted together with the next profile of its "
            f"platform taken within {hi:g} h"
            if lo == 0
            else f"The profile sorted together with the next profile of its "
            f"platform taken {lo:g} to {hi:g} h after it"
        )
        + ", both cut to the pressure range they share: two casts merged."
        for lo, hi in MERGE_TEST_NEARBY_HOURS
    },
}


def merge_test_rules() -> Dict[str, Any]:
    """The merge test's settings, for ``rules.passes.merge_test`` of meta.json."""
    return {
        "test": "zigzag",
        "pres_order": MERGE_TEST_ORDER,
        "min_levels": MERGE_TEST_MIN_LEVELS,
        "max_levels": MERGE_TEST_MAX_LEVELS,
        "sample": MERGE_TEST_SAMPLE,
        "seed": MERGE_TEST_SEED,
        "offsets": MERGE_TEST_OFFSETS,
        "nearby_hours": [list(w) for w in MERGE_TEST_NEARBY_HOURS],
        "settings": [
            {
                "zigzag_min_offset": a,
                "zigzag_min_run": m,
                "zigzag_max_smoothness": c,
            }
            for a, m, c in MERGE_TEST_SETTINGS
        ],
        "chosen": {
            "zigzag_min_offset": MERGE_TEST_CHOSEN[0],
            "zigzag_min_run": MERGE_TEST_CHOSEN[1],
            "zigzag_max_smoothness": MERGE_TEST_CHOSEN[2],
        },
        "kinds": MERGE_TEST_KINDS,
    }


# The zigzag test, on many profiles at once ---------------------------------


def _offset(x: np.ndarray, p: np.ndarray, pid: np.ndarray, lag: int) -> np.ndarray:
    """Each level's offset from the pressure interpolation ``lag`` away."""
    n = len(x)
    out = np.full(n, np.nan)
    if n < 2 * lag + 1:
        return out
    i = np.arange(lag, n - lag)
    ok = pid[i - lag] == pid[i + lag]
    p0, p1 = p[i - lag], p[i + lag]
    span = p1 - p0
    wide = np.abs(span) > 1e-9
    w = np.clip(np.where(wide, (p[i] - p0) / np.where(wide, span, 1.0), 0.5), 0.0, 1.0)
    v = x[i] - (x[i - lag] * (1 - w) + x[i + lag] * w)
    out[i[ok]] = v[ok]
    return out


def _half_step(x: np.ndarray, pid: np.ndarray) -> np.ndarray:
    """Half the change between a level's two neighbours, infinite at the ends."""
    h = np.full(len(x), np.inf)
    if len(x) >= 3:
        ok = np.r_[False, pid[2:] == pid[:-2], False]
        v = np.r_[np.inf, np.abs(x[2:] - x[:-2]) / 2, np.inf]
        h[ok] = v[ok]
    return h


def _resolution(x: np.ndarray, pid: np.ndarray, n: int) -> np.ndarray:
    """
    Per profile: the smallest step between its distinct values (rounded to
    1e-6), rounded to 4 decimals, at least 1e-4; 1e-4 with fewer than two.
    """
    res = np.full(n, np.inf)
    if len(x):
        u = np.unique(np.rec.fromarrays([pid, np.round(x, 6)]))
        same = u.f0[1:] == u.f0[:-1]
        np.minimum.at(res, u.f0[1:][same], np.diff(u.f1)[same])
    res = np.where(np.isfinite(res), np.round(res, 4), 1e-4)
    return np.maximum(res, 1e-4)


class Zigzag:
    """
    The zigzag test's settings-free part over many profiles of one
    variable: levels with a finite pressure and value, back to back, each
    profile in its order after the sort.
    """

    def __init__(self, x: np.ndarray, p: np.ndarray, pid: np.ndarray, n: int):
        self.pid = pid
        self.r = _offset(x, p, pid, 1)
        self.r2 = np.abs(_offset(x, p, pid, 2))
        self.ar = np.abs(np.nan_to_num(self.r))
        self.half = _half_step(x, pid)
        self.res = _resolution(x, pid, n)

    def marked(self, a: float, m: int, c: float) -> np.ndarray:
        """The profiles with a run of ``m`` or more and smoothness ``c`` or less."""
        ar, r, pid = self.ar, self.r, self.pid
        z = (ar >= np.maximum(a, 1.99 * self.res[pid]) - 1e-9) & (
            ar >= 0.25 * self.half
        )
        if not z.any():
            return np.array([], dtype=pid.dtype)
        cont = np.r_[
            False, z[1:] & z[:-1] & (pid[1:] == pid[:-1]) & (r[1:] * r[:-1] < 0)
        ]
        run = np.cumsum(z & ~cont)
        runs = (
            pl.DataFrame(
                {
                    "run": run[z],
                    "pid": pid[z],
                    "ar": ar[z],
                    "r2": self.r2[z],
                }
            )
            .group_by("run")
            .agg(
                pl.col("pid").first(),
                pl.len().alias("n"),
                pl.col("ar").median(),
                pl.col("r2").filter(pl.col("r2").is_not_nan()).median().alias("r2"),
            )
            .filter(
                (pl.col("n") >= m)
                & ((pl.col("r2") / pl.col("ar")) <= c).fill_null(False)
            )
        )
        return np.unique(runs["pid"].to_numpy())


# The merges ------------------------------------------------------------------


def _copy(p: np.ndarray, x: np.ndarray, q: np.ndarray, d: float) -> np.ndarray:
    """Values at the pressures ``q``, interpolated over the finite levels."""
    ok = np.isfinite(x)
    if ok.sum() < 2:
        return np.full(len(q), np.nan)
    return np.interp(q, p[ok], x[ok]) + d


def _sorted(parts: List[Dict[str, np.ndarray]]) -> Dict[str, np.ndarray]:
    joined = {k: np.concatenate([part[k] for part in parts]) for k in parts[0]}
    order = np.argsort(joined["pres"], kind="stable")
    return {k: v[order] for k, v in joined.items()}


def half_level_merge(
    profile: Dict[str, np.ndarray], variables: List[str], d: float
) -> Dict[str, np.ndarray]:
    """
    A profile merged with a copy of itself half a level off, the copy ``d``
    higher in every variable: ``denser`` with ``d`` 0, ``passes_*`` else.
    """
    p = profile["pres"]
    step = float(np.median(np.diff(p))) if len(p) > 1 else 1.0
    q = p + step / 2
    q = q[q <= p.max()]
    copy = {"pres": q, **{v: _copy(p, profile[v], q, d) for v in variables}}
    return _sorted([profile, copy])


def nearby_merge(
    first: Dict[str, np.ndarray], second: Dict[str, np.ndarray]
) -> Optional[Dict[str, np.ndarray]]:
    """Two profiles cut to the pressure range they share and sorted together."""
    lo = max(first["pres"].min(), second["pres"].min())
    hi = min(first["pres"].max(), second["pres"].max())
    if not hi > lo:
        return None
    parts = []
    for profile in (first, second):
        keep = (profile["pres"] >= lo) & (profile["pres"] <= hi)
        parts.append({k: v[keep] for k, v in profile.items()})
    return _sorted(parts)


# The table -------------------------------------------------------------------


def _sources(
    mine: pl.DataFrame,
) -> Tuple[pl.DataFrame, pl.DataFrame]:
    """
    The profiles drawn as sources, and for each kind of nearby merge the
    pairs of a source and the next eligible profile of its platform.
    """
    eligible = mine.filter(
        (pl.col("pres_order") == MERGE_TEST_ORDER)
        & (pl.col("cast_pass").is_null() | (pl.col("cast_pass") == "down"))
        & pl.col("n_obs").is_between(MERGE_TEST_MIN_LEVELS, MERGE_TEST_MAX_LEVELS)
    ).select(
        pl.col("platform_code").cast(pl.Utf8),
        pl.col("profile_no").cast(pl.Int64),
        *(["profile_timestamp"] if "profile_timestamp" in mine.columns else []),
    )
    eligible = eligible.sort("platform_code", "profile_no")
    rng = np.random.default_rng(MERGE_TEST_SEED)
    size = min(MERGE_TEST_SAMPLE, eligible.height)
    picked = np.sort(rng.choice(eligible.height, size=size, replace=False))
    sources = eligible[picked]
    if "profile_timestamp" not in eligible.columns or not sources.height:
        return sources, pl.DataFrame()
    following = (
        eligible.filter(pl.col("profile_timestamp").is_not_null())
        .sort("platform_code", "profile_timestamp", "profile_no")
        .with_columns(
            pl.col("profile_no").shift(-1).over("platform_code").alias("next_no"),
            (
                (
                    pl.col("profile_timestamp").shift(-1).over("platform_code")
                    - pl.col("profile_timestamp")
                ).dt.total_seconds()
                / 3600.0
            ).alias("hours"),
        )
        .filter(pl.col("hours") > 0)
    )
    pairs = sources.select("platform_code", "profile_no").join(
        following.select("platform_code", "profile_no", "next_no", "hours"),
        on=["platform_code", "profile_no"],
        how="inner",
    )
    return sources, pairs


def merge_test_table(
    raw: pl.LazyFrame,
    mine: pl.DataFrame,
    dataset: DatasetSpec,
    config: BuildConfig,
) -> pl.DataFrame:
    """
    ``passes_merge_test`` for one product: per setting of
    :data:`MERGE_TEST_SETTINGS` and kind of :data:`MERGE_TEST_KINDS`, the
    merges tried and those the zigzag test finds on temperature or
    salinity.

    :param raw: nrtqclib's output as written.
    :param mine: The product's profiles, with ``pres_order``, ``cast_pass``,
                 ``n_obs`` and ``profile_timestamp``.
    :param dataset: The dataset.
    :param config: The build configuration, for the variables.
    :return: One row per setting and kind; empty when no profile qualifies.
    """
    if "pres_order" not in mine.columns or "cast_pass" not in mine.columns:
        return pl.DataFrame()
    names = raw.collect_schema().names()
    variables = [
        v.name for v in config.variables if v.name != "pres" and v.name in names
    ]
    if "pres" not in names or not variables:
        return pl.DataFrame()
    sources, pairs = _sources(mine)
    if not sources.height:
        return pl.DataFrame()
    wanted = sources.select("platform_code", "profile_no")
    if pairs.height:
        wanted = pl.concat(
            [
                wanted,
                pairs.select("platform_code", pl.col("next_no").alias("profile_no")),
            ]
        ).unique()
    levels = (
        raw.with_columns(
            pl.col("platform_code").cast(pl.Utf8),
            pl.col("profile_no").cast(pl.Int64),
        )
        .join(wanted.lazy(), on=["platform_code", "profile_no"], how="semi")
        .select(
            "platform_code",
            "profile_no",
            "observation_no",
            *[pl.col(c).cast(pl.Float64).fill_nan(None) for c in ["pres", *variables]],
        )
        .filter(pl.col("pres").is_not_null())
        .collect(engine="streaming")
        .sort("platform_code", "profile_no", "observation_no")
    )
    profiles: Dict[Tuple[str, int], Dict[str, np.ndarray]] = {}
    for key, group in levels.group_by(
        ["platform_code", "profile_no"], maintain_order=True
    ):
        profiles[(str(key[0]), int(key[1]))] = {
            c: group[c].to_numpy().astype(np.float64) for c in ["pres", *variables]
        }

    merges: List[Tuple[str, Dict[str, np.ndarray]]] = []
    for row in sources.iter_rows(named=True):
        profile = profiles.get((row["platform_code"], row["profile_no"]))
        if profile is None or len(profile["pres"]) < 3:
            continue
        merges.append(("single", profile))
        merges.append(("denser", half_level_merge(profile, variables, 0.0)))
        for d in MERGE_TEST_OFFSETS:
            merges.append((_offset_key(d), half_level_merge(profile, variables, d)))
    for row in pairs.iter_rows(named=True):
        kind = next(
            (
                _nearby_key(lo, hi)
                for lo, hi in MERGE_TEST_NEARBY_HOURS
                if lo < row["hours"] <= hi
            ),
            None,
        )
        first = profiles.get((row["platform_code"], row["profile_no"]))
        second = profiles.get((row["platform_code"], row["next_no"]))
        if kind is None or first is None or second is None:
            continue
        merged = nearby_merge(first, second)
        if merged is not None and len(merged["pres"]) >= 3:
            merges.append((kind, merged))

    kinds = np.array([kind for kind, _ in merges])
    found = {s: np.zeros(len(merges), dtype=bool) for s in MERGE_TEST_SETTINGS}
    for variable in variables:
        xs, ps, ids = [], [], []
        for i, (_, merged) in enumerate(merges):
            ok = np.isfinite(merged[variable])
            xs.append(merged[variable][ok])
            ps.append(merged["pres"][ok])
            ids.append(np.full(ok.sum(), i, dtype=np.int64))
        if not merges:
            break
        zigzag = Zigzag(
            np.concatenate(xs), np.concatenate(ps), np.concatenate(ids), len(merges)
        )
        for setting in MERGE_TEST_SETTINGS:
            found[setting][zigzag.marked(*setting)] = True

    rows = []
    for a, m, c in MERGE_TEST_SETTINGS:
        for kind in MERGE_TEST_KINDS:
            tried = kinds == kind
            n_tried = int(tried.sum())
            n_found = int((found[(a, m, c)] & tried).sum())
            rows.append(
                {
                    "zigzag_min_offset": a,
                    "zigzag_min_run": m,
                    "zigzag_max_smoothness": c,
                    "chosen": (a, m, c) == MERGE_TEST_CHOSEN,
                    "kind": kind,
                    "n_tried": n_tried,
                    "n_found": n_found,
                    "share": n_found / n_tried if n_tried else None,
                }
            )
    return pl.DataFrame(
        rows,
        schema={
            "zigzag_min_offset": pl.Float64,
            "zigzag_min_run": pl.Int64,
            "zigzag_max_smoothness": pl.Float64,
            "chosen": pl.Boolean,
            "kind": pl.Utf8,
            "n_tried": pl.Int64,
            "n_found": pl.Int64,
            "share": pl.Float64,
        },
    ).select(label_columns(dataset) + [pl.all()])
