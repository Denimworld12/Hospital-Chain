"""node/data.py: the schema contract, the mapping layer, `validate`, and how the node trains on what it accepts."""

import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from node import data
from node.engines import node_spec
from node.qgadmm.model_spec import get_spec
from node.trainer import FEATURE_NAMES, LocalTrainer, featurize, load_slice

ROOT = Path(__file__).resolve().parents[2]
SLICES = ROOT / "data" / "slices"
HEADER = "age,sex,cp,trestbps,chol,fbs,restecg,thalach,exang,oldpeak,target"


def test_every_shipped_slice_validates(capsys):
    for f in sorted(SLICES.glob("hospital-*.csv")):
        rep = data.validate(f)
        assert rep.ok and rep.usable == rep.rows and not rep.errors, f.name
        assert data.main(["validate", str(f)]) == 0
    # the only flags: two Budapest cholesterol readings outside the usual 100..600 mg/dl (kept for training)
    assert data.validate(SLICES / "hospital-b.csv").warnings == {
        "chol: below usual 100 mg/dl, serum cholesterol": 1, "chol: above usual 600 mg/dl, serum cholesterol": 1}
    assert "usable for training" in capsys.readouterr().out


def test_the_report_names_each_problem_and_skips_only_unusable_rows(tmp_path, capsys):
    good = "54,1,4,140,239,0,0,160,0,1.2,1"
    rows = [good] * 20 + [
        "54,1,4,140,239,0,0,160,0,1.2,0",   # fine, the other label
        "54,1,4,140,,0,0,160,0,1.2,0",      # chol missing
        "54,1,7,140,239,0,0,160,0,1.2,0",   # cp code 7 does not exist
        "54,1,4,140,6.2,0,0,160,0,1.2,0",   # chol in mmol/l: beyond the hard limit
        "19,1,4,140,239,0,0,160,0,1.2,0",   # age below the usual range: kept, flagged
        "54,1,4,abc,239,0,0,160,0,1.2,0",   # not a number
    ]
    f = tmp_path / "export.csv"
    f.write_text(HEADER + "\n" + "\n".join(rows) + "\n")
    rep = data.validate(f)
    assert (rep.rows, rep.usable) == (26, 22) and rep.ok
    low_chol = "chol: below hard limit 40 mg/dl, serum cholesterol (wrong unit?)"
    assert rep.errors == {"chol: missing": 1, "cp: code not in [1, 2, 3, 4]": 1, low_chol: 1,
                          "trestbps: not a number": 1}
    assert rep.warnings == {"age: below usual 20 years": 1}
    assert rep.labels == {"1": 20, "0": 2}
    assert rep.examples[low_chol] == 25
    assert data.main(["validate", str(f), "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] and out["usable"] == 22 and out["schema"] == data.schema_id()
    # the node trains on exactly the usable rows
    t = LocalTrainer(f, test_fraction=0.25, seed=7, learning_rate=0.005, local_epochs=2)
    assert (t.n_patients, t.n_skipped) == (22, 4)


def test_a_file_without_both_labels_or_enough_rows_is_not_usable(tmp_path):
    f = tmp_path / "one-label.csv"
    f.write_text(HEADER + "\n" + "\n".join(["54,1,4,140,239,0,0,160,0,1.2,1"] * 30) + "\n")
    assert not data.validate(f).ok and data.main(["validate", str(f)]) == 1
    f.write_text(HEADER + "\n" + "\n".join(["54,1,4,140,239,0,0,160,0,1.2,1", "54,1,4,140,239,0,0,160,0,1.2,0"]) + "\n")
    assert not data.validate(f).ok
    assert data.main(["validate", str(tmp_path / "missing.csv")]) == 2


def test_a_mapping_renames_columns_and_recodes_values(tmp_path):
    src = (SLICES / "hospital-a.csv").read_text().splitlines()
    head = src[0].replace("age", "Age (years)").replace("sex", "Gender").replace("target", "Diagnosis")
    body = [";".join("female" if i == 1 and v == "0" else "male" if i == 1 else v for i, v in enumerate(r.split(",")))
            for r in src[1:]]
    export = tmp_path / "export.csv"
    export.write_text(head.replace(",", ";") + "\n" + "\n".join(body) + "\n")  # a semicolon export, its own codes
    m = tmp_path / "map.yaml"
    m.write_text("columns:\n  age: Age (years)\n  sex: Gender\n  target: Diagnosis\n"
                 "values:\n  sex: {male: 1, female: 0}\n")
    with pytest.raises(ValueError, match="no column"):
        data.read_rows(export)
    assert data.validate(export, data.Mapping.load(m)).usable == 303
    # read through the mapping, the export gives exactly the features of the original file
    X0, y0 = featurize(load_slice(SLICES / "hospital-a.csv"))
    X1, y1 = featurize(data.read_rows(export, data.Mapping.load(m)))
    np.testing.assert_array_equal(X0, X1)
    np.testing.assert_array_equal(y0, y1)
    bad = tmp_path / "bad.yaml"
    bad.write_text("columns: {weight: Weight}\n")
    with pytest.raises(ValueError, match="not schema columns"):
        data.Mapping.load(bad)


def test_the_node_spec_binds_the_data_schema():
    spec = node_spec()
    assert spec.features == tuple(FEATURE_NAMES) and spec.schema == data.schema_id()
    assert spec.hash(15) != get_spec().hash(15)  # a node with another schema is a different model on the wire
    assert node_spec("mlp").hash(15) != spec.hash(15)
    assert data.schema_id().startswith("uci-heart-v1:") and data.schema_id() == data.schema_id()


def test_schema_command_lists_every_column(capsys):
    assert data.main(["schema"]) == 0
    out = capsys.readouterr().out
    assert all(c.name in out for c in data.schema()) and "mg/dl" in out


def test_an_unquoted_yes_no_mapping_is_rejected_and_the_quoted_one_maps(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("values:\n  fbs: {Yes: 1, No: 0}\n")
    with pytest.raises(ValueError, match="quote"):
        data.Mapping.load(bad)
    good = tmp_path / "good.yaml"
    good.write_text("values:\n  fbs: {\"Yes\": 1, \"No\": 0}\n  cp: {1: 1}\n")
    m = data.Mapping.load(good)
    row = {"fbs": "Yes", "cp": "1"}
    assert m.apply(row)["fbs"] == "1" and m.apply({"fbs": "No"})["fbs"] == "0" and m.apply(row)["cp"] == "1"


def test_empty_and_header_only_files_are_named_and_quoted_newlines_stay_one_row(tmp_path):
    f = tmp_path / "e.csv"
    f.write_text("")
    with pytest.raises(ValueError, match="empty file"):
        data.read_rows(f)
    f.write_text(HEADER + "\n")
    with pytest.raises(ValueError, match="no data rows"):
        data.read_rows(f)
    f.write_text('note,' + HEADER + '\n"two\nlines",54,1,4,140,239,0,0,160,0,1.2,1\n')
    rows = data.read_rows(f)
    assert len(rows) == 1 and rows[0]["age"] == "54"


def write(tmp_path, rows, header=HEADER, name="export.csv", sep=","):
    f = tmp_path / name
    f.write_text(header.replace(",", sep) + "\n" + "\n".join(r.replace(",", sep) for r in rows) + "\n")
    return f


GOOD = ["54,1,4,140,239,0,0,160,0,1.2,1"] * 20 + ["61,0,3,130,250,0,1,150,1,0.4,0"] * 3


def test_validate_never_echoes_a_cell_value(tmp_path, capsys):
    """A mis-mapped name column or a stray value must not show up in the report, its JSON or an exception."""
    f = write(tmp_path, GOOD + ["John Smith,1,4,140,239,0,0,160,0,1.2,1", "54,1,9,987654,239,0,0,160,0,1.2,0",
                                "54,1,4,140,7.77,0,0,160,0,1.2,0", "54,1,4,140,799.5,0,0,160,0,1.2,0",
                                "54,1,4,140,239,0,0,160,0,6.66,0"])
    for argv in (["validate", str(f)], ["validate", str(f), "--json"]):
        data.main(argv)
        out = capsys.readouterr()
        for secret in ("John", "Smith", "987654", "7.77", "799.5", "6.66"):
            assert secret not in out.out + out.err, (argv, secret)
    rep = data.validate(f)
    assert rep.errors["age: not a number"] == 1 and rep.examples["age: not a number"] == 25
    assert "trestbps: above hard limit 260 mm Hg, resting systolic (wrong unit?)" in rep.errors
    assert "chol: above usual 600 mg/dl, serum cholesterol" in rep.warnings
    single = write(tmp_path, ["John Smith,1,4,140,239,0,0,160,0,1.2,1"] * 30, name="single.csv")
    with pytest.raises(data.DataNotUsable) as exc:
        LocalTrainer(single, test_fraction=0.25, seed=7, learning_rate=0.005, local_epochs=2)
    assert "John" not in str(exc.value) and "0 usable rows" in str(exc.value)


@pytest.mark.parametrize("rows, why", [
    (["54,1,4,140,239,0,0,160,0,1.2,1"] * 30, "labels 0: 0, 1: 30"),  # one label only
    (GOOD[:4] + GOOD[-2:], "6 usable rows"),  # too few rows
    (GOOD[:21], "labels 0: 1, 1: 20"),  # one row of a label: no stratified split
    (["x,1,4,140,239,0,0,160,0,1.2,1"] * 30, "0 usable rows"),  # nothing usable
])
def test_the_node_does_not_start_on_data_validate_rejects(tmp_path, rows, why):
    f = write(tmp_path, rows)
    assert not data.validate(f).ok and data.main(["validate", str(f)]) == 1
    with pytest.raises(data.DataNotUsable, match=why):
        LocalTrainer(f, test_fraction=0.25, seed=7, learning_rate=0.005, local_epochs=2)


def test_common_export_quirks_are_read_or_named(tmp_path):
    # semicolons with decimal commas, a header with stray spaces and capitals, Windows-1252 text in an extra column
    f = tmp_path / "eu.csv"
    head = "Note; Age ;SEX;cp;trestbps;chol;fbs;restecg;thalach;exang;oldpeak;target"
    body = ["caf\xe9;" + r.replace(",", ";").replace("1.2", "1,2").replace("0.4", "0,4") for r in GOOD]
    f.write_bytes((head + "\n" + "\n".join(body) + "\n").encode("cp1252"))
    rows = data.read_rows(f)
    assert len(rows) == 23 and rows[0]["oldpeak"] == "1.2" and rows[0]["age"] == "54"
    assert data.validate(f).usable == 23
    assert data.validate(write(tmp_path, GOOD, name="tab.tsv", sep="\t")).usable == 23
    with pytest.raises(ValueError, match=r"\['age'\] more than once"):
        data.read_rows(write(tmp_path, GOOD, header=HEADER.replace("sex", "AGE"), name="dupe.csv"))
    # UCI-style 0-4 severity labels: rows with 2-4 are skipped, and the report says how to map them
    rep = data.validate(write(tmp_path, GOOD + ["54,1,4,140,239,0,0,160,0,1.2,3"] * 4, name="sev.csv"))
    assert rep.errors == {"target: code not in [0, 1]": 4} and '"2": 1' in rep.text()


def test_a_malformed_mapping_is_a_clear_error(tmp_path):
    for body, why in (("- age: Age\n", "only `columns:` and `values:`"), ("columns: [age]\n", "must each map"),
                      ("columns: {age: }\n", "must name one column"), ("values: {sex: [M, F]}\n", "must map"),
                      ("values: {sex: {M: null}}\n", "quote it")):
        m = tmp_path / "m.yaml"
        m.write_text(body)
        with pytest.raises(ValueError, match=why):
            data.Mapping.load(m)
        assert data.main(["validate", str(SLICES / "hospital-a.csv"), "--mapping", str(m)]) == 2


def test_a_rare_label_is_flagged():
    rep = data.Report(rows=100, usable=100, labels={"0": 97, "1": 3})
    assert rep.imbalanced and "one label is rare" in rep.text() and rep.ok
    assert not data.Report(rows=100, usable=100, labels={"0": 60, "1": 40}).imbalanced


def test_changing_the_schema_changes_the_wire_hash():
    spec = node_spec()
    assert replace(spec, schema="uci-heart-v1:0000000000000000").hash(15) != spec.hash(15)
    assert replace(spec, features=tuple(reversed(spec.features))).hash(15) != spec.hash(15)


FAKE = ("Zebulon", "Quixote", "MRN99812", "31337", "8675309")


def leaks(capsys, caplog, call):
    """Everything a failing read can show: the return code, stdout, stderr, log records and the exception."""
    import logging
    import traceback
    shown = []
    with caplog.at_level(logging.DEBUG):
        try:
            shown.append(str(call()))
        except Exception:  # noqa: BLE001 - the traceback text is what reaches a container log
            shown.append(traceback.format_exc())
    out = capsys.readouterr()
    shown += [out.out, out.err, caplog.text]
    caplog.clear()
    text = "\n".join(shown).casefold()
    return [v for v in FAKE if v.casefold() in text]


def test_no_read_error_echoes_a_cell_value(tmp_path, capsys, caplog):
    """Headerless exports (UCI's own processed.*.data) make line 1 a patient: no error may show its values."""
    patient = "Zebulon,Zebulon,MRN99812,MRN99812,31337,31337,8675309,8675309,Quixote,Quixote,1"
    cases = {
        "headerless.csv": "\n".join([patient] * 25) + "\n",
        "headerless-numeric.csv": "\n".join(["31337,31337,1,145,233,1,2,150,0,2.3,0"] * 25) + "\n",
        "dupes.csv": "age,Zebulon,Zebulon,sex,cp,trestbps,chol,fbs,restecg,thalach,exang,oldpeak,target\n"
                     + "54,1,1,1,4,140,239,0,0,160,0,1.2,1\n",
        "huge.csv": HEADER + "\n" + "54,1,4,140,239,0,0,160,0,1.2,\"Zebulon" + "x" * 200_000 + "\"\n",
        "bytes.csv": None,
    }
    for name, body in cases.items():
        f = tmp_path / name
        if body is None:  # not UTF-8, and 0x81 is undefined in Windows-1252
            f.write_bytes((HEADER + "\n").encode() + b"54,1,4,140,239,0,0,160,0,\x81Zebulon,1\n")
        else:
            f.write_text(body)
        assert data.main(["validate", str(f)]) in (1, 2), name  # not usable or not readable, never a traceback
        capsys.readouterr()
        for call in (lambda: data.main(["validate", str(f)]), lambda: data.main(["validate", str(f), "--json"]),
                     lambda: data.read_rows(f),
                     lambda: LocalTrainer(f, test_fraction=0.25, seed=7, learning_rate=0.005, local_epochs=2)):
            assert leaks(capsys, caplog, call) == [], name
    with pytest.raises(ValueError, match="is it a header row"):
        data.read_rows(tmp_path / "headerless.csv")
    with pytest.raises(ValueError, match=r"cannot be read as CSV near line 2"):
        data.read_rows(tmp_path / "huge.csv")
    # a real duplicate of a schema column is still named, with its positions
    with pytest.raises(ValueError, match=r"\['age'\] more than once \(columns \[1, 2\]\)"):
        data.read_rows(write(tmp_path, GOOD, header="AGE," + HEADER, name="dupe-age.csv"))
