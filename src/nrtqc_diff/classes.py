"""
Why the two sides disagree on a profile.

Every compared profile gets a class per side: why nrtqclib alone flags
levels of it (``nrtqclib_class``) and why the producer alone does
(``original_class``), null for a side that flags nothing on its own. Every
issue found is listed in ``profile_tags``, and ``nrtqclib_test`` names the
test behind most of nrtqclib's one-sided levels. No flag is changed: a
class explains a difference in the comparison, it does not remove it.

The classes, in the order the rules apply (the first that holds wins;
"one-sided levels" are the side's, counted per variable):

=====================  ====================================================
``broken_values``      the platform or profile is named in the
                       configuration, after looking at it
``other_variable``     most one-sided levels sit where the other variable
                       is flagged bad by both sides: the side carries that
                       flag over (nrtqclib's temperature to salinity) or
                       tests with the bad values (a producer's density test)
``merged_passes``      ctddump marks the profile as several passes; or,
                       unless it marks an upcast, nrtqclib's flags flip
                       from level to level, or ctddump's measures show both
                       two branches (not on values stored to 0.1) and
                       dense, irregular pressures (not on sparse levels);
                       ``merged_by`` says which
``upcast``             ctddump marks it as an upcast
``density_falls``      the water at the top is denser than at the bottom,
                       leaving out the levels both sides flag: upside down,
                       or broken values
``pressure_problem``   nrtqclib's pressure test is behind most of its
                       one-sided levels, or most sit at a level repeating
                       only the pressure of one above (ctddump's
                       ``obs_dup``)
``repeated_levels``    the same for nrtqclib's stuck value test and levels
                       copying one above
``regional_range``     nrtqclib only: its regional range test is behind
                       most of its one-sided levels
``out_of_range``       nrtqclib only: its global range test is
``whole_profile``      the side calls no level of the variable good, or
                       flags the time or the position
``coarse_resolution``  nrtqclib only: temperature or salinity stored to
                       0.1, with its density inversion, spike or gradient
                       test behind the levels
``sparse_levels``      nrtqclib only: levels 5 dbar or more apart, the same
                       tests behind them
``surface_or_bottom``  every one-sided level is above, or below, the
                       levels the side calls good
``small_inversions``   producer only: most one-sided levels sit on a density
                       inversion of at least ``small_min`` kg/m³ per dbar,
                       mostly too small for nrtqclib's, and at most
                       ``small_good_max`` of the levels both sides call
                       good do: the producer flags every inversion from
                       about 0.005 kg/m³ per dbar
``probably_bad``       producer only: every one-sided level is flagged 3
``near_threshold``     nrtqclib only: most one-sided levels fail within
                       the products' own margin (a density inversion up to
                       0.05 kg/m³, a spike or gradient up to twice
                       nrtqclib's threshold)
``at_gradient``        nrtqclib only: its density inversion test is behind
                       most one-sided levels, and most sit where
                       temperature or salinity changes steeply with
                       pressure (``steep_temp``, ``steep_psal``)
``below_threshold``    producer only: most one-sided levels come within
                       half of nrtqclib's spike or gradient threshold
``isolated``           a few one-sided levels: at most ``isolated_max``
                       per variable
``unexplained``        none of these
=====================  ====================================================

The thresholds, named here as the fields of
:class:`~nrtqc_diff.config.ClassRules`, are set in the configuration's
``classes`` section; the defaults were set against the profiles labelled by
eye. The measures are computed from whole profiles in slices of the input
(:func:`~nrtqc_diff.inversions.whole_profiles`), never over all of it, and
include those the density inversion reasons are decided on
(:data:`~nrtqc_diff.inversions.MEASURES`), so one pass serves both:
:func:`classify` gives that reason too.
"""

from dataclasses import asdict
from typing import Dict, List, Optional

import polars as pl

from nrtqc_diff.config import ClassesSpec, ClassRules, VariableSpec
from nrtqc_diff.flags import (
    AGREE_BAD,
    AGREE_GOOD,
    FLAG_GOOD,
    NRTQCLIB_ONLY,
    ORIGINAL_ONLY,
    computed_flag,
    is_one_of,
    original_flag,
    status_predicates,
    usable_flag,
)
from nrtqc_diff.inversions import (
    CENTRE_THRESHOLD,
    CHUNK_ROWS,
    COUNT_COLUMN,
    NRTQCLIB_THRESHOLD,
    _on_step,
    flagged_alone,
    good_input,
    reason,
    whole_profiles,
    with_sigma0,
)
from nrtqc_diff.linked import N_OBS_DUP_COPY_COLUMN, N_OBS_DUP_PRES_COLUMN
from nrtqc_diff.order import settled

PROFILE_KEYS: List[str] = ["platform_code", "profile_no"]

NRTQCLIB_CLASS_COLUMN: str = "nrtqclib_class"
ORIGINAL_CLASS_COLUMN: str = "original_class"
TAGS_COLUMN: str = "profile_tags"
TEST_COLUMN: str = "nrtqclib_test"
MERGED_BY_COLUMN: str = "merged_by"

#: The two sides, by the short name the measure columns carry, with the
#: agreement category of their one-sided levels.
SIDES: Dict[str, str] = {"nrtqclib": NRTQCLIB_ONLY, "original": ORIGINAL_ONLY}

#: The class column of each side.
CLASS_COLUMNS: Dict[str, str] = {
    "nrtqclib": NRTQCLIB_CLASS_COLUMN,
    "original": ORIGINAL_CLASS_COLUMN,
}

#: nrtqclib's tests, as its item columns name them: ``{variable}_qc_{test}``
#: or, for a test of the whole profile or of the pressure, ``qc_{test}``.
TESTS: List[str] = [
    "impossible_date",
    "impossible_location",
    "global_range",
    "regional_range",
    "pressure_increasing",
    "spike",
    "gradient",
    "digit_rollover",
    "stuck_value",
    "density_inversion",
    "temp_to_psal",
]

#: The tests whose failures coarse values and sparse levels explain.
SHAPE_TESTS: List[str] = ["density_inversion", "spike", "gradient"]

#: nrtqclib's spike and gradient thresholds in the ``test_nrt`` batch,
#: above and below :data:`DEEP_DBAR` (shallow, deep), from its
#: ``nrt_qc_config.yaml``. The analyses measure against the same ones.
SPIKE_THRESHOLDS: Dict[str, tuple] = {"temp": (6.0, 2.0), "psal": (0.9, 0.3)}
GRADIENT_THRESHOLDS: Dict[str, tuple] = {"temp": (9.0, 3.0), "psal": (1.5, 0.5)}
DEEP_DBAR: float = 500.0

