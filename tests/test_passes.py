"""The tables of the Merged passes and upcasts page."""

import polars as pl
import yaml

from nrtqc_diff.config import read_config
from nrtqc_diff.passes import (
    dive_climb_pairs,
    markpass_measures,
    markpass_settings,
    pass_flag_tables,
    pass_platform_table,
    pass_profile_table,
    pass_severity_table,
)
from nrtqc_diff.reports import upcast_settings

LABELS = {"region": "R", "product": "P", "label": "L"}


def _config(tmp_path, reports=None):
    path = tmp_path / "c.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "variables": [
                    {"name": "temp", "flag": "temp_qc", "nrt_flag": "temp_nrt"}
                ],
                "data_mode": {"columns": ["temp_dm"]},
                "datasets": [
                    {
                        "id": "a",
                        "region": "R",
                        "product": "P",
                        "path": "a",
                        "source": "nrt_a",
                    }
                ],
                "analyses": {"out_dir": "out"},
            }
        ),
        encoding="utf-8",
    )
    return read_config(str(path))


def _profiles():
    """A dive (D:1) and its climb (D:2), a merged profile, and a downcast."""
    return pl.DataFrame(
        {
            "dataset_id": ["a"] * 4,
            **{k: [v] * 4 for k, v in LABELS.items()},
            "platform_code": ["D", "D", "M", "N"],
            "profile_no": [1, 2, 1, 1],
            "profile_timestamp": [
                "2020-01-01 00:00:00",
                "2020-01-01 00:00:00",
                "2020-01-02 00:00:00",
                "2020-01-03 00:00:00",
            ],
            "longitude": [5.0, 5.0, 6.0, 7.0],
            "latitude": [40.0] * 4,
            "cast_pass": ["down", "up", "mixed", "down"],
            "mixed_by": ["", "", "stored+zigzag", ""],
            "n_obs": [4, 6, 4, 4],
            "land": [False, False, False, False],
            "data_mode": ["nrt"] * 4,
        }
    )


def test_profiles_and_platforms_are_counted_by_pass():
    profiles = _profiles()
    table = pass_profile_table(profiles)
    rows = {(r["cast_pass"], r["mixed_by"]): r for r in table.iter_rows(named=True)}
    assert rows[("down", "")]["n_profiles"] == 2
    assert rows[("down", "")]["n_platforms"] == 2
    assert rows[("mixed", "stored+zigzag")]["n_obs"] == 4
    assert table["cast_pass"].to_list() == ["down", "up", "mixed"]
    platforms = pass_platform_table(profiles)
    by = {r["platform_code"]: r for r in platforms.iter_rows(named=True)}
    assert set(by) == {"D", "M"}
    assert (by["M"]["n_mixed"], by["M"]["n_stored"], by["M"]["n_repeat"]) == (1, 1, 0)
    assert by["D"]["n_up"] == 1 and by["D"]["n_profiles"] == 2
    # Without ctddump's marks there is nothing to count.
    unmarked = profiles.with_columns(pl.lit(None, pl.Utf8).alias("cast_pass"))
    assert pass_profile_table(unmarked).height == 0
    # Before 0.42 there are no severities either.
    assert by["M"]["n_error"] == 0
    assert pass_severity_table(profiles).height == 0


def test_errors_and_warnings_are_counted_by_reason():
    """ctddump 0.42's severity and reason: every mixed profile an error,
    counted per reason as written; a platform counts its errors."""
    profiles = _profiles().with_columns(
        pl.Series("pass_severity", [None, "warning", "error", None]),
        pl.Series("pass_reason", [None, "up_unmarked", "no_variable", None]),
    )
    table = pass_severity_table(profiles)
    assert table.select("pass_severity", "cast_pass", "pass_reason").rows() == [
        ("error", "mixed", "no_variable"),
        ("warning", "up", "up_unmarked"),
    ]
    assert table["n_profiles"].to_list() == [1, 1]
    platforms = pass_platform_table(profiles)
    by = {r["platform_code"]: r for r in platforms.iter_rows(named=True)}
    assert (by["M"]["n_error"], by["D"]["n_warning"]) == (1, 1)


def test_a_climb_is_paired_with_its_own_dive_only():
    pairs = dive_climb_pairs(_profiles())
    assert pairs.rows() == [("a", "D", 2, 1)]
    # Two downcasts at the climb's time and place: no telling which.
    twice = pl.concat(
        [
            _profiles(),
            _profiles()
            .filter(pl.col("profile_no") == 1)
            .head(1)
            .with_columns(pl.lit(9, pl.Int64).alias("profile_no")),
        ]
    )
    assert dive_climb_pairs(twice).height == 0


