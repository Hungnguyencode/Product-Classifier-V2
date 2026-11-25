import csv
import hashlib
import io
import json
import os
import re
import shutil
from concurrent.futures import Future
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from zipfile import ZipFile

import pytest
from PIL import Image

from product_classifier import checkpoint
from product_classifier.checkpoint import CheckpointStore, ResumeSeed
from product_classifier.config import V1Config
from product_classifier.dataset import load_dataset
from product_classifier.engine import run_v1
from product_classifier.media import MediaLoader
from product_classifier.notebook_assets import read_resume_seed
from tests.fixtures.synthetic.generator import write_csv_semicolon_bom

from .oracle import PRIVATE, SOURCES, run_cell
from .test_classification import FIX, PER, classifier_pair
from .test_dataset_media import FIELDS, reference_media


def signature(row):
    return hashlib.sha256(json.dumps(row, ensure_ascii=False, sort_keys=True).encode("utf8")).hexdigest()[:20]


@pytest.fixture
def dataset(tmp_path):
    rows = [
        dict(provider="Synthetic", title=f"synthetic row {i}", product_type="fixture", size="standard",
             thumbnail=f"thumb_{i}", designs=f"design_{i}")
        for i in range(6)
    ]
    rows[2] = dict(rows[2], designs="design_2 | design_2 | design_3")
    rows[4] = dict(rows[4], designs="")
    path = tmp_path / "input.csv"
    write_csv_semicolon_bom(path, rows)
    return load_dataset(path)


def record(dataset, row_index, result, **overrides):
    return dict({
        "row_index": row_index, "row_signature": signature(dataset.all_rows[row_index]),
        "dataset_hash": dataset.dataset_hash, "run_signature": V1Config().run_signature, "result": result,
    }, **overrides)


def packed(records):
    return "".join(json.dumps(rec, ensure_ascii=False) + "\n" for rec in records)


def prepare_dir(directory, records=(), *, tail=""):
    directory.mkdir(parents=True, exist_ok=True)
    checkpoint = directory / "results.jsonl"
    if records or tail:
        checkpoint.write_text(packed(records) + tail, encoding="utf8")
    return checkpoint


def legacy_store(dataset, output, image_cache, *, input_root=None, **updates):
    context = dict(
        csv=csv, os=os, json=json, datetime=datetime, timezone=timezone, OUTPUT_DIR=output,
        Path=lambda path: (input_root or output / "empty_input") if path == "/kaggle/input" else Path(path),
        SOURCE_PATH=dataset.source_path, ROWS=dataset.rows, ALL_ROWS=dataset.all_rows,
        SOURCE_FIELDS=FIELDS, dataset=dataset, DATASET_HASH=dataset.dataset_hash, RUN_SIGNATURE=V1Config().run_signature,
        row_signature=signature, image_cache=image_cache,
    )
    return run_cell("M", 17, dict(context, **updates))


def normalized_summary(path):
    result = json.loads((path / "summary.json").read_bytes())
    result.pop("output_folder")
    result.pop("updated_at_utc")
    return result


def compare_files(reference, candidate):
    assert normalized_summary(candidate) == normalized_summary(reference)
    for name in ("personalized.csv", "fixed.csv", "needs_review.csv", "failed.csv", "results.jsonl"):
        ref_file, got_file = reference / name, candidate / name
        assert got_file.is_file() == ref_file.is_file()
        if ref_file.is_file():
            assert got_file.read_bytes() == ref_file.read_bytes(), name


def v1_result(label, reason):
    return {"status": "classified" if label else "failed", "classification": label,
            "reason": reason, "review_required": bool(label),
            "details": [{"img_sha256": "shared", "label": label or "uncertain", "reason": reason}]}


