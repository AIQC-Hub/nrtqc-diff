"""The density inversion reasons: sigma-0, the measures, the rules, the tables.

The measures are taken by the profile classes' pass, which gives the reason
too (:func:`nrtqc_diff.classes.classify`).
"""

import polars as pl
import pytest
from test_config import write_config

from nrtqc_diff.build import build_site_data
from nrtqc_diff.classes import profile_classes
from nrtqc_diff.config import (
    INVERSION_PLATFORM_REASONS,
    BuildConfig,
    ClassesSpec,
    DataModeSpec,
    DatasetSpec,
    VariableSpec,
    read_config,
)
from nrtqc_diff.inversions import (
    INVERSION_REASONS,
    PLATFORM_REASONS,
    in_residual,
    inversion_tables,
    with_sigma0,
)

TEMP = VariableSpec("temp", "Temperature", "temp_qc", "temp_nrt_flag")


def _profile(platform, profile_no, psal, temp=10.0123, step=1.0, flags=True):
    """
    Rows of one profile: salinity as given, pressure ``step`` apart. A level
    whose salinity drops below the level above inverts by about 0.77 kg/m³
    per unit of salinity, and nrtqclib's flag marks it and the level above.
    """
    n = len(psal)
    flagged = [False] * n
    for i in range(1, n):
        if psal[i] < psal[i - 1]:
            flagged[i - 1] = flagged[i] = True
    return [
        {
            "platform_code": platform,
            "profile_no": profile_no,
            "observation_no": i + 1,
            "pres": step * (i + 1),
            "temp": temp,
            "psal": psal[i],
            "temp_qc": 1,
            "temp_nrt_flag": 4 if flagged[i] and flags else 1,
            "temp_qc_density_inversion": 4 if flagged[i] and flags else 1,
        }
        for i in range(n)
    ]


def _rising(n, start=35.003, rate=0.011):
    return [start + rate * i for i in range(n)]


def _zigzag(n, low=34.813, high=35.013):
    return [high if i % 2 == 0 else low for i in range(n)]


def _frame():
    """One profile per reason, ordered by platform as ctddump writes them."""
    rows = []
    # Many inversions of 0.15 kg/m³, off any 0.1 step: to review.
    rows += _profile("A", 1, _zigzag(30))
    # Values on a 0.1 step, each inversion one step: coarse.
    rows += _profile(
        "B", 1, [35.0 if i % 2 == 0 else 34.9 for i in range(30)], temp=10.0
    )
    # The same zigzag 10 dbar apart: sparse.
    rows += _profile("C", 1, _zigzag(30), step=10.0)
    # Two drops in a rising profile: isolated.
    psal = _rising(30)
    psal[10] -= 0.1
    psal[20] -= 0.1
    rows += _profile("D", 1, psal)
    # Salinity falling smoothly with depth, every level lighter than the
    # one above: the density falls.
    rows += _profile("DF", 1, [35.5 - 0.086 * i for i in range(30)])
    # Flagged by nothing: no reason.
    rows += _profile("E", 1, _rising(30))
    # The zigzag again, but nrtqclib's flags agree with the input's, so
    # nrtqclib alone flags nothing: no reason.
    agree = _profile("F", 1, _zigzag(30))
    for row in agree:
        if row["temp_nrt_flag"] == 4:
            row["temp_qc"] = 4
    rows += agree
    # The zigzag on a named platform, and on a named profile.
    rows += _profile("NAMED", 1, _zigzag(30))
    rows += _profile("P", 7, _zigzag(30))
    rows += _profile("P", 8, _zigzag(30))
    return pl.DataFrame(rows)


def _measured(frame, keys=None, platforms=None, profiles=None, chunk_rows=1_000_000):
    """The classes' pass over ``frame``: the profiles given a reason."""
    if keys is None:
        keys = frame.select("platform_code", "profile_no").unique()
    found = profile_classes(
        frame.lazy(), keys, [TEMP], platforms, profiles, chunk_rows=chunk_rows
    )
    if not found.height:
        return found
    return found.filter(pl.col("inversion_reason").is_not_null())