def test_flags_are_counted_by_pass_and_pair(tmp_path):
    config = _config(tmp_path)
    rows = []
    # (platform, profile, levels as (temp_qc, temp_nrt, density inversion,
    # pressure increasing))
    levels = {
        ("D", 1): [(1, 1, 1, 1)] * 4,
        ("D", 2): [
            (1, 4, 1, 4),
            (1, 1, 1, 1),
            (1, 1, 1, 1),
            (1, 1, 1, 1),
            (1, 1, 1, 1),
            (1, 1, 1, 1),
        ],
        ("M", 1): [(1, 4, 4, 1), (4, 4, 4, 1), (1, 1, 1, 1), (1, 1, 1, 1)],
        ("N", 1): [(1, 1, 1, 1)] * 4,
    }
    for (platform, profile), obs in levels.items():
        for i, (qc, nrt, di, pinc) in enumerate(obs):
            rows.append(
                {
                    "platform_code": platform,
                    "profile_no": profile,
                    "temp": 10.0 - i,
                    "temp_qc": qc,
                    "temp_nrt": nrt,
                    "temp_qc_density_inversion": di,
                    "qc_pressure_increasing": pinc,
                }
            )
    scan = pl.DataFrame(rows).lazy()
    profiles = _profiles()
    tables = pass_flag_tables(
        scan, profiles, dive_climb_pairs(profiles), config.datasets[0], config
    )
    status = tables["passes_status"]
    mixed = status.filter(pl.col("cast_pass") == "mixed").row(0, named=True)
    assert (mixed["n_obs"], mixed["n_nrtqclib_only"], mixed["n_agree_bad"]) == (
        4,
        1,
        1,
    )
    items = tables["passes_items"]
    di = items.filter(
        (pl.col("cast_pass") == "mixed") & (pl.col("item") == "density_inversion")
    ).row(0, named=True)
    assert (di["n_flagged"], di["n_flagged_only"]) == (2, 1)
    climb = items.filter(
        (pl.col("cast_pass") == "up") & (pl.col("item") == "pressure_increasing")
    ).row(0, named=True)
    assert climb["paired"] and climb["n_flagged"] == 1 and climb["n_obs"] == 6
    # The unpaired downcast and the paired dive are kept apart.
    downs = status.filter(pl.col("cast_pass") == "down")
    assert sorted(downs["paired"].to_list()) == [False, True]


def test_markpass_reports_are_read(tmp_path):
    reports = tmp_path / "report"
    folder = reports / "clean" / "markpass"
    folder.mkdir(parents=True)
    (folder / "nrt_a.summary.tsv").write_text(
        "upcast\trepeat_min_share\trepeat_min_levels\trepeat_min_diff\trepeat_up"
        "\tzigzag_min_offset\tzigzag_min_run\tzigzag_max_smoothness\tn_profiles"
        "\tn_down\tn_up\tn_mixed\tn_stored\tn_repeat\tn_zigzag\tn_platforms\n"
        "keep\t0.1\t5\t0.01\tfalse\t0.02\t10\t0.5\t10\t7\t2\t1\t0\t1\t1\t3\n",
        encoding="utf-8",
    )
    (folder / "nrt_a.profiles.tsv").write_text(
        "platform_code\tprofile_no\tcast_pass\tmixed_by\tn_temp\tn_repeat"
        "\tzigzag_temp_run\tzigzag_temp_smoothness\tzigzag_psal_run"
        "\tzigzag_psal_smoothness\n"
        "M\t1\tmixed\trepeat+zigzag\t100\t30\t55\t0.12\t2\t1.3\n"
        "D\t2\tup\t\t200\t0\t2\t1.1\t0\t\n",
        encoding="utf-8",
    )
    config = _config(tmp_path)
    settings = markpass_settings(config, str(reports))
    row = settings.row(0, named=True)
    assert (row["zigzag_min_run"], row["n_mixed"], row["upcast"]) == ("10", 1, "keep")
    measures = markpass_measures(config, str(reports))
    found = measures.filter(
        (pl.col("measure") == "zigzag_run")
        & (pl.col("variable") == "temp")
        & pl.col("found")
    ).row(0, named=True)
    assert (found["bin_lo"], found["n_profiles"]) == (50.0, 1)
    share = measures.filter(pl.col("measure") == "repeat_share")
    assert dict(zip(share["bin_lo"], share["n_profiles"])) == {0.3: 1, 0.0: 1}
    # The smoothness is binned only where a run of four or more was found.
    smooth = measures.filter(pl.col("measure") == "zigzag_smoothness")
    assert smooth["n_profiles"].sum() == 1
    # No markpass reports, as before ctddump 0.41.
    assert markpass_settings(config, str(tmp_path / "none")).height == 0


def test_upcast_setting_follows_markpass(tmp_path):
    # markpres writes drop (it marked the upcasts), markpass keep: the
    # upcasts were kept apart, and meta.json says so.
    reports = tmp_path / "report"
    marked = reports / "convert" / "upcast"
    marked.mkdir(parents=True)
    (marked / "nrt_a.summary.tsv").write_text(
        "upcast\tmin_upcast_levels\tmin_upcast_rise\tmin_upcast_dbar\n"
        "drop\t5\t0.5\t5\n",
        encoding="utf-8",
    )
    passes = reports / "clean" / "markpass"
    passes.mkdir(parents=True)
    (passes / "nrt_a.summary.tsv").write_text("upcast\tn_profiles\nkeep\t3\n")
    settings = upcast_settings(_config(tmp_path), str(reports))
    assert settings["a"] == {
        "upcast": "keep",
        "markpres_upcast": "drop",
        "min_upcast_levels": 5.0,
        "min_upcast_rise": 0.5,
        "min_upcast_dbar": 5.0,
    }