#: The input's flags of the time and the position, and the values that
#: flag them.
TIME_FLAG: str = "time_qc"
POSITION_FLAG: str = "position_qc"
PROFILE_BAD_FLAGS: List[int] = [3, 4]

#: The input flag that means "probably bad".
PROBABLY_BAD_FLAG: int = 3

#: ctddump's per-level mark of a level repeating an earlier one, and its
#: kinds: ``copy`` repeats every value, ``pres`` the pressure only.
OBS_DUP_COLUMN: str = "obs_dup"

#: ctddump's measures of a profile (0.42 on), read as given.
CTDDUMP_MEASURES: List[str] = [
    "cast_pass",
    "pres_density_ratio",
    "pres_irregularity",
    "branches_temp_sep",
    "branches_temp_ratio",
    "branches_temp_switch",
    "branches_psal_sep",
    "branches_psal_ratio",
    "branches_psal_switch",
]

#: The classes, in the order the rules apply, in words for the site; and
#: the side each belongs to when only one.
CLASSES: Dict[str, str] = {
    "broken_values": "the values are broken (named after looking at them)",
    "other_variable": "the other variable is bad at these levels",
    "merged_passes": "several passes merged into one profile",
    "upcast": "an upcast",
    "density_falls": "the water at the top is denser than at the bottom",
    "pressure_problem": "repeated or decreasing pressures",
    "repeated_levels": "levels copying one above",
    "regional_range": "nrtqclib's regional range",
    "out_of_range": "values outside nrtqclib's global range",
    "whole_profile": "the whole profile, or its time or position",
    "coarse_resolution": "values stored to 0.1",
    "sparse_levels": "levels 5 dbar or more apart",
    "surface_or_bottom": "only above or below the levels called good",
    "small_inversions": "density inversions too small for nrtqclib's test",
    "probably_bad": "flagged probably bad (3)",
    "near_threshold": "failing within the products' own margin",
    "at_gradient": "density inversions where the water changes steeply",
    "below_threshold": "within reach of nrtqclib's spike or gradient test",
    "isolated": "a few isolated levels",
    "unexplained": "not explained by a rule",
}
#: The classes in a few words, for a list or a legend.
CLASS_NAMES: Dict[str, str] = {
    "broken_values": "Broken values",
    "other_variable": "Other variable bad",
    "merged_passes": "Merged passes",
    "upcast": "Upcast",
    "density_falls": "Density falls",
    "pressure_problem": "Pressure problem",
    "repeated_levels": "Repeated levels",
    "regional_range": "Regional range",
    "out_of_range": "Out of range",
    "whole_profile": "Whole profile",
    "coarse_resolution": "Stored to 0.1",
    "sparse_levels": "Sparse levels",
    "surface_or_bottom": "Surface or bottom",
    "small_inversions": "Small inversions",
    "probably_bad": "Probably bad",
    "near_threshold": "Near the threshold",
    "at_gradient": "At a steep gradient",
    "below_threshold": "Below the threshold",
    "isolated": "Isolated levels",
    "unexplained": "Unexplained",
}
ONE_SIDE: Dict[str, str] = {
    "regional_range": "nrtqclib",
    "out_of_range": "nrtqclib",
    "coarse_resolution": "nrtqclib",
    "sparse_levels": "nrtqclib",
    "near_threshold": "nrtqclib",
    "at_gradient": "nrtqclib",
    "small_inversions": "original",
    "probably_bad": "original",
    "below_threshold": "original",
}

#: The tags :data:`TAGS_COLUMN` can list, in this order, in words.
TAGS: Dict[str, str] = {
    "broken_values": CLASSES["broken_values"],
    "merged_passes": CLASSES["merged_passes"],
    "upcast": CLASSES["upcast"],
    "density_falls": CLASSES["density_falls"],
    "coarse_resolution": CLASSES["coarse_resolution"],
    "sparse_levels": CLASSES["sparse_levels"],
    "pressure_repeats": "levels repeating only the pressure of one above",
    "level_copies": "levels copying one above",
    "bad_value": "Missing values not declared as missing, set missing",
    "linked": "linked to others of the same cast",
}

#: What :data:`MERGED_BY_COLUMN` can name, in words.
EVIDENCE: Dict[str, str] = {
    "ctddump": "ctddump's mark",
    "branches": "two branches in the values",
    "dense": "dense, irregular pressures",
    "flags": "nrtqclib's flags flipping from level to level",
}


def _flag_bad(column: str) -> pl.Expr:
    return (pl.col(column).cast(pl.Int64, strict=False) > FLAG_GOOD).fill_null(False)


def test_column(test: str, variable: str, names: List[str]) -> Optional[str]:
    """
    The item column of nrtqclib's ``test`` for ``variable``: its own, or
    the profile's or pressure's, or None when the input has neither.
    """
    for name in (f"{variable}_qc_{test}", f"qc_{test}"):
        if name in names:
            return name
    return None


def read_columns(names: List[str], variables: List[VariableSpec]) -> List[pl.Expr]:
    """What :func:`profile_measures` reads, of the columns ``names`` holds."""
    wanted: List[pl.Expr] = [
        pl.col("observation_no").cast(pl.Int64),
        pl.col("pres").cast(pl.Float64, strict=False).fill_nan(None),
    ]
    seen = {"observation_no", "pres"}
    for variable in variables:
        if variable.name in seen:
            continue
        wanted.append(
            pl.col(variable.name).cast(pl.Float64, strict=False).fill_nan(None)
        )
        seen.add(variable.name)
        for name in (variable.flag, variable.nrt_flag) + tuple(
            filter(None, (test_column(t, variable.name, names) for t in TESTS))
        ):
            if name not in seen:
                wanted.append(pl.col(name))
                seen.add(name)
    for name in ["temp", "psal"]:
        if name in names and name not in seen:
            wanted.append(pl.col(name).cast(pl.Float64, strict=False).fill_nan(None))
            seen.add(name)
    for name in [TIME_FLAG, POSITION_FLAG, "is_dup"]:
        if name in names:
            wanted.append(pl.col(name))
    for name in [OBS_DUP_COLUMN, "bad_value", "cast_pass"]:
        if name in names:
            wanted.append(pl.col(name).cast(pl.Utf8))
    for name in CTDDUMP_MEASURES[1:]:
        if name in names:
            wanted.append(pl.col(name).cast(pl.Float64))
    return wanted