def _reasons(frame, chunk_rows=1_000_000, candidates=None):
    keys = frame.select("platform_code", "profile_no").unique()
    if candidates is not None:
        keys = keys.filter(pl.col("platform_code").is_in(candidates))
    found = _measured(
        frame,
        keys,
        {"NAMED": "broken_values"},
        {"P:7": "broken_values"},
        chunk_rows=chunk_rows,
    )
    return {
        f"{r['platform_code']}:{r['profile_no']}": r["inversion_reason"]
        for r in found.iter_rows(named=True)
    }


def test_sigma0_matches_the_unesco_check_values():
    """At the surface, potential and in situ temperature are the same, so
    sigma-0 is the one-atmosphere density less 1000 (UNESCO 1983)."""
    frame = pl.DataFrame(
        {"temp": [5.0, 5.0, 25.0], "psal": [0.0, 35.0, 35.0], "pres": [0.0] * 3}
    )
    sigma = with_sigma0(frame.lazy()).collect()["_sigma"].to_list()
    assert sigma == pytest.approx([-0.03325, 27.67547, 23.34306], abs=1e-5)
    # Potential temperature at depth is colder, so sigma-0 is denser than
    # the surface density of the in situ temperature would say.
    deep = pl.DataFrame({"temp": [5.0], "psal": [35.0], "pres": [4000.0]})
    assert with_sigma0(deep.lazy()).collect()["_sigma"].item() > 27.67547
    # Outside the equation's domain there is no density.
    wrong = pl.DataFrame({"temp": [500.0], "psal": [35.0], "pres": [10.0]})
    assert with_sigma0(wrong.lazy()).collect()["_sigma"].item() is None


def test_each_rule_gives_its_reason():
    assert _reasons(_frame()) == {
        "A:1": "review",
        "B:1": "coarse_resolution",
        "C:1": "sparse_levels",
        "D:1": "isolated",
        "DF:1": "density_falls",
        "NAMED:1": "broken_values",
        "P:7": "broken_values",
        "P:8": "review",
    }


def test_profiles_cut_between_reads_are_measured_whole():
    """Read seven rows at a time, every profile spans several reads."""
    assert _reasons(_frame(), chunk_rows=7) == _reasons(_frame())


def test_only_candidates_get_a_reason():
    assert set(_reasons(_frame(), candidates=["A", "D"])) == {"A:1", "D:1"}


def test_merged_coarse_values_are_not_one_step():
    """Stored to 0.1, but inverting by a whole unit of salinity: not one
    coarse step, so it goes to review."""
    frame = pl.DataFrame(
        _profile("B", 1, [35.0 if i % 2 == 0 else 34.0 for i in range(31)], temp=10.0)
    )
    assert _reasons(frame) == {"B:1": "review"}


def test_an_input_without_the_density_flags_gets_no_reasons():
    frame = _frame().drop("temp_qc_density_inversion")
    assert _reasons(frame) == {}


def test_the_residual_and_the_tables():
    found = _measured(_frame()).with_columns(pl.lit("x").alias("dataset_id"))
    measures = {r["platform_code"]: r for r in found.iter_rows(named=True)}
    # 30 levels, every one but none on the isolated profile flagged.
    assert (measures["A"]["n_good"], measures["A"]["n_flagged"]) == (30, 30)
    assert measures["A"]["n_inversions"] == 15
    assert measures["C"]["level_spacing"] == pytest.approx(10.0)
    assert measures["B"]["psal_on_step"] == 1.0
    assert measures["D"]["n_flagged"] == 4
    assert measures["DF"]["density_fall"] > 0.05 > measures["A"]["density_fall"]
    residual = found.filter(in_residual())["platform_code"].to_list()
    assert "D" not in residual and "A" in residual

    tables = inversion_tables(found, ["dataset_id"])
    by_reason = {
        r["inversion_reason"]: r
        for r in tables["inversions_reasons"].iter_rows(named=True)
    }
    # Without named platforms the named ones are to review too.
    assert by_reason["review"]["n_profiles"] == 4
    assert by_reason["isolated"]["n_residual_profiles"] == 0
    assert tables["inversions_reasons"]["inversion_reason"].to_list() == [
        "density_falls",
        "coarse_resolution",
        "sparse_levels",
        "isolated",
        "review",
    ]
    review = {
        r["platform_code"]: r for r in tables["inversions_review"].iter_rows(named=True)
    }
    assert (review["P"]["n_profiles"], review["P"]["n_residual"]) == (2, 2)
    assert tables["inversions_review_profiles"].height == 4
    assert inversion_tables(found.head(0), ["dataset_id"]) == {}