def test_checkpoint_merge_and_cache_order(tmp_path, dataset):
    failed = v1_result("", "failed first")
    fixed = v1_result("fixed", "first fixed result")
    per = v1_result("personalized", "later cached result")
    working = [
        record(dataset, 0, failed), record(dataset, 1, fixed),
        record(dataset, 2, per, dataset_hash="wrong"), record(dataset, 2, per, run_signature="wrong"),
        record(dataset, 2, per, row_signature="wrong"), record(dataset, 5, "incorrect result type"),
    ]
    inputs = tmp_path / "input"
    prepare_dir(inputs / "b", [record(dataset, 1, per)])
    prepare_dir(inputs / "a", [record(dataset, 0, fixed), record(dataset, 4, failed)])
    old, new = tmp_path / "old", tmp_path / "new"
    for directory in (old, new):
        prepare_dir(directory, working, tail='{"truncated"')
    ref = legacy_store(dataset, old, {}, input_root=inputs)
    store = CheckpointStore(dataset, V1Config().run_signature, new)
    cache = {}
    store.restore(cache, input_root=inputs)
    store.export()
    assert store.results == ref["results_by_index"]
    assert cache == ref["image_cache"]
    assert store.results[1]["reason"] != cache["shared"]["reason"]
    compare_files(old, new)


def test_checkpoint_materializes_sorted_input_before_append(tmp_path, dataset):
    old, new, inputs = (tmp_path / name for name in ("old", "new", "inputs"))
    prepare_dir(inputs, [record(dataset, 3, v1_result("fixed", "C")), record(dataset, 1, v1_result("", "B"))])
    prepare_dir(old)
    prepare_dir(new)
    ref = legacy_store(dataset, old, {}, input_root=inputs)
    store = CheckpointStore(dataset, V1Config().run_signature, new)
    store.restore({}, input_root=inputs)
    result = v1_result("personalized", "appended")
    ref["checkpoint_record"](0, result)
    store.append(0, result)
    assert store.results == ref["results_by_index"]
    ref["export_rows"]()
    store.export()
    compare_files(old, new)


def test_truncated_tail_followed_by_append_preserves_v1_behavior(tmp_path, dataset):
    old, new = (tmp_path / name for name in ("old", "new"))
    for directory in (old, new):
        prepare_dir(directory, [record(dataset, 0, v1_result("fixed", "first"))], tail='{"partial":')
    ref = legacy_store(dataset, old, {})
    store = CheckpointStore(dataset, V1Config().run_signature, new)
    store.restore({})
    result = v1_result("personalized", "appended after partial tail")
    ref["checkpoint_record"](1, result)
    store.append(1, result)
    assert store.results == ref["results_by_index"]
    restored = CheckpointStore(dataset, V1Config().run_signature, new)
    restored.restore({})
    old_restart = legacy_store(dataset, old, {})
    assert restored.results == old_restart["results_by_index"]
    # The first append after a partial line fuses with that line in both implementations.
    assert 1 not in restored.results
    restored.export()
    compare_files(old, new)


def test_append_updates_memory_only_after_fsync(tmp_path, dataset, monkeypatch):
    old, new = (tmp_path / name for name in ("old", "new"))
    prepare_dir(old)
    failing_os = SimpleNamespace(replace=os.replace, fsync=Mock(side_effect=OSError("synthetic disk failure")))
    ref = legacy_store(dataset, old, {}, os=failing_os)
    store = CheckpointStore(dataset, V1Config().run_signature, new)
    monkeypatch.setattr(checkpoint, "os", failing_os)
    result = v1_result("fixed", "checkpoint write")
    for append in (ref["checkpoint_record"], store.append):
        with pytest.raises(OSError, match="synthetic disk failure"):
            append(0, result)
    assert store.results == ref["results_by_index"] == {}
    assert store.results_path.read_bytes() == (old / "results.jsonl").read_bytes()
    assert failing_os.fsync.call_count == 2