def _side_levels(variable: VariableSpec) -> Dict[str, Dict[str, pl.Expr]]:
    """Per side, whether a level is one-sided and whether the side calls it good."""
    predicates = status_predicates(variable)
    bad_existing = is_one_of(original_flag(variable), variable.bad_flag_values)
    computed = computed_flag(variable)
    return {
        "original": {
            "one": predicates[ORIGINAL_ONLY],
            "good": usable_flag(variable) & ~bad_existing,
        },
        "nrtqclib": {
            "one": predicates[NRTQCLIB_ONLY],
            "good": (computed.is_not_null() & (computed <= FLAG_GOOD)).fill_null(False),
        },
    }


def _ratio(value: pl.Expr, thresholds: Optional[tuple]) -> pl.Expr:
    if thresholds is None:
        return pl.lit(None, dtype=pl.Float64)
    shallow, deep = thresholds
    return value / pl.when(pl.col("pres") > DEEP_DBAR).then(deep).otherwise(shallow)


def _slope(name: str, k: int) -> pl.Expr:
    """
    The change of ``name`` per dbar across a level, from ``k`` levels above
    to ``k`` below in the same profile; null near either end, or where the
    pressure does not increase over the window.
    """
    x, p = pl.col(name), pl.col("pres")
    inside = pl.all_horizontal(
        [
            (pl.col(c) == pl.col(c).shift(k)) & (pl.col(c) == pl.col(c).shift(-k))
            for c in PROFILE_KEYS
        ]
    ).fill_null(False)
    span = p.shift(-k) - p.shift(k)
    return pl.when(inside & (span > 0)).then((x.shift(-k) - x.shift(k)).abs() / span)