def test_the_platform_reasons_agree_with_the_configuration():
    assert list(PLATFORM_REASONS) == INVERSION_PLATFORM_REASONS
    assert list(INVERSION_REASONS)[: len(PLATFORM_REASONS)] == list(PLATFORM_REASONS)


def test_named_platforms_and_profiles_are_read(tmp_path):
    config = read_config(
        str(
            write_config(
                tmp_path,
                inversions={
                    "platforms": {"58S2": "broken_values"},
                    "profiles": {"one": {"TOP-1:3": "broken_values"}},
                },
            )
        )
    )
    assert config.classes.platforms == {"58S2": "broken_values"}
    assert config.classes.profiles == {"one": {"TOP-1:3": "broken_values"}}
    assert read_config(str(write_config(tmp_path))).classes.platforms == {}


@pytest.mark.parametrize(
    "section,message",
    [
        ({"platforms": {"X": "noisy"}}, "not one of"),
        ({"profiles": {"two": {"X:1": "broken_values"}}}, "not configured"),
        ({"profiles": {"one": {"X": "broken_values"}}}, "platform:profile_no"),
    ],
)
def test_wrong_names_are_rejected(tmp_path, section, message):
    with pytest.raises(ValueError, match=message):
        read_config(str(write_config(tmp_path, inversions=section)))


def test_the_build_publishes_the_reasons(tmp_path):
    path = tmp_path / "input.parquet"
    frame = _frame().with_columns(
        pl.lit("R").alias("temp_dm"),
        pl.col("temp_qc").alias("psal_qc"),
        pl.col("temp_nrt_flag").alias("psal_nrt_flag"),
        pl.lit(20.0).alias("longitude"),
        pl.lit(58.0).alias("latitude"),
    )
    frame.write_parquet(path)
    config = BuildConfig(
        title="T",
        data_dir=str(tmp_path / "out"),
        variables=[
            TEMP,
            VariableSpec("psal", "Salinity", "psal_qc", "psal_nrt_flag"),
        ],
        data_mode=DataModeSpec(columns=["temp_dm"]),
        datasets=[DatasetSpec("one", "R", "P", "One", str(path))],
        classes=ClassesSpec(profiles={"one": {"P:7": "broken_values"}}),
    )
    catalog = build_site_data(config)
    profiles = pl.read_parquet(tmp_path / "out" / "profiles.parquet")
    reasons = dict(zip(profiles["profile_id"], profiles["inversion_reason"]))
    assert reasons["B:1"] == "coarse_resolution"
    assert reasons["P:7"] == "broken_values"
    # Flagged, but only where the input agrees: kept, with no reason.
    assert reasons["F:1"] is None
    assert profiles.schema["n_inversions"] == pl.Int32
    counts = profiles.filter(pl.col("profile_id") == "A:1").row(0, named=True)
    assert (counts["n_good_temp"], counts["n_inversion_flagged"]) == (30, 30)
    assert catalog["inversions"]["reasons"] == INVERSION_REASONS


def test_a_flag_on_a_missing_temperature_is_set_aside():
    """Read in slices, each slice drops the flags of a level with no value."""
    frame = pl.DataFrame(_profile("A", 1, _zigzag(30)))
    assert _reasons(frame) == {"A:1": "review"}
    blank = frame.with_columns(
        pl.when(pl.col("temp_nrt_flag") == 4)
        .then(None)
        .otherwise(pl.col("temp"))
        .alias("temp")
    )
    assert _reasons(blank, chunk_rows=7) == {}
