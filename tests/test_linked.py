"""ctddump's links and level marks (0.43 on): what is compared, and the tables."""

import json
import math

import polars as pl
from test_duplicates import _one_dataset_config

from nrtqc_diff.build import build_site_data
from nrtqc_diff.config import BuildConfig, DataModeSpec, DatasetSpec, VariableSpec
from nrtqc_diff.flags import NO_INPUT_FLAG, status_expression
from nrtqc_diff.linked import (
    bad_value_table,
    link_counts,
    link_profiles,
    linked_table,
    pair_table,
    prepare,
    repeated_tables,
    without_missing_values,
)
from nrtqc_diff.reports import duplicate_kept, duplicate_kind_tables

TEMP = VariableSpec(
    "temp", "Temperature", "temp_qc", "temp_nrt_flag", bad_flag_values=[3, 4]
)
LABELS = [pl.lit("one").alias("dataset_id")]


def _profile(platform, number, temps, temp_qc, nrt, **marks):
    """One profile, a level per entry of ``temps``."""
    n = len(temps)
    rows = {
        "platform_code": [platform] * n,
        "profile_no": [number] * n,
        "observation_no": list(range(1, n + 1)),
        "pres": [5.0 * (i + 1) for i in range(n)],
        "temp": temps,
        "temp_qc": temp_qc,
        "temp_nrt_flag": nrt,
        "temp_qc_spike": nrt,
        "qc_impossible_date": [1] * n,
        "temp_dm": ["R"] * n,
        "longitude": [20.0] * n,
        "latitude": [58.0] * n,
        "is_dup": [marks.get("is_dup", False)] * n,
        "dup_group": [marks.get("group")] * n,
        "dup_reason": [marks.get("reason", "")] * n,
        "dup_keep": [marks.get("keep", True)] * n,
        "obs_dup": marks.get("obs_dup", [""] * n),
        "bad_value": marks.get("bad_value", [""] * n),
    }
    return pl.DataFrame(
        rows,
        schema_overrides={
            "temp": pl.Float32,
            "temp_qc": pl.Utf8,
            "dup_group": pl.UInt32,
            "profile_no": pl.UInt32,
        },
    )


def _frame():
    nan = math.nan
    return pl.concat(
        [
            # Flagged only where the value is missing: Sea-Bird's marker.
            _profile(
                "MARK",
                1,
                [nan, nan, 8.0],
                ["4", "4", "1"],
                [1, 4, 1],
                bad_value=["temp", "temp", ""],
            ),
            # Flagged good where the value is missing, bad where it is not.
            _profile("GOOD", 1, [None, 9.0, 8.0], ["1", "1", "1"], [1, 4, 1]),
            # A group of two linked by values: the first stands for it.
            _profile(
                "KEEP",
                1,
                [10.0, 9.0, 8.0],
                ["1", "4", "1"],
                [1, 1, 1],
                is_dup=True,
                group=7,
                reason="values",
                keep=True,
                obs_dup=["", "pres", "copy"],
            ),
            _profile(
                "ALIAS",
                1,
                [10.0, 9.0, 8.0],
                ["1", "4", "1"],
                [1, 1, 1],
                is_dup=True,
                group=7,
                reason="values",
                keep=False,
            ),
        ]
    )


def test_a_level_without_a_value_has_its_flags_set_aside():
    out = without_missing_values(_frame().lazy(), [TEMP]).collect()
    mark = out.filter(pl.col("platform_code") == "MARK")
    assert mark["temp_qc"].to_list() == [None, None, "1"]
    assert mark["temp_nrt_flag"].to_list() == [None, None, 1]
    assert mark["temp_qc_spike"].to_list() == [None, None, 1]
    # A test of the whole profile is not the variable's.
    assert mark["qc_impossible_date"].to_list() == [1, 1, 1]
    statuses = out.select(status_expression(TEMP))["temp_status"]
    assert statuses[0] == NO_INPUT_FLAG and statuses[3] == NO_INPUT_FLAG


def test_prepare_leaves_out_linked_profiles_not_standing_for_their_group():
    out = prepare(_frame().lazy(), [TEMP]).collect()
    assert "ALIAS" not in out["platform_code"].to_list()
    assert "KEEP" in out["platform_code"].to_list()
    # An input from before ctddump 0.43 passes unchanged.
    old = _frame().drop("is_dup", "dup_keep")
    assert prepare(old.lazy(), [TEMP], missing=False).collect().height == old.height