def profile_measures(
    rows: pl.DataFrame,
    variables: List[VariableSpec],
    rules: Optional[ClassRules] = None,
) -> pl.DataFrame:
    """
    The measures the classes are decided on, one row per profile.

    ``rows`` holds whole profiles, read by :func:`read_columns`. Levels are
    compared in ``observation_no`` order, as nrtqclib compares them. Per
    side (``original``, ``nrtqclib``) and variable ``v``:

    - ``{side}_{v}_n``: one-sided levels; ``{side}_{v}_whole``: those in a
      profile where the side calls no level of ``v`` good;
      ``{side}_{v}_edge``: those above or below every level it calls good;
    - ``{side}_{v}_rep_pres``, ``{side}_{v}_rep_copy``: those ctddump marks
      as repeating a level above (pressure only, or every value);
    - ``{side}_{v}_other``: those where another variable is flagged bad by
      both sides;
    - ``nrtqclib_{v}_steep``: nrtqclib's, where temperature or salinity
      changes steeply (``rules.steep_temp``, ``rules.steep_psal``);
    - ``original_{v}_flag3``: those flagged :data:`PROBABLY_BAD_FLAG`;
    - ``nrtqclib_{v}_near``, ``original_{v}_below``: see the module;
    - ``original_{v}_small``: the producer's, on a density inversion of at
      least ``rules.small_min`` kg/m³ per dbar to the level above or below;
    - ``{v}_n_values``, ``{v}_flip_rate`` (how often nrtqclib's flag of
      ``v`` changes between consecutive levels), ``{v}_lag_ratio`` (the
      median change over two levels against that over one: about 2 on a
      smooth profile, 1 on noise, under 1 on two interleaved tracks);

    and ``test_{t}``: nrtqclib's one-sided levels its test ``t`` flags, over
    the variables; ``n_obs_dup_pres`` and ``n_obs_dup_copy``, every level
    ctddump marks as repeating one above, whatever the flags;
    ``n_agree_good``, the levels both sides call good for every variable,
    and ``n_agree_good_small``, those of them on such an
    inversion. Then ctddump's measures (:data:`CTDDUMP_MEASURES`), the
    time and position flagged by the input, ``n_bad_value``, ``is_dup``,
    and with temperature and salinity, the density inversion measures of
    :func:`nrtqc_diff.inversions.profile_measures` over the same levels;
    ``density_fall`` here leaves out the levels where either variable is
    flagged bad by both sides, so that a spike both flag does not make the
    top of a profile dense.

    :param rows: Whole profiles.
    :param variables: The compared variables.
    :param rules: The thresholds; the defaults when None.
    """
    rules = rules or ClassRules()
    names = rows.columns
    same = pl.all_horizontal(
        [(pl.col(k) == pl.col(k).shift(1)) for k in PROFILE_KEYS]
    ).fill_null(False)
    same_next = pl.all_horizontal(
        [(pl.col(k) == pl.col(k).shift(-1)) for k in PROFILE_KEYS]
    ).fill_null(False)
    frame = (
        rows.lazy()
        .sort(PROFILE_KEYS + ["observation_no"])
        .with_columns(same.alias("_sp"), same_next.alias("_sn"))
        .with_columns(
            (pl.col("_sp") & pl.col("_sp").shift(1).fill_null(False)).alias("_sp2")
        )
    )
    density = (
        "temp" in names and "psal" in names and any(v.name == "temp" for v in variables)
    )
    if density:
        sigma = pl.col("_sigma")
        frame = (
            frame.pipe(with_sigma0)
            .with_columns(
                pl.when(pl.col("_sp")).then(sigma.shift(1) - sigma).alias("_inv_up"),
                pl.when(pl.col("_sn")).then(sigma - sigma.shift(-1)).alias("_inv_dn"),
            )
            .with_columns(
                pl.max_horizontal("_inv_up", "_inv_dn").alias("_inv"),
                pl.when(pl.col("_sp"))
                .then(pl.col("pres") - pl.col("pres").shift(1))
                .alias("_step"),
                pl.when(pl.col("_sn"))
                .then(pl.col("pres").shift(-1) - pl.col("pres"))
                .alias("_step_dn"),
            )
            .with_columns(
                pl.max_horizontal(
                    pl.when(pl.col("_step") > 0).then(
                        pl.col("_inv_up") / pl.col("_step")
                    ),
                    pl.when(pl.col("_step_dn") > 0).then(
                        pl.col("_inv_dn") / pl.col("_step_dn")
                    ),
                ).alias("_inv_dbar")
            )
        )

    obs_dup = (
        pl.col(OBS_DUP_COLUMN).fill_null("") if OBS_DUP_COLUMN in names else pl.lit("")
    )
    both_bad = {v.name: status_predicates(v)[AGREE_BAD] for v in variables}
    steep = (
        (
            (_slope("temp", rules.steep_levels) >= rules.steep_temp)
            | (_slope("psal", rules.steep_levels) >= rules.steep_psal)
        ).fill_null(False)
        if density
        else pl.lit(False)
    )
    small = (
        (pl.col("_inv_dbar") >= rules.small_min).fill_null(False)
        if density
        else pl.lit(False)
    )
    agree_good = pl.all_horizontal(
        [status_predicates(v)[AGREE_GOOD] for v in variables]
    )
    level: List[pl.Expr] = [
        agree_good.alias("_agree_good"),
        (agree_good & small).alias("_agree_good_small"),
    ]
    aggs: List[pl.Expr] = [
        pl.len().cast(pl.Int32).alias("n_obs"),
        pl.col("_agree_good").sum().cast(pl.Int32).alias("n_agree_good"),
        pl.col("_agree_good_small").sum().cast(pl.Int32).alias("n_agree_good_small"),
    ]
    tests: Dict[str, List[str]] = {t: [] for t in TESTS}
    for variable in variables:
        v = variable.name
        x = pl.col(v)
        sides = _side_levels(variable)
        for side, parts in sides.items():
            one, good = parts["one"], parts["good"]
            low = pl.when(good).then(pl.col("pres")).min().over(PROFILE_KEYS)
            high = pl.when(good).then(pl.col("pres")).max().over(PROFILE_KEYS)
            prefix = f"_{side}_{v}"
            other = pl.any_horizontal(
                [both_bad[w] for w in both_bad if w != v] or [pl.lit(False)]
            )
            level += [
                one.alias(f"{prefix}_n"),
                (one & low.is_null()).alias(f"{prefix}_whole"),
                (
                    one
                    & low.is_not_null()
                    & ((pl.col("pres") < low) | (pl.col("pres") > high)).fill_null(
                        False
                    )
                ).alias(f"{prefix}_edge"),
                (one & (obs_dup == "pres")).alias(f"{prefix}_rep_pres"),
                (one & (obs_dup == "copy")).alias(f"{prefix}_rep_copy"),
                (one & other).alias(f"{prefix}_other"),
            ]
        one_n = sides["nrtqclib"]["one"]
        one_o = sides["original"]["one"]
        flagged: Dict[str, pl.Expr] = {}
        for t in TESTS:
            column = test_column(t, v, names)
            if column is None:
                continue
            flagged[t] = _flag_bad(column)
            level.append((one_n & flagged[t]).alias(f"_t_{t}_{v}"))
            tests[t].append(f"_t_{t}_{v}")

        prev = pl.when(pl.col("_sp")).then(x.shift(1))
        nxt = pl.when(pl.col("_sn")).then(x.shift(-1))
        spike = _ratio(
            (x - (prev + nxt) / 2).abs() - ((nxt - prev) / 2).abs(),
            SPIKE_THRESHOLDS.get(v),
        )
        gradient = _ratio((x - (prev + nxt) / 2).abs(), GRADIENT_THRESHOLDS.get(v))
        near = pl.lit(False)
        if "density_inversion" in flagged and density:
            near = near | (
                flagged["density_inversion"]
                & (pl.col("_inv") <= CENTRE_THRESHOLD).fill_null(False)
            )
        for t, ratio in (("spike", spike), ("gradient", gradient)):
            if t in flagged:
                near = near | (flagged[t] & (ratio <= rules.near_max).fill_null(False))
        below = ((spike >= rules.below_min) | (gradient >= rules.below_min)).fill_null(
            False
        )
        bad_n = (computed_flag(variable) > FLAG_GOOD).fill_null(False)
        level += [
            (one_n & near).alias(f"_nrtqclib_{v}_near"),
            (one_n & steep).alias(f"_nrtqclib_{v}_steep"),
            (one_o & below).alias(f"_original_{v}_below"),
            (one_o & small).alias(f"_original_{v}_small"),
            (
                one_o & (original_flag(variable) == PROBABLY_BAD_FLAG).fill_null(False)
            ).alias(f"_original_{v}_flag3"),
            (pl.col("_sp") & x.is_not_null() & (bad_n != bad_n.shift(1)))
            .fill_null(False)
            .alias(f"_{v}_flip"),
            pl.when(pl.col("_sp")).then((x - x.shift(1)).abs()).alias(f"_{v}_d1"),
            pl.when(pl.col("_sp2")).then((x - x.shift(2)).abs()).alias(f"_{v}_d2"),
        ]
        for side in SIDES:
            for kind in ("n", "whole", "edge", "rep_pres", "rep_copy", "other"):
                aggs.append(
                    pl.col(f"_{side}_{v}_{kind}")
                    .sum()
                    .cast(pl.Int32)
                    .alias(f"{side}_{v}_{kind}")
                )
        n_values = x.is_not_null().sum()
        aggs += [
            pl.col(f"_nrtqclib_{v}_near")
            .sum()
            .cast(pl.Int32)
            .alias(f"nrtqclib_{v}_near"),
            pl.col(f"_nrtqclib_{v}_steep")
            .sum()
            .cast(pl.Int32)
            .alias(f"nrtqclib_{v}_steep"),
            pl.col(f"_original_{v}_below")
            .sum()
            .cast(pl.Int32)
            .alias(f"original_{v}_below"),
            pl.col(f"_original_{v}_small")
            .sum()
            .cast(pl.Int32)
            .alias(f"original_{v}_small"),
            pl.col(f"_original_{v}_flag3")
            .sum()
            .cast(pl.Int32)
            .alias(f"original_{v}_flag3"),
            n_values.cast(pl.Int32).alias(f"{v}_n_values"),
            pl.when(n_values > 1)
            .then(pl.col(f"_{v}_flip").sum() / (n_values - 1))
            .cast(pl.Float64)
            .alias(f"{v}_flip_rate"),
            (pl.col(f"_{v}_d2").median() / pl.col(f"_{v}_d1").median())
            .fill_nan(None)
            .alias(f"{v}_lag_ratio"),
        ]
    for t, columns in tests.items():
        total = (
            pl.sum_horizontal([pl.col(c).sum() for c in columns])
            if columns
            else pl.lit(0)
        )
        aggs.append(total.cast(pl.Int32).alias(f"test_{t}"))

    for name in CTDDUMP_MEASURES:
        aggs.append(
            pl.col(name).first().alias(name)
            if name in names
            else pl.lit(
                None, dtype=pl.Utf8 if name == "cast_pass" else pl.Float64
            ).alias(name)
        )
    for name, alias in (
        (TIME_FLAG, "time_flagged"),
        (POSITION_FLAG, "position_flagged"),
    ):
        aggs.append(
            is_one_of(pl.col(name).cast(pl.Int64, strict=False), PROFILE_BAD_FLAGS)
            .any()
            .alias(alias)
            if name in names
            else pl.lit(False).alias(alias)
        )
    aggs.append(
        (pl.col("bad_value").fill_null("") != "")
        .sum()
        .cast(pl.Int32)
        .alias("n_bad_value")
        if "bad_value" in names
        else pl.lit(0, dtype=pl.Int32).alias("n_bad_value")
    )
    aggs.append(
        pl.col("is_dup").fill_null(False).any().alias("is_dup")
        if "is_dup" in names
        else pl.lit(False).alias("is_dup")
    )
    # Whatever the flags: the issues of a profile (nrtqc_diff.issues) count
    # every marked level, where the classes count only the one-sided ones.
    for kind, alias in (
        ("pres", N_OBS_DUP_PRES_COLUMN),
        ("copy", N_OBS_DUP_COPY_COLUMN),
    ):
        aggs.append((obs_dup == kind).sum().cast(pl.Int32).alias(alias))
    if density:
        temp = next(v for v in variables if v.name == "temp")
        level += [
            (pl.col("temp").is_not_null() & good_input(temp)).alias("_good"),
            (
                flagged_alone(temp)
                if "temp_qc_density_inversion" in names
                else pl.lit(False)
            ).alias("_flagged"),
            pl.when(~pl.any_horizontal(list(both_bad.values())))
            .then(pl.col("_sigma"))
            .alias("_sigma_kept"),
        ]
        inverted = pl.col("_inv_up") > NRTQCLIB_THRESHOLD
        aggs += [
            pl.col("_good").sum().cast(pl.Int32).alias("n_good"),
            pl.col("_flagged").sum().cast(pl.Int32).alias("n_flagged"),
            inverted.sum().cast(pl.Int32).alias(COUNT_COLUMN),
            pl.col("_inv_up").filter(inverted).median().alias("inversion_median"),
            (
                pl.col("_sigma_kept").drop_nulls().head(rules.fall_levels).mean()
                - pl.col("_sigma_kept").drop_nulls().tail(rules.fall_levels).mean()
            ).alias("density_fall"),
            pl.col("_step").median().alias("level_spacing"),
            _on_step(pl.col("temp")).alias("temp_on_step"),
            _on_step(pl.col("psal")).alias("psal_on_step"),
        ]
    return (
        frame.with_columns(level)
        .group_by(PROFILE_KEYS, maintain_order=True)
        .agg(aggs)
        .collect()
    )