def test_resume_seed_merge_matches_notebook(tmp_path, dataset):
    old, new = (tmp_path / name for name in ("old", "new"))
    embedded = packed([
        record(dataset, 2, v1_result("fixed", "seed fixed")), record(dataset, 0, v1_result("", "seed failed")),
    ]).encode()
    working = [record(dataset, 0, v1_result("personalized", "upgrade")),
               record(dataset, 2, v1_result("personalized", "keep earlier classified")),
               record(dataset, 1, v1_result("fixed", "new row"))]
    for directory in (old, new):
        prepare_dir(directory, working, tail="{")
    config = V1Config()
    # Isolate the merge of the verified R9 cell using synthetic payload in place of the original literal.
    # Its production-scale assertion is specific to the audited embedded checkpoint.
    run_cell("R", 9, dict(
        _EMBEDDED_DATA=embedded, OUTPUT_DIR=old, ALL_ROWS=dataset.all_rows, os=os,
        DATASET_HASH=dataset.dataset_hash, RUN_SIGNATURE=config.run_signature, row_signature=signature, json=json,
    ), first=10141, last=10165, omit_lines=(10160,))
    store = CheckpointStore(dataset, config.run_signature, new)
    seed = ResumeSeed(embedded, hashlib.sha256(embedded).hexdigest(), dataset.dataset_hash, config.run_signature, 2)
    store.restore_seed(seed)
    assert store.results_path.read_bytes() == (old / "results.jsonl").read_bytes()


def test_resume_asset_is_extracted_without_executing_or_writing_private_data():
    seed = read_resume_seed(PRIVATE / SOURCES["R"][0])
    assert hashlib.sha256(seed.data).hexdigest() == seed.sha256
    assert seed.run_signature == V1Config().run_signature
    records = seed.data.splitlines()
    assert len(records) == seed.minimum_records
    assert all(json.loads(line)["dataset_hash"] == seed.dataset_hash for line in records)


class SilentBar:
    def __init__(self, **kwargs):
        self.n = 0

    def update(self, count):
        self.n += count

    def set_postfix(self, **kwargs):
        pass

    def close(self):
        pass


def deterministic_schedule(submitted, *, interrupt_after=None):
    class Executor:
        def __init__(self, *, max_workers):
            self.max_workers = max_workers

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def submit(self, function, index, row):
            submitted.append((self.max_workers, index))
            future = Future()
            try:
                future.set_result(function(index, row))
            except Exception as exc:
                future.set_exception(exc)
            return future

    attempts = 0

    def ordered(futures):
        nonlocal attempts
        for future in reversed(list(futures)):
            if attempts == interrupt_after:
                raise KeyboardInterrupt
            attempts += 1
            yield future

    return Executor, ordered


