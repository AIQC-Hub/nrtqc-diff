"""Profile classes: why each side alone flags levels of a profile."""

import json
from datetime import datetime

import polars as pl
import pytest
from test_config import write_config

from nrtqc_diff.analyse import published_profiles
from nrtqc_diff.build import DATA_FORMAT, build_site_data
from nrtqc_diff.classes import (
    CLASSES,
    MERGED_BY_COLUMN,
    NOT_PUBLISHED,
    NRTQCLIB_CLASS_COLUMN,
    ORIGINAL_CLASS_COLUMN,
    PUBLISHED_COLUMNS,
    TAGS_COLUMN,
    TEST_COLUMN,
    TESTS,
    class_tables,
    dominant_test,
    label_matches,
    profile_classes,
    read_labels,
    validation_table,
)
from nrtqc_diff.config import (
    BuildConfig,
    ClassesSpec,
    ClassRules,
    DataModeSpec,
    DatasetSpec,
    VariableSpec,
    read_config,
)

TEMP = VariableSpec(
    "temp", "Temperature", "temp_qc", "temp_nrt_flag", bad_flag_values=[3, 4]
)
PSAL = VariableSpec(
    "psal", "Salinity", "psal_qc", "psal_nrt_flag", bad_flag_values=[3, 4]
)
VARIABLES = [TEMP, PSAL]
ITEMS = [
    "temp_qc_spike",
    "temp_qc_gradient",
    "temp_qc_regional_range",
    "temp_qc_digit_rollover",
    "temp_qc_density_inversion",
    "psal_qc_density_inversion",
    "qc_pressure_increasing",
]
N = 40


def _profile(platform, levels=N, cast_pass="down", **columns):
    """
    One profile of ``levels`` levels, stable and flagged good by both sides;
    each keyword replaces a column, with a list or one value.
    """
    rows = {
        "platform_code": [platform] * levels,
        "profile_no": [1] * levels,
        "observation_no": list(range(1, levels + 1)),
        "pres": [float(i + 1) for i in range(levels)],
        "temp": [10.0 - 0.13 * i for i in range(levels)],
        "psal": [34.0 + 0.01 * i for i in range(levels)],
        "temp_qc": ["1"] * levels,
        "psal_qc": ["1"] * levels,
        "temp_nrt_flag": [1] * levels,
        "psal_nrt_flag": [1] * levels,
        **{item: [1] * levels for item in ITEMS},
        "cast_pass": [cast_pass] * levels,
        "obs_dup": [""] * levels,
        "bad_value": [""] * levels,
        "is_dup": [False] * levels,
        "time_qc": ["1"] * levels,
        "position_qc": ["1"] * levels,
    }
    for name, value in columns.items():
        rows[name] = value if isinstance(value, list) else [value] * levels
    return pl.DataFrame(rows, schema_overrides={"profile_no": pl.UInt32})


def _flagged(levels, value=4, base=1, size=N):
    """A flag column: ``value`` at the given 0-based levels, ``base`` elsewhere."""
    return [value if i in levels else base for i in range(size)]