def _sum(columns: List[str]) -> pl.Expr:
    if not columns:
        return pl.lit(0)
    return pl.sum_horizontal([pl.col(c).fill_null(0) for c in columns])


def _named(
    platforms: Optional[Dict[str, str]], profiles: Optional[Dict[str, str]]
) -> pl.Expr:
    """Whether the configuration names the profile or its platform."""
    profile_id = (
        pl.col("platform_code").cast(pl.Utf8)
        + pl.lit(":")
        + pl.col("profile_no").cast(pl.Utf8)
    )
    named = pl.lit(False)
    if profiles:
        named = named | profile_id.is_in(list(profiles))
    if platforms:
        named = named | pl.col("platform_code").cast(pl.Utf8).is_in(list(platforms))
    return named


def dominant_test() -> pl.Expr:
    """The test behind most of nrtqclib's one-sided levels, first in
    :data:`TESTS` on a tie; null when none is."""
    counts = [pl.col(f"test_{t}") for t in TESTS]
    top = pl.max_horizontal(counts)
    expression = pl.when(top.fill_null(0) == 0).then(pl.lit(None, dtype=pl.Utf8))
    for t in TESTS:
        expression = expression.when(pl.col(f"test_{t}") == top).then(pl.lit(t))
    return expression.otherwise(pl.lit(None, dtype=pl.Utf8))


def merged_evidence(rules: ClassRules) -> pl.Expr:
    """
    What shows a profile holds merged passes, joined by ``+``: ``ctddump``
    (its mark), ``branches`` and ``dense`` (its measures, by our
    thresholds), ``flags`` (nrtqclib's flag flipping); null when the
    profile is not taken as merged.

    It is taken as merged on ctddump's mark alone. Otherwise ctddump's mark
    of an upcast stands, and of our own signs, the flags suffice alone but
    the branches and the dense pressures only together: two branches on
    values stored to 0.1 are its steps, and pressures dense for the
    platform on sparse levels are only less sparse, so neither counts there.
    """
    branches = pl.lit(False)
    for v in ("temp", "psal"):
        branches = branches | (
            (pl.col(f"branches_{v}_sep") >= rules.branch_min_sep)
            & (pl.col(f"branches_{v}_ratio") <= rules.branch_max_ratio)
            & (pl.col(f"branches_{v}_switch") >= rules.branch_min_switch)
        ).fill_null(False)
    branches = branches & ~_coarse(rules)
    dense = (
        (pl.col("pres_density_ratio") >= rules.dense_min_ratio)
        & (pl.col("pres_irregularity") >= rules.dense_min_irregularity)
    ).fill_null(False) & ~_sparse(rules)
    flips = pl.lit(False)
    for v in ("temp", "psal"):
        values = pl.col(f"{v}_n_values")
        flips = flips | (
            (values >= rules.flip_min_levels)
            & (pl.col(f"nrtqclib_{v}_n") >= rules.flip_min_share * values)
            & (pl.col(f"{v}_flip_rate") >= rules.flip_min_rate)
        ).fill_null(False)
    mixed = (pl.col("cast_pass") == "mixed").fill_null(False)
    upcast = (pl.col("cast_pass") == "up").fill_null(False)
    merged = mixed | (~upcast & (flips | (branches & dense)))
    found = pl.concat_str(
        [
            pl.when(mixed).then(pl.lit("ctddump")),
            pl.when(branches).then(pl.lit("branches")),
            pl.when(dense).then(pl.lit("dense")),
            pl.when(flips).then(pl.lit("flags")),
        ],
        separator="+",
        ignore_nulls=True,
    )
    return pl.when(merged).then(found).alias(MERGED_BY_COLUMN)


def _coarse(rules: ClassRules) -> pl.Expr:
    return (
        (pl.col("temp_on_step") >= rules.coarse_min_share)
        | (pl.col("psal_on_step") >= rules.coarse_min_share)
    ).fill_null(False)


def _sparse(rules: ClassRules) -> pl.Expr:
    return (pl.col("level_spacing") >= rules.sparse_spacing).fill_null(False)