def compare_loop(dataset, old, new, mode, *, interrupt_after=None):
    # Exercise local media decode and the full store/classification path with fixture bytes.
    engine, policy, calls, _ = classifier_pair({0: FIX, 1: "malformed", 2: FIX, 3: PER, 4: FIX, 5: FIX})
    media_config = engine.config
    media = MediaLoader(media_config)
    old_media = reference_media(media_config)
    traces = ([], [])
    fetchers = ([], [])
    events = []
    progress_lines = []

    def fake_fetch(trace):
        def fetch(url):
            trace.append(url)
            color = int(url[-1])
            if url == "design_5":
                raise TimeoutError("stub design timeout")
            with io.BytesIO() as stream:
                Image.new("RGB", (3, 2), (color, 0, 0)).save(stream, "PNG")
                return stream.getvalue(), "image/png"
        return fetch

    old_media["fetch_bytes"], media.fetch_bytes = map(fake_fetch, fetchers)
    old_executor, old_order = deterministic_schedule(traces[0], interrupt_after=interrupt_after)
    new_executor, new_order = deterministic_schedule(traces[1], interrupt_after=interrupt_after)
    ref = legacy_store(dataset, old, policy["image_cache"], **{
        "combine_row": policy["combine_row"], "load_row_artworks": old_media["load_row_artworks"],
        "ThreadPoolExecutor": old_executor, "as_completed": old_order, "tqdm": SilentBar,
        "RETRY_FAILED_ON_RESUME": mode == "main", "NUM_DOWNLOAD_WORKERS": media_config.download_workers,
        "PREFETCH_ROWS": media_config.prefetch_rows, "CHECKPOINT_EVERY": 2,
        "time": SimpleNamespace(monotonic=lambda: 42),
        "print": lambda *args, **kwargs: progress_lines.append(" ".join(map(str, args))),
    })
    reference = ("M", 19) if mode == "main" else ("R", 21)
    engine.config = type(media_config)(checkpoint_every=2)
    actual = lambda: run_v1(dataset, new, engine, mode=mode, media=media, executor_factory=new_executor,
                            completion_order=new_order, clock=lambda: 42, on_progress=events.append)

    if interrupt_after is None:
        run_cell(*reference, ref)
        actual()
    else:
        with pytest.raises(KeyboardInterrupt):
            run_cell(*reference, ref)
        with pytest.raises(KeyboardInterrupt):
            actual()
    assert traces[0] == traces[1]
    assert calls[0] == calls[1]
    assert fetchers[0] == fetchers[1]
    assert engine.image_cache == policy["image_cache"]
    compare_files(old, new)
    # Successful design decode prevents thumbnail fallback even for malformed Qwen output.
    assert "thumb_1" not in fetchers[1]
    if mode == "resume":
        assert [event["row_index"] for event in events] == [
            int(json.loads(line)["row_index"]) for line in
            (new / "results.jsonl").read_text(encoding="utf8").splitlines()[-len(events):]
        ]
        fields = r"saved=(\d+)/(\d+).*?row_index=(\d+).*?run_attempts=(\d+)/(\d+).*?P=(\d+) F=(\d+) FAILED=(\d+).*?unseen_rows=(\d+)"
        ref_events = [tuple(map(int, re.search(fields, line).groups()))
                      for line in progress_lines if line.startswith("[PROGRESS]")]
        assert ref_events == [
            (e["processed"], e["target_rows"], e["row_index"], e["attempts"], e["pending_at_start"],
             e["counts"].get("personalized", 0), e["counts"].get("fixed", 0),
             e["counts"].get("failed", 0), e["remaining"])
            for e in events
        ]


@pytest.mark.parametrize("mode", ["main", "resume"])
def test_main_resume_differential_pipeline(tmp_path, dataset, mode):
    old, new = tmp_path / "old", tmp_path / "new"
    for directory in (old, new):
        prepare_dir(directory, [record(dataset, 5, v1_result("", "prior failure"))])
    compare_loop(dataset, old, new, mode)
    summary = normalized_summary(new)
    assert summary["processed_rows"] == len(dataset.rows)
    assert summary["personalized"] + summary["fixed"] + summary["failed"] == len(dataset.rows)


def test_interrupt_then_resume_parity(tmp_path, dataset):
    old, new = tmp_path / "old", tmp_path / "new"
    prepare_dir(old)
    prepare_dir(new)
    compare_loop(dataset, old, new, "main", interrupt_after=2)
    partial = normalized_summary(new)
    assert partial["processed_rows"] < partial["target_rows"]
    assert partial["processed_rows"] + partial["remaining_rows"] == len(dataset.rows)
    compare_loop(dataset, old, new, "resume")
    assert normalized_summary(new)["remaining_rows"] == 0


def test_explicit_archive_contains_legacy_outputs(tmp_path, dataset):
    output = tmp_path / "job" / "working"
    store = CheckpointStore(dataset, V1Config().run_signature, output)
    store.append(0, v1_result("fixed", "stub"))
    store.export()
    separate = tmp_path / "ref" / "working"
    shutil.copytree(output, separate)
    source = run_cell("M", 21, dict(Path=Path, shutil=shutil, OUTPUT_DIR=separate), first=15)
    with ZipFile(store.archive()) as left, ZipFile(source["zip_path"]) as right:
        assert {name: left.read(name) for name in left.namelist()} == {
            name: right.read(name) for name in right.namelist()
        }