def _cases():
    tracks = [i for i in range(N) if i % 2]
    bump = [10.0 - 0.13 * i for i in range(N)]
    bump[10] += 20.0
    nudge = [10.0 - 0.13 * i for i in range(N)]
    nudge[10] += 8.0
    inside = list(range(10, 30))
    falls = list(range(14, 26))
    jump = [10.0 - 0.13 * i for i in range(N)]
    jump[20] += 1.5
    flat = [5.03] * N
    flat[20] = 6.03
    pair = [19, 20]
    salty_top = [38.0 if i < 2 else 34.0 + 0.01 * i for i in range(N)]
    spiked = [10.0 - 0.13 * i for i in range(N)]
    spiked[30] += 20.0
    branches = {
        "branches_temp_sep": 0.1,
        "branches_temp_ratio": 0.05,
        "branches_temp_switch": 0.5,
    }
    dense = {"pres_density_ratio": 2.0, "pres_irregularity": 0.6}
    # Weakly stratified, with three dips in salinity: each makes the
    # density fall by about 0.008 kg/m³ over one dbar, well under
    # nrtqclib's 0.03.
    dips = [10, 20, 30]
    dipped = [34.0 + 0.002 * i - (0.012 if i in dips else 0.0) for i in range(N)]
    pairs = [i for k in dips for i in (k - 1, k)]
    small = {"temp": 5.0, "psal": dipped}
    return {
        # Two salinity tracks 0.3 apart, every other level nrtqclib flags
        # for density inversion: LCLJ:1145's signature.
        "TRACKS": _profile(
            "TRACKS",
            psal=[34.0 + 0.01 * i + (0.3 if i in tracks else 0.0) for i in range(N)],
            temp_nrt_flag=_flagged(tracks),
            psal_nrt_flag=_flagged(tracks),
            temp_qc_density_inversion=_flagged(tracks),
            psal_qc_density_inversion=_flagged(tracks),
        ),
        "MIXED": _profile(
            "MIXED",
            cast_pass="mixed",
            temp_nrt_flag=_flagged([5]),
            temp_qc_spike=_flagged([5]),
        ),
        "UP": _profile("UP", cast_pass="up", temp_qc=_flagged([3], "4", "1")),
        "WHOLE": _profile("WHOLE", temp_qc="4"),
        "SOAK": _profile("SOAK", temp_qc=_flagged([0, 1, 2], "4", "1")),
        "SPIKE": _profile(
            "SPIKE",
            temp=bump,
            temp_nrt_flag=_flagged([10]),
            temp_qc_spike=_flagged([10]),
        ),
        "NEAR": _profile(
            "NEAR",
            temp=nudge,
            temp_nrt_flag=_flagged([10]),
            temp_qc_spike=_flagged([10]),
        ),
        "REGION": _profile(
            "REGION",
            temp_nrt_flag=_flagged(inside),
            temp_qc_regional_range=_flagged(inside),
        ),
        "UNSURE": _profile("UNSURE", psal_qc=_flagged([12, 20], "3", "1")),
        "ROLL": _profile(
            "ROLL",
            temp_nrt_flag=_flagged(inside),
            temp_qc_digit_rollover=_flagged(inside),
        ),
        # Cold and salty at the top, warm and fresh at the bottom.
        "FALLS": _profile(
            "FALLS",
            temp=[2.0 + 0.2 * i for i in range(N)],
            psal=[35.0 - 0.05 * i for i in range(N)],
            temp_nrt_flag=_flagged(falls),
            psal_nrt_flag=_flagged(falls),
            temp_qc_density_inversion=_flagged(falls),
            psal_qc_density_inversion=_flagged(falls),
        ),
        "REPEAT": _profile(
            "REPEAT",
            obs_dup=["pres" if i in inside else "" for i in range(N)],
            temp_nrt_flag=_flagged(inside),
            qc_pressure_increasing=_flagged(inside),
        ),
        "CLEAN": _profile("CLEAN"),
        # Temperature stuck and flagged by both; nrtqclib carries its flag
        # to salinity: TOP-9's signature.
        "CARRY": _profile("CARRY", temp_qc="4", temp_nrt_flag=4, psal_nrt_flag=4),
        # An inversion in a thermocline of 0.13 °C/dbar, and the same in a
        # well-mixed layer.
        "STEEP": _profile(
            "STEEP",
            temp=jump,
            temp_nrt_flag=_flagged(pair),
            psal_nrt_flag=_flagged(pair),
            temp_qc_density_inversion=_flagged(pair),
            psal_qc_density_inversion=_flagged(pair),
        ),
        "MIXEDLAYER": _profile(
            "MIXEDLAYER",
            temp=flat,
            psal=34.017,
            temp_nrt_flag=_flagged(pair),
            psal_nrt_flag=_flagged(pair),
            temp_qc_density_inversion=_flagged(pair),
            psal_qc_density_inversion=_flagged(pair),
        ),
        # Interleaved tracks, but ctddump marks an upcast.
        "UPTRACKS": _profile(
            "UPTRACKS",
            cast_pass="up",
            psal=[34.0 + 0.01 * i + (0.3 if i in tracks else 0.0) for i in range(N)],
            temp_nrt_flag=_flagged(tracks),
            psal_nrt_flag=_flagged(tracks),
            temp_qc_density_inversion=_flagged(tracks),
            psal_qc_density_inversion=_flagged(tracks),
        ),
        # Dense pressures for the platform, on levels 10 dbar apart.
        "SPARSEDENSE": _profile(
            "SPARSEDENSE",
            pres=[10.0 * (i + 1) for i in range(N)],
            temp_nrt_flag=_flagged([5]),
            temp_qc_spike=_flagged([5]),
            **dense,
        ),
        "BRANCHES": _profile(
            "BRANCHES",
            temp_nrt_flag=_flagged([5]),
            temp_qc_spike=_flagged([5]),
            **branches,
        ),
        "BRANCHDENSE": _profile(
            "BRANCHDENSE",
            temp_nrt_flag=_flagged([5]),
            temp_qc_spike=_flagged([5]),
            **branches,
            **dense,
        ),
        "REGIONWHOLE": _profile(
            "REGIONWHOLE", temp_nrt_flag=4, temp_qc_regional_range=4
        ),
        # A salty spike at the surface both flag, and a temperature spike
        # nrtqclib alone flags.
        "TOPSPIKE": _profile(
            "TOPSPIKE",
            psal=salty_top,
            psal_qc=_flagged([0, 1], "4", "1"),
            psal_nrt_flag=_flagged([0, 1]),
            temp=spiked,
            temp_nrt_flag=_flagged([30]),
            temp_qc_spike=_flagged([30]),
        ),
        "OCL0077": _profile("OCL0077", temp_qc=_flagged([4], "4", "1")),
        # The producer flags both levels of every small inversion: DBFP's
        # signature. Six levels would be isolated, and flagged 3, probably
        # bad, but the inversions explain them first.
        "SMALLINV": _profile(
            "SMALLINV",
            **small,
            temp_qc=_flagged(pairs, "4", "1"),
            psal_qc=_flagged(pairs, "4", "1"),
        ),
        "SMALLINV3": _profile(
            "SMALLINV3",
            **small,
            temp_qc=_flagged(pairs, "3", "1"),
            psal_qc=_flagged(pairs, "3", "1"),
        ),
        # Only one of the three: the flags do not pick the inversions out.
        "SOMEINV": _profile(
            "SOMEINV",
            **small,
            temp_qc=_flagged([9, 10], "4", "1"),
            psal_qc=_flagged([9, 10], "4", "1"),
        ),
    }