def side_class(
    side: str,
    variables: List[str],
    platforms: Optional[Dict[str, str]] = None,
    profiles: Optional[Dict[str, str]] = None,
    rules: Optional[ClassRules] = None,
) -> pl.Expr:
    """
    The class of one side (see the module docstring), over the frame of
    :func:`profile_measures` with :data:`MERGED_BY_COLUMN` and
    :data:`TEST_COLUMN`; null when the side flags no level on its own.

    :param side: ``nrtqclib`` or ``original``.
    :param variables: The variable names the measures were taken for.
    :param platforms: Platform codes named in the configuration.
    :param profiles: Profile ids (``platform:profile_no``) named for the
                     dataset.
    :param rules: The thresholds; the defaults when None.
    """
    rules = rules or ClassRules()
    most = rules.most

    def total(kind: str) -> pl.Expr:
        return _sum([f"{side}_{v}_{kind}" for v in variables])

    n = total("n")
    test = pl.col(TEST_COLUMN)
    mine = side == "nrtqclib"
    checks: List[tuple] = [
        ("broken_values", _named(platforms, profiles)),
        ("other_variable", total("other") >= most * n),
        ("merged_passes", pl.col(MERGED_BY_COLUMN).is_not_null()),
        ("upcast", pl.col("cast_pass") == "up"),
        ("density_falls", pl.col("density_fall") > rules.fall_min),
        (
            "pressure_problem",
            (test == "pressure_increasing" if mine else pl.lit(False))
            | (total("rep_pres") >= most * n),
        ),
        (
            "repeated_levels",
            (test == "stuck_value" if mine else pl.lit(False))
            | (total("rep_copy") >= most * n),
        ),
    ]
    if mine:
        checks += [
            ("regional_range", test == "regional_range"),
            ("out_of_range", test == "global_range"),
        ]
    checks += [
        (
            "whole_profile",
            (total("whole") == n)
            | (
                test.is_in(["impossible_date", "impossible_location"])
                if mine
                else pl.col("time_flagged") | pl.col("position_flagged")
            ),
        ),
    ]
    if mine:
        shaped = test.is_in(SHAPE_TESTS)
        checks += [
            (
                "coarse_resolution",
                shaped
                & _coarse(rules)
                & (pl.col("inversion_median") <= rules.coarse_max_inversion).fill_null(
                    True
                ),
            ),
            ("sparse_levels", shaped & _sparse(rules)),
            ("surface_or_bottom", total("edge") == n),
            ("near_threshold", total("near") >= most * n),
            (
                "at_gradient",
                (test == "density_inversion") & (total("steep") >= most * n),
            ),
        ]
    else:
        checks += [
            ("surface_or_bottom", total("edge") == n),
            (
                "small_inversions",
                (total("small") >= most * n)
                & (pl.col("n_agree_good") > 0)
                & (
                    pl.col("n_agree_good_small")
                    <= rules.small_good_max * pl.col("n_agree_good")
                ),
            ),
            ("probably_bad", total("flag3") == n),
            ("below_threshold", total("below") >= most * n),
        ]
    per_variable = [pl.col(f"{side}_{v}_n").fill_null(0) for v in variables]
    checks.append(("isolated", pl.max_horizontal(per_variable) <= rules.isolated_max))

    expression = pl.when(n == 0).then(pl.lit(None, dtype=pl.Utf8))
    for key, condition in checks:
        expression = expression.when(condition.fill_null(False)).then(pl.lit(key))
    return expression.otherwise(pl.lit("unexplained")).alias(CLASS_COLUMNS[side])


def profile_tags(
    platforms: Optional[Dict[str, str]] = None,
    profiles: Optional[Dict[str, str]] = None,
    rules: Optional[ClassRules] = None,
) -> pl.Expr:
    """Every issue found on the profile, :data:`TAGS` joined by ``+``."""
    rules = rules or ClassRules()
    found = {
        "broken_values": _named(platforms, profiles),
        "merged_passes": pl.col(MERGED_BY_COLUMN).is_not_null(),
        "upcast": pl.col("cast_pass") == "up",
        "density_falls": pl.col("density_fall") > rules.fall_min,
        "coarse_resolution": _coarse(rules),
        "sparse_levels": _sparse(rules),
        "pressure_repeats": (pl.col("test_pressure_increasing") > 0)
        | (pl.col("_rep_pres") > 0),
        "level_copies": pl.col("_rep_copy") > 0,
        "bad_value": pl.col("n_bad_value") > 0,
        "linked": pl.col("is_dup"),
    }
    tags = pl.concat_str(
        [pl.when(found[t].fill_null(False)).then(pl.lit(t)) for t in TAGS],
        separator="+",
        ignore_nulls=True,
    )
    return pl.when(tags != "").then(tags).alias(TAGS_COLUMN)


def classify(
    measures: pl.DataFrame,
    variables: List[str],
    platforms: Optional[Dict[str, str]] = None,
    profiles: Optional[Dict[str, str]] = None,
    rules: Optional[ClassRules] = None,
) -> pl.DataFrame:
    """
    ``measures`` with :data:`MERGED_BY_COLUMN`, :data:`TEST_COLUMN`, both
    class columns, :data:`TAGS_COLUMN`, and the density inversion reason
    (:data:`~nrtqc_diff.inversions.REASON_COLUMN`, from
    :func:`~nrtqc_diff.inversions.reason`) of every profile nrtqclib alone
    flags a level of for density inversion. That reason belongs only to a
    profile at sea that ctddump does not mark as merged passes or an upcast,
    which the caller knows and keeps to.

    :param measures: :func:`profile_measures`' rows.
    :param variables: The variable names the measures were taken for.
    :param platforms: See :func:`side_class`.
    :param profiles: See :func:`side_class`.
    :param rules: The thresholds; the defaults when None.
    """
    rules = rules or ClassRules()
    for name, dtype in (
        ("n_good", pl.Int32),
        ("n_agree_good", pl.Int32),
        ("n_agree_good_small", pl.Int32),
        ("n_flagged", pl.Int32),
        (COUNT_COLUMN, pl.Int32),
        ("density_fall", pl.Float64),
        ("inversion_median", pl.Float64),
        ("level_spacing", pl.Float64),
        ("temp_on_step", pl.Float64),
        ("psal_on_step", pl.Float64),
    ):
        if name not in measures.columns:
            measures = measures.with_columns(pl.lit(None, dtype=dtype).alias(name))
    for v in ("temp", "psal"):
        for kind, dtype in (
            ("n_values", pl.Int32),
            ("flip_rate", pl.Float64),
        ):
            if f"{v}_{kind}" not in measures.columns:
                measures = measures.with_columns(
                    pl.lit(None, dtype=dtype).alias(f"{v}_{kind}")
                )
        if f"nrtqclib_{v}_n" not in measures.columns:
            measures = measures.with_columns(
                pl.lit(None, dtype=pl.Int32).alias(f"nrtqclib_{v}_n")
            )
        if f"original_{v}_small" not in measures.columns:
            measures = measures.with_columns(
                pl.lit(0, dtype=pl.Int32).alias(f"original_{v}_small")
            )
    repeats = {
        "_rep_pres": _sum([f"{s}_{v}_rep_pres" for s in SIDES for v in variables]),
        "_rep_copy": _sum([f"{s}_{v}_rep_copy" for s in SIDES for v in variables]),
    }
    return (
        measures.with_columns(
            merged_evidence(rules),
            dominant_test().alias(TEST_COLUMN),
            *[e.alias(k) for k, e in repeats.items()],
        )
        .with_columns(
            side_class("nrtqclib", variables, platforms, profiles, rules),
            side_class("original", variables, platforms, profiles, rules),
            profile_tags(platforms, profiles, rules),
            reason(platforms, profiles, rules),
        )
        .drop(list(repeats))
    )