def test_the_build_compares_each_group_once_and_counts_the_marks(tmp_path):
    path = tmp_path / "input.parquet"
    _frame().sort("platform_code", "profile_no", "observation_no").write_parquet(path)
    config = BuildConfig(
        title="T",
        data_dir=str(tmp_path / "out"),
        variables=[TEMP],
        data_mode=DataModeSpec(columns=["temp_dm"]),
        datasets=[DatasetSpec("one", "R", "P", "One", str(path))],
    )
    catalog = build_site_data(config)
    profiles = pl.read_parquet(tmp_path / "out" / "profiles.parquet")
    # MARK was flagged only where it has no value; ALIAS is left out.
    assert sorted(profiles["platform_code"].to_list()) == ["GOOD", "KEEP"]
    keep = profiles.filter(pl.col("platform_code") == "KEEP").row(0, named=True)
    assert keep["dup_reason"] == "values"
    assert keep["n_dup_left_out"] == 1
    assert (keep["n_obs_dup_copy"], keep["n_obs_dup_pres"]) == (1, 1)
    good = profiles.filter(pl.col("platform_code") == "GOOD").row(0, named=True)
    assert good["dup_reason"] is None and good["n_dup_left_out"] is None
    assert good["temp_n_no_input_flag"] == 1

    entry = catalog["regions"][0]["products"][0]["datasets"][0]
    assert entry["links"] == {
        "n_profiles_linked": 2,
        "n_profiles_left_out": 1,
        "n_observations_left_out": 3,
    }
    assert entry["values_missing"] == {"temp": 3, "bad_value": 2}
    assert entry["n_profiles_total"] == 3
    written = json.loads((tmp_path / "out" / "catalog.json").read_text())
    assert written["links"]["left_out_column"] == "n_dup_left_out"


def test_the_linked_tables():
    frame = _frame()
    links = link_profiles(frame.lazy())
    assert link_counts(links)["n_profiles_left_out"] == 1
    table = linked_table(links, LABELS)
    assert table.select(
        "dup_reason", "n_linked", "n_kept", "n_left_out", "n_obs_left_out", "n_groups"
    ).rows() == [("values", 2, 1, 1, 3, 1)]
    assert table.columns[0] == "dataset_id"

    repeated = repeated_tables(prepare(frame.lazy(), [TEMP]), LABELS)
    assert repeated["levels_repeated"].select("kind", "n_obs").rows() == [
        ("copy", 1),
        ("pres", 1),
    ]
    assert repeated["levels_repeated_platforms"]["platform_code"].to_list() == ["KEEP"]

    marker = bad_value_table(
        prepare(frame.lazy(), [TEMP], missing=False), [TEMP], LABELS
    )
    assert marker.select(
        "platform_code", "variable", "input_flag", "n_obs", "n_profiles"
    ).rows() == [("MARK", "temp", "4", 2, 1)]


def test_the_pairs_by_reason(tmp_path):
    path = tmp_path / "src.pairs.tsv"
    path.write_text(
        "dup_group\treason\tkept\tdropped\ttemp_qc_diff\tpsal_qc_diff\tpres_qc_diff\n"
        "1\tcopy\ta\tb\t2\t0\t0\n"
        "2\tvalues\ta\t\t0\t0\t0\n"
        "3\tvalues\tb\t\t0\t1\t0\n",
        encoding="utf-8",
    )
    table = pair_table(str(path), LABELS)
    assert table.select(
        "reason",
        "n_pairs",
        "n_dropped",
        "n_temp_qc_differ",
        "n_psal_qc_differ",
        "n_qc_differ",
    ).rows() == [
        ("copy", 1, 1, 1, 0, 1),
        ("values", 2, 0, 0, 1, 1),
    ]
    assert pair_table(str(tmp_path / "none.tsv"), LABELS) is None


def _write_list(folder, output_members):
    """A 0.43.1 ``dups.tsv`` of one group of three, two dropped by key."""
    (folder / "src.dups.tsv").write_text(
        "dup_group\tplatform_code\tprofile_no\tn_obs\tdup_reason\tdup_keep\tdup_drop\n"
        "1\tA\t1\t3\tkey\ttrue\tfalse\n"
        "1\tA\t2\t3\tkey\tfalse\ttrue\n"
        "1\tB\t1\t3\tvalues\tfalse\tfalse\n",
        encoding="utf-8",
    )
    pl.DataFrame(
        {
            "platform_code": ["A", "A", "B"],
            "profile_no": [1, 2, 1],
            "observation_no": [1, 1, 1],
            "is_dup": [True, True, True],
        },
        schema_overrides={"profile_no": pl.UInt32},
    ).write_parquet(folder / "src.parquet")
    platforms, numbers = zip(*output_members)
    pl.DataFrame(
        {"platform_code": list(platforms), "profile_no": list(numbers)},
        schema_overrides={"profile_no": pl.UInt32},
    ).write_parquet(folder / "out.parquet")


def test_the_members_kept_are_checked_against_what_the_list_drops(tmp_path):
    cases = {
        "as_listed": [("A", 1), ("B", 1)],
        "kept_missing": [("A", 1)],
        "dropped_present": [("A", 1), ("A", 2), ("B", 1)],
    }
    for expected, members in cases.items():
        _write_list(tmp_path, members)
        kept = duplicate_kept(
            str(tmp_path / "src.dups.tsv"),
            str(tmp_path / "src.parquet"),
            str(tmp_path / "out.parquet"),
        )
        assert kept["kept_by"].to_list() == [expected]


def test_a_group_loses_only_the_members_dropped(tmp_path):
    _write_list(tmp_path, [("A", 1), ("B", 1)])
    tables = duplicate_kind_tables(_one_dataset_config(tmp_path), str(tmp_path))
    kinds = tables["conversion_dup_kinds"]
    assert kinds.select("kind", "n_groups", "n_profiles", "n_removed").rows() == [
        ("both", 1, 3, 1)
    ]