def _classes(chunk_rows=1_000_000, rules=None):
    frame = pl.concat(_cases().values(), how="diagonal")
    keys = frame.select("platform_code", "profile_no").unique()
    out = profile_classes(
        frame.lazy(),
        keys,
        VARIABLES,
        platforms={"OCL0077": "broken_values"},
        rules=rules,
        chunk_rows=chunk_rows,
    )
    return {row["platform_code"]: row for row in out.iter_rows(named=True)}


@pytest.fixture(scope="module")
def classes():
    return _classes()


@pytest.mark.parametrize(
    "platform, nrtqclib, original",
    [
        ("TRACKS", "merged_passes", None),
        ("MIXED", "merged_passes", None),
        ("UP", None, "upcast"),
        ("WHOLE", None, "whole_profile"),
        ("SOAK", None, "surface_or_bottom"),
        ("SPIKE", "isolated", None),
        ("NEAR", "near_threshold", None),
        ("REGION", "regional_range", None),
        ("UNSURE", None, "probably_bad"),
        ("ROLL", "unexplained", None),
        ("FALLS", "density_falls", None),
        ("REPEAT", "pressure_problem", None),
        ("CLEAN", None, None),
        ("OCL0077", None, "broken_values"),
        ("CARRY", "other_variable", None),
        ("STEEP", "at_gradient", None),
        ("MIXEDLAYER", "isolated", None),
        ("UPTRACKS", "upcast", None),
        ("SPARSEDENSE", "sparse_levels", None),
        ("BRANCHES", "near_threshold", None),
        ("BRANCHDENSE", "merged_passes", None),
        ("REGIONWHOLE", "regional_range", None),
        ("TOPSPIKE", "isolated", None),
        ("SMALLINV", None, "small_inversions"),
        ("SMALLINV3", None, "small_inversions"),
        ("SOMEINV", None, "isolated"),
    ],
)
def test_each_rule(classes, platform, nrtqclib, original):
    row = classes[platform]
    assert (row[NRTQCLIB_CLASS_COLUMN], row[ORIGINAL_CLASS_COLUMN]) == (
        nrtqclib,
        original,
    )