def profile_classes(
    scan: pl.LazyFrame,
    candidates: pl.DataFrame,
    variables: List[VariableSpec],
    platforms: Optional[Dict[str, str]] = None,
    profiles: Optional[Dict[str, str]] = None,
    rules: Optional[ClassRules] = None,
    chunk_rows: int = CHUNK_ROWS,
) -> pl.DataFrame:
    """
    The measures and classes of every candidate profile (:func:`classify`).

    :param scan: The NRT QC output, as nrtqclib wrote it.
    :param candidates: The keys of the profiles to classify: the compared
                       ones the trimming rule keeps.
    :param variables: The compared variables.
    :param platforms: See :func:`side_class`.
    :param profiles: See :func:`side_class`.
    :param rules: The thresholds; the defaults when None.
    :param chunk_rows: Rows per read.
    :return: One row per candidate with a level, keys as text and
             ``Int64``; empty when there is none.
    """
    names = scan.collect_schema().names()
    columns = read_columns(names, variables)
    parts = [
        profile_measures(part, variables, rules)
        for part in whole_profiles(scan, columns, candidates, variables, chunk_rows)
    ]
    if not parts:
        return pl.DataFrame()
    return classify(
        pl.concat(parts, how="diagonal_relaxed"),
        [v.name for v in variables],
        platforms,
        profiles,
        rules,
    )


#: The columns ``profiles.parquet`` carries the classes in, in this order.
PUBLISHED_COLUMNS: List[str] = [
    NRTQCLIB_CLASS_COLUMN,
    ORIGINAL_CLASS_COLUMN,
    TEST_COLUMN,
    MERGED_BY_COLUMN,
    TAGS_COLUMN,
]

#: The labels of ``config/profile_labels.tsv``, in words: the profiles
#: looked at by eye while the merged passes ctddump misses were sought.
LABELS: Dict[str, str] = {
    "M": "merged passes, clear",
    "M?": "likely merged",
    "U": "unclear",
    "G": "single cast, inversions at sharp gradients or in fine structure",
    "N": "single cast, noisy",
    "R": "temperature or salinity stored to 0.1",
    "H": "well-mixed layer, noise at the data's resolution",
    "S": "sparse levels",
    "B": "broken sensor values",
    "I": "upside down",
    "P": "periodic one-level dropouts",
    "ok": "clean downcast, or correctly marked mixed",
    "check": "marked mixed, looks like a clean single cast",
}

#: The labelled profiles the build did not publish (neither side flags a
#: level of them), as ``classes_validation`` names them.
NOT_PUBLISHED: str = "not_published"

#: The platforms ``classes_platforms`` lists per class.
TOP_PLATFORMS: int = 10


def _levels(side: str, variables: List[str]) -> Dict[str, pl.Expr]:
    """A side's one-sided levels per variable, by the published counts."""
    return {
        v: pl.col(f"{v}_n_{SIDES[side]}").fill_null(0).cast(pl.Int64) for v in variables
    }


def class_tables(
    profiles: pl.DataFrame, label: List[str], variables: List[str]
) -> Dict[str, pl.DataFrame]:
    """
    The tables of the profile classes, from the published profiles with the
    dataset columns ``label`` (``dataset_id`` first):

    - ``classes``: per dataset, side, class and (for nrtqclib's side) the
      test behind most of its one-sided levels, the profiles, their
      platforms and their one-sided levels, per variable and in all
      (``n_levels``), with the share of the side's one-sided levels in the
      dataset (``share_levels``) and of its profiles with any
      (``share_profiles``);
    - ``classes_tags``: per dataset, the combinations of
      :data:`TAGS_COLUMN`, with their profiles and each side's one-sided
      levels;
    - ``classes_platforms``: per dataset, side and class, the
      :data:`TOP_PLATFORMS` platforms with the most profiles in it.

    :param profiles: Rows of ``profiles.parquet`` with ``label``.
    :param label: The dataset columns to carry.
    :param variables: The compared variable names.
    :return: The tables, none when no profile has a class.
    """
    parts: List[pl.DataFrame] = []
    platforms: List[pl.DataFrame] = []
    for side, column in CLASS_COLUMNS.items():
        levels = _levels(side, variables)
        frame = profiles.filter(pl.col(column).is_not_null()).with_columns(
            pl.lit(side).alias("side"),
            pl.col(column).alias("class"),
            (pl.col(TEST_COLUMN) if side == "nrtqclib" else pl.lit(None))
            .cast(pl.Utf8)
            .alias("test"),
            *[e.alias(f"_n_{v}") for v, e in levels.items()],
        )
        if not frame.height:
            continue
        frame = frame.with_columns(
            pl.sum_horizontal([f"_n_{v}" for v in variables]).alias("_n")
        )
        parts.append(
            frame.group_by(label + ["side", "class", "test"])
            .agg(
                pl.len().cast(pl.Int64).alias("n_profiles"),
                pl.col("platform_code").n_unique().cast(pl.Int64).alias("n_platforms"),
                *[pl.col(f"_n_{v}").sum().alias(f"n_levels_{v}") for v in variables],
                pl.col("_n").sum().alias("n_levels"),
            )
            .with_columns(
                (pl.col("n_levels") / pl.col("n_levels").sum().over("dataset_id"))
                .round(4)
                .alias("share_levels"),
                (pl.col("n_profiles") / pl.col("n_profiles").sum().over("dataset_id"))
                .round(4)
                .alias("share_profiles"),
            )
        )
        top = (
            frame.group_by(label + ["side", "class", "platform_code"])
            .agg(
                pl.len().cast(pl.Int64).alias("n_profiles"),
                pl.col("_n").sum().alias("n_levels"),
            )
            .with_columns(
                (
                    pl.col("n_profiles")
                    / pl.col("n_profiles").sum().over(["dataset_id", "class"])
                )
                .round(4)
                .alias("share_profiles")
            )
            .sort(
                ["dataset_id", "class", "n_profiles", "n_levels", "platform_code"],
                descending=[False, False, True, True, False],
            )
        )
        platforms.append(
            top.group_by(["dataset_id", "class"], maintain_order=True).head(
                TOP_PLATFORMS
            )
        )
    if not parts:
        return {}
    order = {key: i for i, key in enumerate(CLASSES)}
    rank = pl.col("class").replace_strict(order, return_dtype=pl.Int32)
    by_class = settled(
        pl.concat(parts, how="diagonal_relaxed"),
        ["dataset_id", "side", rank, "n_levels"],
        descending=[False, False, False, True],
    )
    nrtqclib, original = (_levels(side, variables) for side in SIDES)
    tags = (
        profiles.filter(
            pl.col(NRTQCLIB_CLASS_COLUMN).is_not_null()
            | pl.col(ORIGINAL_CLASS_COLUMN).is_not_null()
        )
        .group_by(label + [TAGS_COLUMN])
        .agg(
            pl.len().cast(pl.Int64).alias("n_profiles"),
            pl.sum_horizontal(list(nrtqclib.values())).sum().alias("n_levels_nrtqclib"),
            pl.sum_horizontal(list(original.values())).sum().alias("n_levels_original"),
        )
        .sort(
            ["dataset_id", "n_profiles", TAGS_COLUMN],
            descending=[False, True, False],
            nulls_last=True,
        )
    )
    return {
        "classes": by_class,
        "classes_tags": tags,
        "classes_platforms": pl.concat(platforms, how="diagonal_relaxed").sort(
            ["dataset_id", "side", rank, "n_profiles", "platform_code"],
            descending=[False, False, False, True, False],
        ),
    }


