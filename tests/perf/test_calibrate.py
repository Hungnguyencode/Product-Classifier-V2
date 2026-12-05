import csv
import json

import pytest

from product_classifier.fast_v2.router import RouterConfig, RouterError
from verification.perf.calibrate import build_record, main, wilson_lower


def synthetic(n_fix_routed, n_per_routed=0, split="test", start=0):
    shadow, truth, i = {}, {}, start
    for _ in range(n_fix_routed):
        shadow[i], truth[i] = {"row_index": i, "router": "routed_fix", "qwen": "FIX"}, ("FIX", split)
        i += 1
    for _ in range(n_per_routed):
        shadow[i], truth[i] = {"row_index": i, "router": "routed_fix", "qwen": "FIX"}, ("PER", split)
        i += 1
    return shadow, truth, i


def both(cal=(300, 0), test=(500, 0)):  # 99% lower bound needs >= ~385 error-free routed test rows.
    s1, t1, nxt = synthetic(*cal, split="calibration")
    s2, t2, _ = synthetic(*test, split="test", start=nxt)
    return {**s1, **s2}, {**t1, **t2}


def test_wilson_lower_bound_is_conservative():
    assert wilson_lower(0, 0) == 0.0
    assert wilson_lower(100, 100) < 1.0 and wilson_lower(990, 1000) < 0.99


def test_validated_requires_every_gate_and_a_named_approver():
    shadow, truth = both()
    unapproved = build_record(shadow, truth)
    assert unapproved["gates"]["approver_named"] is False and unapproved["calibration"]["validated"] is False
    approved = build_record(shadow, truth, approved_by="PO")
    assert approved["calibration"]["validated"] is True
    RouterConfig(mode="active", calibration=approved["calibration"])  # Accepted by the router's own validation.


def test_one_harmful_miss_on_the_held_out_split_blocks_activation():
    shadow, truth = both(test=(150, 3))  # 3 routed rows are really PER.
    record = build_record(shadow, truth, approved_by="PO")
    assert record["test_split"]["routed_but_human_PER"] == 3
    assert record["gates"]["test_precision_lower_bound"] is False and record["calibration"]["validated"] is False
    with pytest.raises(RouterError):
        RouterConfig(mode="active", calibration=record["calibration"])


def test_too_few_routed_rows_and_cli_exit_code(tmp_path):
    shadow, truth = both(test=(20, 0))
    assert build_record(shadow, truth, approved_by="PO")["gates"]["test_routed_count"] is False
    (tmp_path / "s.jsonl").write_text("\n".join(json.dumps(v) for v in shadow.values()), encoding="utf-8")
    with (tmp_path / "t.csv").open("w", newline="", encoding="utf-8") as stream:
        out = csv.writer(stream)
        out.writerow(["row_index", "label", "split"])
        out.writerows([i, label, split] for i, (label, split) in truth.items())
    code = main(["--shadow", str(tmp_path / "s.jsonl"), "--truth", str(tmp_path / "t.csv"), "--out", str(tmp_path / "o.json"),
                 "--approved-by", "PO"])
    assert code == 2 and json.loads((tmp_path / "o.json").read_text())["calibration"]["validated"] is False