def test_what_shows_merged_passes(classes):
    assert classes["TRACKS"][MERGED_BY_COLUMN] == "flags"
    assert classes["TRACKS"]["psal_flip_rate"] > 0.9
    assert classes["TRACKS"]["psal_lag_ratio"] < 1
    assert classes["MIXED"][MERGED_BY_COLUMN] == "ctddump"
    assert classes["CLEAN"][MERGED_BY_COLUMN] is None
    assert classes["BRANCHDENSE"][MERGED_BY_COLUMN] == "branches+dense"
    # Signs that do not make the profile merged are not listed either.
    for platform in ("UPTRACKS", "SPARSEDENSE", "BRANCHES"):
        assert classes[platform][MERGED_BY_COLUMN] is None
    # A smooth profile changes about twice as much over two levels.
    assert classes["CLEAN"]["temp_lag_ratio"] == pytest.approx(2.0)


def test_the_test_behind_the_flags_and_the_tags(classes):
    assert classes["TRACKS"][TEST_COLUMN] == "density_inversion"
    assert classes["REGION"][TEST_COLUMN] == "regional_range"
    assert classes["WHOLE"][TEST_COLUMN] is None
    assert classes["TRACKS"][TAGS_COLUMN] == "merged_passes"
    assert classes["REPEAT"][TAGS_COLUMN] == "pressure_repeats"
    assert classes["CLEAN"][TAGS_COLUMN] is None


def test_the_density_inversion_measures_come_along(classes):
    falls = classes["FALLS"]
    assert falls["density_fall"] > 0.05
    assert falls["n_flagged"] == 12 and falls["n_good"] == N
    assert classes["CLEAN"]["n_inversions"] == 0
    # The surface spike both sides flag does not make the top dense.
    assert classes["TOPSPIKE"]["density_fall"] < 0


def test_a_profile_cut_by_a_slice_is_classified_whole(classes):
    small = _classes(chunk_rows=7)
    for platform, row in classes.items():
        assert small[platform] == row


def test_a_tie_goes_to_the_test_listed_first():
    counts = {f"test_{t}": [0, 3, 0] for t in TESTS}
    counts["test_spike"] = [0, 3, 2]
    out = pl.DataFrame(counts).select(dominant_test().alias("t"))["t"].to_list()
    assert out == [None, TESTS[0], "spike"]


def test_the_labelled_profiles_are_in_the_configuration():
    labels = pl.read_csv(
        "config/profile_labels.tsv", separator="\t", infer_schema=False
    )
    assert labels.height == 234
    assert labels["label_id"].n_unique() == 234
    counts = dict(labels["label"].value_counts().iter_rows())
    assert (counts["M"], counts["M?"], counts["G"]) == (22, 10, 90)
    assert set(labels["dataset_id"]) <= {
        "ar_ar",
        "ar_gl",
        "cora_ar",
        "bo_bo",
        "cora_bo",
        "mo_gl",
        "cora_mo",
    }


def test_thresholds_set_in_the_configuration_reach_the_rules():
    changed = _classes(
        rules=ClassRules(
            isolated_max=0, steep_temp=100.0, steep_psal=100.0, small_min=0.01
        )
    )
    assert changed["SPIKE"][NRTQCLIB_CLASS_COLUMN] == "unexplained"
    assert changed["SMALLINV"][ORIGINAL_CLASS_COLUMN] == "unexplained"
    assert changed["SOMEINV"][ORIGINAL_CLASS_COLUMN] == "unexplained"
    loose = _classes(rules=ClassRules(small_good_max=0.2))
    assert loose["SOMEINV"][ORIGINAL_CLASS_COLUMN] == "small_inversions"
    assert changed["STEEP"][NRTQCLIB_CLASS_COLUMN] != "at_gradient"


def test_the_classes_section_is_read(tmp_path):
    config = read_config(
        str(
            write_config(
                tmp_path,
                classes={
                    "platforms": {"X": "broken_values"},
                    "profiles": {"one": {"P:1": "broken_values"}},
                    "labels": "labels.tsv",
                    "thresholds": {"isolated_max": 4, "most": 0.6},
                },
                # The older section is still read, and added to.
                inversions={
                    "platforms": {"Y": "broken_values"},
                    "profiles": {"one": {"P:2": "broken_values"}},
                },
            )
        )
    )
    classes = config.classes
    assert classes.platforms == {"X": "broken_values", "Y": "broken_values"}
    assert classes.profiles == {"one": {"P:1": "broken_values", "P:2": "broken_values"}}
    assert classes.labels == str(tmp_path / "labels.tsv")
    assert classes.rules == ClassRules(isolated_max=4, most=0.6)
    assert read_config(str(write_config(tmp_path))).classes == ClassesSpec()


