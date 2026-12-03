"""scripts/extract_examples.py: the example records, before the merge."""

import importlib.util
import os

import polars as pl

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(os.path.dirname(HERE), "scripts", "extract_examples.py")
EXAMPLES = os.path.join(os.path.dirname(HERE), "config", "examples.tsv")

spec = importlib.util.spec_from_file_location("extract_examples", SCRIPT)
extract_examples = importlib.util.module_from_spec(spec)
spec.loader.exec_module(extract_examples)


def _write_source(convert):
    """One file holding a record that goes down, back up and down again (1),
    a record that repeats a level (2), and another platform's record."""
    rows = []
    for no, pres in [(1, [1, 2, 3, 1, 2, 3]), (2, [1, 2, 2, 3]), (3, [5, 6])]:
        for i, p in enumerate(pres):
            rows.append(
                {
                    "platform_code": "OTHER" if no == 3 else "AAA",
                    "profile_no": no,
                    "observation_no": i + 1,
                    "pres": float(p),
                    "temp": 10.0 - (p if no != 2 else (2 if p == 2 else p)),
                    "psal": 35.0,
                    "direction": "D",
                }
            )
    folder = os.path.join(convert, "ar", "gl")
    os.makedirs(folder)
    pl.DataFrame(rows).write_parquet(os.path.join(folder, "GL_PR_CT_AAA.parquet"))


def _examples(tmp_path, src="1,2"):
    path = tmp_path / "examples.tsv"
    pl.DataFrame(
        {
            "example_id": ["E01", "E02"],
            "topic": ["pressure_order", "duplicates"],
            "case": ["stored_two_passes", "missing_file"],
            "dataset_id": ["ar_gl", "cora_mo"],
            "ctddump_stem": ["nrt_ar_gl", "cora_mo"],
            "platform_code": ["AAA", "BBB"],
            "profile_no": ["7", "8"],
            "profile_timestamp": ["2000-01-01 00:00:00"] * 2,
            "filename": ["GL_PR_CT_AAA", "CO_X_PR_CT"],
            "src_profile_nos": [src, "4"],
            "status": ["candidate"] * 2,
            "note": ["", ""],
        }
    ).write_csv(path, separator="\t")
    return str(path)


def test_the_records_come_out_in_stored_order(tmp_path):
    convert = str(tmp_path / "convert")
    _write_source(convert)
    qc = tmp_path / "qc.parquet"
    pl.DataFrame(
        {"platform_code": ["AAA"] * 2, "profile_no": [7, 7], "observation_no": [2, 1]}
    ).write_parquet(qc)
    out = str(tmp_path / "out")
    code = extract_examples.main(
        [
            "--examples", _examples(tmp_path),
            "--convert", convert,
            "--out", out,
            "--qc", f"ar_gl={qc}",
        ]
    )  # fmt: skip
    # The second example's file is not there.
    assert code == 1
    source = pl.read_csv(os.path.join(out, "E01_AAA_7.source.csv"))
    assert source["profile_no"].to_list() == [1] * 6 + [2] * 4
    assert source["pres"].to_list()[:6] == [1, 2, 3, 1, 2, 3]
    assert pl.read_csv(os.path.join(out, "E01_AAA_7.qc.csv"))[
        "observation_no"
    ].to_list() == [1, 2]
    summary = pl.read_csv(os.path.join(out, "summary.tsv"), separator="\t")
    first = summary.filter(pl.col("src_profile_no") == 1).row(0, named=True)
    assert (first["n_levels"], first["n_steps_up"], first["pres_max"]) == (6, 1, 3.0)
    second = summary.filter(pl.col("src_profile_no") == 2).row(0, named=True)
    assert (second["n_repeated_pres"], second["n_repeated_levels"]) == (1, 1)
    assert second["direction"] == "D"
    missing = summary.filter(pl.col("example_id") == "E02")
    assert missing["found"].to_list() == [False]


def test_the_list_is_complete_and_points_at_known_products():
    examples = extract_examples.read_examples(EXAMPLES)
    assert examples["example_id"].is_unique().all()
    assert set(examples["ctddump_stem"]) <= set(extract_examples.STEM_DIRS)
    for column in (
        "platform_code",
        "profile_no",
        "filename",
        "src_profile_nos",
        "note",
    ):
        assert examples[column].null_count() == 0
    # Every source record number is a number.
    for value in examples["src_profile_nos"]:
        assert all(part.isdigit() for part in value.split(","))