def read_labels(path: str) -> pl.DataFrame:
    """
    The profiles labelled by eye: ``config/profile_labels.tsv``, every
    column read as text.

    :raises ValueError: If a column the match needs is missing, or a label
                        is not one of :data:`LABELS`.
    """
    labels = pl.read_csv(path, separator="\t", infer_schema=False)
    needed = [
        "label_id",
        "dataset_id",
        "platform_code",
        "profile_timestamp",
        "filename",
        "label",
    ]
    missing = [c for c in needed if c not in labels.columns]
    if missing:
        raise ValueError(f"{path} has no column {', '.join(missing)}.")
    unknown = sorted(set(labels["label"].drop_nulls()) - set(LABELS))
    if unknown:
        raise ValueError(f"{path} has labels that are not known: {', '.join(unknown)}.")
    return labels


def label_matches(labels: pl.DataFrame, profiles: pl.DataFrame) -> pl.DataFrame:
    """
    Each labelled profile with its classes now. Profile numbers change
    between ctddump runs, so a label is matched on its dataset, platform and
    time, and kept where the published file name contains the labelled
    one; a label with no published profile left has null classes.

    :param labels: :func:`read_labels`' rows.
    :param profiles: Rows of ``profiles.parquet``.
    :return: One row per label and published match: ``label_id``,
             ``dataset_id``, ``label``, ``profile_id`` (null when not
             published) and :data:`PUBLISHED_COLUMNS`.
    """
    published = profiles.select(
        "dataset_id",
        pl.col("platform_code").cast(pl.Utf8),
        pl.col("profile_timestamp").dt.strftime("%Y-%m-%d %H:%M:%S").alias("_time"),
        pl.col("filename").alias("_file"),
        "profile_id",
        *PUBLISHED_COLUMNS,
    )
    matched = labels.select(
        "label_id",
        "dataset_id",
        "platform_code",
        "profile_timestamp",
        "filename",
        "label",
    ).join(
        published,
        left_on=["dataset_id", "platform_code", "profile_timestamp"],
        right_on=["dataset_id", "platform_code", "_time"],
        how="left",
    )
    matched = matched.filter(
        pl.col("_file").is_null()
        | pl.col("_file").str.contains(pl.col("filename"), literal=True)
    )
    # A label whose time matched only other files is not published either.
    lost = labels.join(matched, on="label_id", how="anti").select(
        "label_id", "dataset_id", "label"
    )
    return pl.concat(
        [
            matched.select(
                "label_id", "dataset_id", "label", "profile_id", *PUBLISHED_COLUMNS
            ),
            lost,
        ],
        how="diagonal_relaxed",
    ).sort(pl.col("label_id").cast(pl.Int64, strict=False), "profile_id")


def validation_table(matches: pl.DataFrame) -> pl.DataFrame:
    """
    ``classes_validation``: per label, side and class, the labelled
    profiles given it; ``class`` is :data:`NOT_PUBLISHED` for those the
    build did not publish, and null for a published one the side flags no
    level of on its own.

    :param matches: :func:`label_matches`' rows.
    """
    parts = []
    for side, column in CLASS_COLUMNS.items():
        parts.append(
            matches.with_columns(
                pl.lit(side).alias("side"),
                pl.when(pl.col("profile_id").is_null())
                .then(pl.lit(NOT_PUBLISHED))
                .otherwise(pl.col(column))
                .alias("class"),
            )
            .group_by("label", "side", "class")
            .agg(pl.len().cast(pl.Int64).alias("n_profiles"))
        )
    order = {key: i for i, key in enumerate(LABELS)}
    return pl.concat(parts).sort(
        pl.col("label").replace_strict(
            order, default=len(order), return_dtype=pl.Int32
        ),
        "side",
        pl.col("n_profiles"),
        "class",
        descending=[False, False, True, False],
        nulls_last=True,
    )


def class_rules(spec: ClassesSpec) -> Dict[str, object]:
    """
    The classes as ``meta.json`` records them: in words and in a few, the
    side each one-sided class belongs to, the tags and what shows merged
    passes in words, nrtqclib's tests, the labels, the
    thresholds, and the platforms and profiles the configuration names.
    """
    return {
        "columns": {
            "nrtqclib": NRTQCLIB_CLASS_COLUMN,
            "original": ORIGINAL_CLASS_COLUMN,
            "test": TEST_COLUMN,
            "merged_by": MERGED_BY_COLUMN,
            "tags": TAGS_COLUMN,
        },
        "classes": CLASSES,
        "names": CLASS_NAMES,
        "one_side": ONE_SIDE,
        "tags": TAGS,
        "evidence": EVIDENCE,
        "tests": TESTS,
        "labels": LABELS,
        "thresholds": asdict(spec.rules),
        "nrtqclib_threshold": NRTQCLIB_THRESHOLD,
        "centre_threshold": CENTRE_THRESHOLD,
        "spike_thresholds": SPIKE_THRESHOLDS,
        "gradient_thresholds": GRADIENT_THRESHOLDS,
        "deep_dbar": DEEP_DBAR,
        "platforms": spec.platforms,
        "profiles": spec.profiles,
    }