@pytest.mark.parametrize(
    "section,message",
    [
        ({"colour": 1}, "unknown keys"),
        ({"thresholds": {"nope": 1}}, "unknown keys"),
        ({"thresholds": {"isolated_max": 2.5}}, "whole number"),
        ({"thresholds": {"most": "half"}}, "must be a number"),
        ({"thresholds": {"most": -0.5}}, "negative"),
        ({"platforms": {"X": "noisy"}}, "not one of"),
        ({"profiles": {"two": {"X:1": "broken_values"}}}, "classes.profiles"),
    ],
)
def test_a_wrong_classes_section_is_rejected(tmp_path, section, message):
    with pytest.raises(ValueError, match=message):
        read_config(str(write_config(tmp_path, classes=section)))


def test_the_build_publishes_the_classes(tmp_path):
    path = tmp_path / "input.parquet"
    pl.concat(_cases().values(), how="diagonal").sort(
        "platform_code", "observation_no"
    ).with_columns(pl.lit("R").alias("temp_dm")).drop(
        # ctddump writes its links whole; this input has only the one mark.
        "is_dup"
    ).write_parquet(path)
    config = BuildConfig(
        title="T",
        data_dir=str(tmp_path / "out"),
        variables=VARIABLES,
        data_mode=DataModeSpec(columns=["temp_dm"]),
        datasets=[DatasetSpec("one", "R", "P", "One", str(path))],
        classes=ClassesSpec(platforms={"OCL0077": "broken_values"}),
    )
    catalog = build_site_data(config)
    profiles = pl.read_parquet(tmp_path / "out" / "profiles.parquet")
    assert set(PUBLISHED_COLUMNS) <= set(profiles.columns)
    rows = {r["platform_code"]: r for r in profiles.iter_rows(named=True)}
    assert rows["TRACKS"][NRTQCLIB_CLASS_COLUMN] == "merged_passes"
    assert rows["OCL0077"][ORIGINAL_CLASS_COLUMN] == "broken_values"
    assert rows["STEEP"][NRTQCLIB_CLASS_COLUMN] == "at_gradient"
    # The density inversion reason is the same pass's, and is kept to the
    # profiles ctddump leaves as downcasts.
    assert rows["TRACKS"]["inversion_reason"] is not None
    assert rows["TRACKS"]["n_inversion_flagged"] > 0
    assert rows["MIXED"][NRTQCLIB_CLASS_COLUMN] == "merged_passes"
    assert rows["MIXED"]["inversion_reason"] is None
    assert rows["MIXED"]["n_inversions"] is None
    assert catalog["data_format"] == DATA_FORMAT == 10
    assert catalog["classes"]["classes"] == CLASSES
    assert "labels" not in catalog["classes"]
    # The site and the figures name every class, tag and sign of merged
    # passes in words, from the catalog.
    words = catalog["classes"]
    assert list(words["names"]) == list(CLASSES)
    assert set(words["tags"]) >= {"merged_passes", "linked", "bad_value"}
    assert set(words["evidence"]) == {"ctddump", "branches", "dense", "flags"}


def _published():
    """Published profiles as the analyses read them, one variable."""
    return pl.DataFrame(
        {
            "dataset_id": ["a"] * 4,
            "region": ["R"] * 4,
            "product": ["P"] * 4,
            "label": ["A"] * 4,
            "profile_id": ["P:1", "P:2", "Q:1", "R:1"],
            "platform_code": ["P", "P", "Q", "R"],
            "profile_no": [1, 2, 1, 1],
            "profile_timestamp": [datetime(2020, 1, 1, h) for h in range(4)],
            "filename": ["d/FILE_P.nc", "d/FILE_P.nc", "d/FILE_Q.nc", "d/R.nc"],
            NRTQCLIB_CLASS_COLUMN: ["isolated", "isolated", "unexplained", None],
            ORIGINAL_CLASS_COLUMN: [None, "whole_profile", None, "probably_bad"],
            TEST_COLUMN: ["spike", "spike", "density_inversion", None],
            MERGED_BY_COLUMN: [None] * 4,
            TAGS_COLUMN: [None, "linked", None, None],
            "temp_n_nrtqclib_only": [1, 2, 6, 0],
            "temp_n_original_only": [0, 5, 0, 3],
        },
        schema_overrides={MERGED_BY_COLUMN: pl.Utf8},
    )


