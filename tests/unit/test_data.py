"""node/data.py: the schema contract, the mapping layer, `validate`, and how the node trains on what it accepts."""

import json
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
    # the only flags: two Budapest cholesterol readings below the usual 100 mg/dl (kept for training)
    assert data.validate(SLICES / "hospital-b.csv").warnings == {"chol: outside usual range": 2}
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
    assert rep.errors == {"chol: missing": 1, "cp: unknown code": 1, "chol: beyond limits": 1,
                          "trestbps: not a number": 1}
    assert rep.warnings == {"age: outside usual range": 1}
    assert rep.labels == {"1": 20, "0": 2}
    assert "line 25" in rep.examples["chol: beyond limits"] and "wrong unit" in rep.examples["chol: beyond limits"]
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