def test_the_class_tables():
    label = ["dataset_id", "region", "product", "label"]
    tables = class_tables(_published(), label, ["temp"])
    rows = {(r["side"], r["class"]): r for r in tables["classes"].iter_rows(named=True)}
    isolated = rows[("nrtqclib", "isolated")]
    assert (isolated["n_profiles"], isolated["n_platforms"]) == (2, 1)
    assert (isolated["n_levels"], isolated["share_levels"]) == (3, round(3 / 9, 4))
    assert isolated["test"] == "spike"
    assert rows[("original", "whole_profile")]["share_levels"] == round(5 / 8, 4)
    assert rows[("original", "probably_bad")]["test"] is None
    for side in ("nrtqclib", "original"):
        shares = tables["classes"].filter(pl.col("side") == side)["share_levels"]
        assert shares.sum() == pytest.approx(1.0, abs=1e-3)
    top = (
        tables["classes_platforms"]
        .filter(pl.col("class") == "isolated")
        .row(0, named=True)
    )
    assert (top["platform_code"], top["n_profiles"], top["share_profiles"]) == (
        "P",
        2,
        1.0,
    )
    tags = dict(
        zip(tables["classes_tags"][TAGS_COLUMN], tables["classes_tags"]["n_profiles"])
    )
    assert tags == {None: 3, "linked": 1}
    assert class_tables(_published().head(0), label, ["temp"]) == {}


def test_labels_are_matched_by_time_and_file(tmp_path):
    path = tmp_path / "labels.tsv"
    path.write_text(
        "label_id\tdataset_id\tplatform_code\tprofile_timestamp\tfilename\tlabel\n"
        "1\ta\tP\t2020-01-01 00:00:00\tFILE_P\tM\n"
        # The same time, but another file: since renumbered away.
        "2\ta\tP\t2020-01-01 00:00:00\tOTHER\tG\n"
        "3\ta\tZ\t2020-01-01 00:00:00\tFILE_Z\tok\n"
        "4\ta\tR\t2020-01-01 03:00:00\tR\tI\n",
        encoding="utf-8",
    )
    matches = label_matches(read_labels(str(path)), _published())
    found = dict(zip(matches["label_id"], matches["profile_id"]))
    assert found == {"1": "P:1", "2": None, "3": None, "4": "R:1"}
    table = validation_table(matches)
    rows = {
        (r["label"], r["side"], r["class"]): r["n_profiles"]
        for r in table.iter_rows(named=True)
    }
    assert rows[("M", "nrtqclib", "isolated")] == 1
    assert rows[("M", "original", None)] == 1
    assert rows[("G", "nrtqclib", NOT_PUBLISHED)] == 1
    assert rows[("I", "original", "probably_bad")] == 1


def test_an_unknown_label_is_rejected(tmp_path):
    path = tmp_path / "labels.tsv"
    path.write_text(
        "label_id\tdataset_id\tplatform_code\tprofile_timestamp\tfilename\tlabel\n"
        "1\ta\tP\t2020-01-01 00:00:00\tF\tX\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="not known: X"):
        read_labels(str(path))


def test_the_labels_in_the_configuration_are_known():
    assert read_labels("config/profile_labels.tsv").height == 234


def test_the_analyses_need_a_build_of_this_format(tmp_path):
    config = read_config(str(write_config(tmp_path)))
    with pytest.raises(FileNotFoundError, match="run `nrtqc-diff build`"):
        published_profiles(config)
    out = tmp_path / "out"
    out.mkdir()
    (out / "catalog.json").write_text(json.dumps({"data_format": 9}))
    with pytest.raises(ValueError, match="data format 9"):
        published_profiles(config)
    (out / "catalog.json").write_text(
        json.dumps({"data_format": DATA_FORMAT, "regions": []})
    )
    with pytest.raises(ValueError, match="has no dataset one"):
        published_profiles(config)
