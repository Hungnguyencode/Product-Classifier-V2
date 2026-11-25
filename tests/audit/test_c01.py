"""Read-only C01 checks. Test output contains only aggregate evidence."""

import ast
import base64
import csv
import hashlib
import io
import json
import re
import unittest
import zlib
from collections import Counter, defaultdict
from math import fsum
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock


ROOT = Path(__file__).resolve().parents[2]
PRIVATE = ROOT / "legacy/private"
MAIN = "Product_Classifier_Kaggle_Qwen35_Multivision_FIXED.ipynb"
RESUME = "Product_Classifier_Kaggle_RESUME_4015_DETAILED_LOG.ipynb"
DATASET = "merged_designs_02-11-26.csv"
BENCHMARK = "Product_Classifier_Benchmark_600_Design_Sat_Human_Label.xlsx"
FN78 = "FN_78_AI_FIX_Human_PER_review (1).xlsx"
FIELDS = ["provider", "title", "product_type", "size", "thumbnail", "designs"]
LABELS = {"personalized": "PER", "fixed": "FIX", "": "failed"}
FINAL = {
    "final_personalized.csv": ("classified", "personalized"),
    "final_fixed.csv": ("classified", "fixed"),
    "final_failed.csv": ("failed", ""),
}
CORE_MAP = {2: 2, 3: 3, 7: 7, 9: 11, 11: 13, 13: 15, 15: 17, 17: 19, 21: 23}
MAIN_CODE = set(CORE_MAP) | {5, 19}
RESUME_CODE = set(CORE_MAP.values()) | {5, 9, 21}
POLICY_SHA256 = "ac0999490a1edcac6ebaeaa41d33eafdeed5d610da566f819f74ece1458e6f1e"
MEDIA_SHA256 = "4504970a02081408b0809394dbcacd845a65f5a90c641f1a1e08fc010f1959b6"
PROMPT_SHA256 = "ba03bae8115fd1bc3f00ee1615cee87c2b773f460be3bd256055de29b807fbe4"
CHECKPOINT_SHA256 = "4bab1309d202639fd803ae8a8e5b03cdaa9cb985063a6766e46b963dedf17997"
RUN_SIGNATURE = "3239b5574d794880"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def verified_sources():
    entries = json.loads((ROOT / "evidence/SOURCE_MANIFEST.json").read_bytes())
    expected = {"download", MAIN, RESUME, DATASET, BENCHMARK, FN78, *FINAL}
    if len(entries) != len(expected) or {entry["filename"] for entry in entries} != expected:
        raise AssertionError("Unexpected C01 manifest inventory")
    sources = {}
    for entry in entries:
        name = entry["filename"]
        path = PRIVATE / name
        if not path.is_file():
            raise AssertionError(f"Missing private source: {name}")
        data = path.read_bytes()
        if len(data) != entry["bytes"] or sha(data) != entry["sha256"]:
            raise AssertionError(f"Size or SHA-256 mismatch: {name}")
        sources[name] = data
    return sources


def source(notebook, index):
    return "".join(notebook["cells"][index]["source"])


def code_indices(notebook):
    return {i for i, cell in enumerate(notebook["cells"]) if cell["cell_type"] == "code"}


def assignment(code, name):
    return next(
        node.value for node in ast.parse(code).body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == name for target in node.targets)
    )


def payload(code, name):
    return zlib.decompress(base64.b64decode(ast.literal_eval(assignment(code, name)), validate=True))


def csv_rows(data):
    with io.StringIO(data.decode("utf-8-sig"), newline="") as stream:
        reader = csv.DictReader(stream, delimiter=";")
        return reader.fieldnames, list(reader)


def workbook_rows(sheet):
    rows = sheet.values
    header = next(rows)
    return [dict(zip(header, row)) for row in rows]


def metrics(tp, fp, fn, tn):
    return (
        (tp + tn) / (tp + fp + fn + tn),
        tp / (tp + fp),
        tp / (tp + fn),
        2 * tp / (2 * tp + fp + fn),
    )


class SourceEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sources = verified_sources()
        cls.main, cls.resume, cls.download = (
            json.loads(cls.sources[name]) for name in (MAIN, RESUME, "download")
        )
        cls.header, cls.rows = csv_rows(cls.sources[DATASET])
        cls.final_groups = {name: csv_rows(cls.sources[name]) for name in FINAL}
        cls.final = {
            int(row["row_index"]): row for _, rows in cls.final_groups.values() for row in rows
        }
        cls.checkpoint_bytes = payload(source(cls.resume, 9), "_PREVIOUS_RESULTS_B64")
        cls.records = [json.loads(line) for line in cls.checkpoint_bytes.splitlines()]
        cls.scoring, cls.blind, cls.sampling, cls.review = cls.read_workbooks()

    @classmethod
    def read_workbooks(cls):
        from openpyxl import load_workbook

        with io.BytesIO(cls.sources[BENCHMARK]) as stream:
            wb = load_workbook(stream, read_only=True, data_only=True, keep_links=False)
            try:
                scoring, blind, sampling = (
                    workbook_rows(wb[name]) for name in ("Scoring", "Blind_600", "Sampling")
                )
            finally:
                wb.close()
        with io.BytesIO(cls.sources[FN78]) as stream:
            wb = load_workbook(stream, read_only=True, data_only=True, keep_links=False)
            try:
                review = workbook_rows(wb["FN78_Review"])
            finally:
                wb.close()
        return scoring, blind, sampling, review

    def test_manifest_and_embedded_dataset(self):
        self.assertEqual(len(self.sources), 9)
        code = source(self.main, 7)
        embedded = payload(code, "EMBEDDED_CSV_B64")
        declared = ast.literal_eval(assignment(code, "EMBEDDED_CSV_SHA256"))
        self.assertEqual(sha(embedded), declared)
        self.assertTrue(embedded == self.sources[DATASET], "Embedded/root CSV bytes differ")

    def test_code_cells_and_prompt(self):
        self.assertEqual(code_indices(self.main), MAIN_CODE)
        self.assertEqual(code_indices(self.download), MAIN_CODE)
        self.assertEqual(code_indices(self.resume), RESUME_CODE)
        for i in sorted(MAIN_CODE):
            self.assertTrue(source(self.main, i) == source(self.download, i), f"Main/download cell {i}")
        for i, j in CORE_MAP.items():
            self.assertTrue(source(self.main, i) == source(self.resume, j), f"Main/Resume cells {i}/{j}")
        expected_change = source(self.main, 5).splitlines()
        resume_config = source(self.resume, 5).splitlines()
        expected_change[30] = resume_config[30]
        self.assertTrue(expected_change == resume_config, "Resume config differences beyond retry flag")
        for nb, expected_retry in ((self.main, True), (self.resume, False)):
            self.assertIs(ast.literal_eval(assignment(source(nb, 5), "RETRY_FAILED_ON_RESUME")), expected_retry)
        self.assertFalse(source(self.main, 19) == source(self.resume, 21), "Resume loop should differ")
        policy = source(self.main, 15)
        self.assertEqual(sha(policy.encode()), POLICY_SHA256)
        prompt = assignment(policy, "CLASSIFICATION_RULES")
        self.assertEqual(sha(ast.literal_eval(prompt.func.value).strip().encode()), PROMPT_SHA256)

    def test_saved_execution_evidence(self):
        for nb in (self.main, self.resume):
            self.assertTrue(all(c.get("execution_count") is None and not c.get("outputs")
                                for c in nb["cells"]))
        cells = self.download["cells"]
        self.assertEqual([i for i in sorted(MAIN_CODE) if cells[i].get("execution_count") is not None],
                         sorted(MAIN_CODE - {21}))
        self.assertEqual(cells[19]["metadata"]["papermill"]["status"], "running")
        self.assertIsNone(cells[19]["metadata"]["papermill"]["duration"])
        self.assertEqual(cells[21]["metadata"]["papermill"]["status"], "pending")
        self.assertIsNone(self.download["metadata"]["papermill"]["end_time"])
        outputs = " ".join("".join(o.get("text", [])) for i in (3, 9, 11)
                           for o in cells[i]["outputs"])
        for token in ("Tesla T4", "Qwen Vision loaded in 4-bit", "RapidOCR ready",
                      "YuNet face detector ready", "CLIP ready (CPU)", "transformers: 5.20.2",
                      "huggingface-hub: 1.33.0", "pillow: 12.3.0", "decorator: 4.4.2"):
            self.assertTrue(token in outputs, f"Missing runtime marker: {token}")

    def test_root_final_conservation_and_original_fields(self):
        self.assertEqual(self.header, FIELDS)
        self.assertEqual(len(self.rows), 4409)
        self.assertEqual(len({row["provider"] for row in self.rows}), 6)
        groups = [[url.strip() for url in row["designs"].split("|") if url.strip()]
                  for row in self.rows]
        self.assertEqual(sum(map(len, groups)), 5568)
        self.assertEqual(sum(len(set(group)) for group in groups), 5561)
        observed = set()
        for (name, (status, label)), count in zip(FINAL.items(), (514, 3368, 527)):
            header, rows = self.final_groups[name]
            self.assertTrue(set(FIELDS) <= set(header))
            self.assertEqual(len(rows), count, name)
            for row in rows:
                idx = int(row["row_index"])
                self.assertTrue(0 <= idx < len(self.rows) and idx not in observed, name)
                observed.add(idx)
                self.assertEqual(int(row["csv_data_row"]), idx + 1)
                self.assertEqual(int(row["csv_file_line"]), idx + 2)
                self.assertTrue((row["status"], row["classification"]) == (status, label), name)
                self.assertTrue(all(row[field] == self.rows[idx][field] for field in FIELDS),
                                "Six-field mismatch at a final index")
        self.assertEqual(len(observed), len(self.rows))
        self.assertEqual(Counter(row["failure_group"] for row in self.final_groups["final_failed.csv"][1]),
                         {"HTTP_404": 248, "HTTP_403": 165, "CONNECTTIMEOUT": 80, "OVER_140MB": 21,
                          "HTTP_401": 5, "NON_HTTP": 4, "NONJPEG_PIXEL_LIMIT": 2, "NOT_MEDIA": 1,
                          "MODEL_UNCERTAIN": 1})

    def test_checkpoint_integrity_and_unseen(self):
        self.assertEqual(sha(self.checkpoint_bytes), CHECKPOINT_SHA256)
        self.assertEqual(len(self.checkpoint_bytes), 6695258)
        config = source(self.main, 5)
        signature_parts = [ast.literal_eval(assignment(config, name)) for name in
                           ("PIPELINE_VERSION", "MODEL_ID", "CLIP_ID", "MAX_PDF_PAGES")]
        run_signature = sha("".join(map(str, signature_parts)).encode())[:16]
        self.assertEqual(run_signature, RUN_SIGNATURE)
        dataset_hash = sha(self.sources[DATASET])
        observed = set()
        counts = Counter()
        for rec in self.records:
            idx = rec["row_index"]
            self.assertTrue(type(idx) is int and 0 <= idx < len(self.rows) and idx not in observed,
                            "Invalid or duplicate checkpoint index")
            observed.add(idx)
            row_signature = sha(json.dumps(self.rows[idx], ensure_ascii=False, sort_keys=True).encode())[:20]
            self.assertTrue((rec["dataset_hash"], rec["run_signature"], rec["row_signature"])
                            == (dataset_hash, run_signature, row_signature), "Checkpoint signature mismatch")
            result = rec["result"]
            counts[(result["status"], result["classification"])] += 1
        self.assertEqual(len(observed), 4015)
        self.assertEqual(counts, {("classified", "personalized"): 336, ("classified", "fixed"): 2987,
                                  ("failed", ""): 692})
        unseen = set(range(len(self.rows))) - observed
        self.assertTrue(unseen == ({4014} | set(range(4016, 4409))), "Unseen set changed")
        self.assertEqual(len(unseen), 394)
        self.assertEqual(sum(a["row_index"] > b["row_index"] for a, b in zip(self.records, self.records[1:])),
                         1318)

    def test_checkpoint_to_final_lineage(self):
        transitions = Counter()
        seen = set()
        for record in self.records:
            idx = record["row_index"]
            seen.add(idx)
            transitions[(LABELS[record["result"]["classification"]],
                         LABELS[self.final[idx]["classification"]])] += 1
        self.assertEqual(transitions, {("PER", "PER"): 336, ("FIX", "FIX"): 2897, ("FIX", "PER"): 90,
                                       ("failed", "failed"): 527, ("failed", "FIX"): 153,
                                       ("failed", "PER"): 12})
        self.assertEqual(Counter(LABELS[row["classification"]] for idx, row in self.final.items()
                                 if idx not in seen), {"FIX": 318, "PER": 76})

    def test_benchmark_alignment_and_stratum_weights(self):
        blind = {row["Sample ID"]: row for row in self.blind}
        self.assertEqual(len(blind), len(self.blind))
        sample = Counter((row["AI LABEL"], row["Provider"]) for row in self.scoring)
        population = Counter((LABELS[row["classification"]], row["provider"])
                             for row in self.final.values() if row["classification"])
        strata = {(row["AI Label"], row["Provider"]): row for row in self.sampling
                  if row["AI Label"] in ("PER", "FIX")}
        self.assertTrue(population.keys() == sample.keys() == strata.keys(), "Sampling strata mismatch")
        self.assertEqual(len(strata), 10)
        for key, entry in strata.items():
            self.assertEqual((entry["Population N"], entry["Sample n"]), (population[key], sample[key]))
            self.assertAlmostEqual(entry["Weight N/n"], population[key] / sample[key], places=10)
        self.assertEqual(len(self.scoring), 600)
        self.assertEqual(len({row["row_index"] for row in self.scoring}), 600)
        self.assertTrue({row["Sample ID"] for row in self.scoring} == blind.keys(), "Blind/sample IDs differ")
        for row in self.scoring:
            idx = row["row_index"]
            org = self.final[idx]
            human = blind[row["Sample ID"]]
            self.assertTrue(row["AI LABEL"] == LABELS[org["classification"]]
                            and row["Provider"] == org["provider"], "Scoring/final mismatch")
            self.assertTrue(all(row[key] == human[key] for key in ("row_index", "Provider", "HUMAN LABEL"))
                            and row["HUMAN LABEL"] in ("PER", "FIX"), "Blind/scoring mismatch")
            self.assertAlmostEqual(row["WEIGHT"], strata[(row["AI LABEL"], row["Provider"])]["Weight N/n"],
                                   places=10)

    def test_benchmark_raw_and_weighted_metrics(self):
        cells = defaultdict(list)
        for row in self.scoring:
            cells[row["AI LABEL"], row["HUMAN LABEL"]].append(row["WEIGHT"])
        order = (("PER", "PER"), ("PER", "FIX"), ("FIX", "PER"), ("FIX", "FIX"))
        raw = tuple(len(cells[key]) for key in order)
        weighted = tuple(fsum(cells[key]) for key in order)
        self.assertEqual(raw, (190, 10, 78, 322))
        for actual, expected in zip(weighted, (492.885692, 21.114308, 654.124881, 2713.875119)):
            self.assertAlmostEqual(actual, expected, places=6)
        classified = sum(row["classification"] != "" for row in self.final.values())
        self.assertAlmostEqual(fsum(weighted), classified, places=8)
        self.assertEqual(round(100 * classified / len(self.rows), 2), 88.05)
        self.assertEqual(tuple(round(100 * x, 2) for x in metrics(*raw)), (85.33, 95.00, 70.90, 81.20))
        self.assertEqual(tuple(round(100 * x, 2) for x in metrics(*weighted)), (82.61, 95.89, 42.97, 59.35))

    def test_fn78_review_is_benchmark_subset(self):
        expected = {row["Sample ID"]: (row["row_index"], row["AI LABEL"], row["HUMAN LABEL"])
                    for row in self.scoring if (row["AI LABEL"], row["HUMAN LABEL"]) == ("FIX", "PER")}
        actual = {row["Sample ID"]: (row["row_index"], row["AI LABEL"], row["HUMAN LABEL"])
                  for row in self.review}
        self.assertEqual(len(self.review), 78)
        self.assertEqual(len(actual), 78)
        self.assertTrue(actual == expected, "FN78 does not match the original scoring subset")
        self.assertTrue(all(not row["Ghi chú xác minh"] for row in self.review))


def reviewed_functions(code, names, namespace):
    # Only top-level audited function definitions. No imports, initialization, or other cell statements.
    definitions = [node for node in ast.parse(code).body
                   if isinstance(node, ast.FunctionDef) and node.name in names]
    if {node.name for node in definitions} != set(names) or any(
        node.decorator_list or node.args.defaults or node.args.kw_defaults or node.returns
        for node in definitions
    ):
        raise AssertionError("Unexpected reviewed function structure")
    exec(compile(ast.Module(body=definitions, type_ignores=[]), "<reviewed legacy functions>", "exec"),
         namespace)


class SyntheticLegacyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        main = json.loads((PRIVATE / MAIN).read_bytes())
        cls.policy = source(main, 15)
        cls.media = source(main, 13)
        if sha(cls.policy.encode()) != POLICY_SHA256 or sha(cls.media.encode()) != MEDIA_SHA256:
            raise AssertionError("Reviewed function source differs from frozen V1")

    def setUp(self):
        class StubOutOfMemory(Exception):
            pass

        self.oom = StubOutOfMemory
        self.cuda = SimpleNamespace(OutOfMemoryError=self.oom, empty_cache=Mock())
        self.ns = dict(json=json, re=re, hashlib=hashlib, torch=SimpleNamespace(cuda=self.cuda),
                       image_cache={}, MIN_ACCEPT_CONFIDENCE=0.76, ocr_engine=object(),
                       face_model=object(), clip_model=object(), get_ocr_text=Mock(return_value=""),
                       get_face_count=Mock(return_value=0),
                       get_clip_results=Mock(return_value=({}, "unavailable", 0.0)),
                       qwen_inference=Mock(), MAX_PDF_PAGES=5, fetch_bytes=Mock(),
                       bytes_to_images=Mock(return_value=([("synthetic image", 1)], False, 1)))
        reviewed_functions(self.policy, ("image_key", "json_from_qwen", "classify_one_image", "combine_row"),
                           self.ns)
        reviewed_functions(self.media, ("split_urls", "load_row_artworks"), self.ns)

    def test_parser_first_object_and_confidence(self):
        parse = self.ns["json_from_qwen"]
        self.assertEqual(parse('<think>{"label":"fixed"}</think> prefix '
                               '{"label":"personalized","confidence":1.3}')["confidence"], 1.0)
        self.assertEqual(parse('{"label":"uncertain","confidence":-2}')["confidence"], 0.0)
        self.assertIsNone(parse('{garbage} {"label":"fixed"}'))
        self.assertIsNone(parse('{"label":"fixed","nested":{"x":1}}'))
        self.assertIsNone(parse('{"label":"failed"}'))

    def test_cache_reuses_same_pixels_across_contexts(self):
        image = SimpleNamespace(size=(1, 1), tobytes=lambda: b"\x00\x00\x00")
        art = dict(image=image, source="design", url="synthetic-design", page=1)
        infer = self.ns["qwen_inference"]
        infer.return_value = ({"label": "fixed", "confidence": 0.9}, "")
        classify = self.ns["classify_one_image"]
        first = classify(art, {"title": "A", "product_type": "Type A"})
        other = classify(dict(art, source="thumbnail", url="synthetic-thumbnail", page=2),
                         {"title": "B", "product_type": "Type B"})
        self.assertEqual(infer.call_count, 1)
        self.assertFalse(first["cache_hit"])
        self.assertTrue(other["cache_hit"])
        self.assertEqual((other["label"], other["source"], other["url"], other["page"]),
                         ("fixed", "thumbnail", "synthetic-thumbnail", 2))

    def test_oom_retries_once_and_invalid_json_is_not_cached(self):
        art = dict(image=SimpleNamespace(size=(1, 1), tobytes=lambda: b"pixels"),
                   source="design", url="synthetic-design", page=1)
        infer = self.ns["qwen_inference"]
        infer.side_effect = [self.oom(), (None, "synthetic invalid JSON")]
        result = self.ns["classify_one_image"](art, {})
        self.cuda.empty_cache.assert_called_once_with()
        self.assertEqual(infer.call_count, 2)
        self.assertEqual([call.kwargs for call in infer.call_args_list], [{}, {"image_limit": 512}])
        self.assertEqual((result["label"], result["confidence"]), ("uncertain", 0.0))
        self.assertTrue(result["error"].startswith("Invalid Qwen JSON:"))
        self.assertFalse(self.ns["image_cache"])

    def combine(self, *details):
        classifier = Mock(side_effect=details)
        self.ns["classify_one_image"] = classifier
        result = self.ns["combine_row"]({}, {"artworks": list(range(len(details))), "errors": []})
        return result, classifier.call_count

    def test_aggregation_mixed_invalid_can_override_valid_fix(self):
        fixed = detail("fixed", 0.9)
        invalid = detail("uncertain", 0.0, error="stub Qwen error", face_count=1, clip_photo_minus_art=0.0301)
        mixed, calls = self.combine(fixed, invalid)
        self.assertEqual((mixed["status"], mixed["classification"], mixed["confidence"], calls),
                         ("classified", "personalized", 0.0, 2))
        self.assertTrue(mixed["review_required"])
        self.assertEqual(mixed["errors"], ["stub Qwen error"])
        at_threshold, _ = self.combine(fixed, dict(invalid, clip_photo_minus_art=0.03))
        self.assertEqual(at_threshold["classification"], "fixed")

    def test_aggregation_per_short_circuit_and_total_failure(self):
        invalid = detail("uncertain", 0.0, error="stub Qwen error")
        result, calls = self.combine(invalid, detail("personalized", 0.8), detail("fixed", 0.9))
        self.assertEqual((result["classification"], result["confidence"], calls), ("personalized", 0.8, 2))
        self.assertTrue(result["review_required"])
        for items in ((invalid,), ()):
            result, _ = self.combine(*items)
            self.assertEqual((result["status"], result["classification"]), ("failed", ""))

    def test_aggregation_helper_absence_and_thumbnail_set_review(self):
        fixed = detail("fixed", 0.9)
        result, _ = self.combine(fixed)
        self.assertFalse(result["review_required"])
        result, _ = self.combine(dict(fixed, source="thumbnail"))
        self.assertEqual(result["source_used"], "thumbnail")
        self.assertTrue(result["review_required"])
        self.ns["clip_model"] = None
        result, _ = self.combine(fixed)
        self.assertTrue(result["review_required"])

    def test_media_decode_order_dedup_and_thumbnail_gate(self):
        fetch = self.ns["fetch_bytes"]
        row = {"designs": " design-a |design-a| design-b ", "thumbnail": " thumb "}
        fetch.side_effect = [ValueError("synthetic failure"), (b"synthetic", "image/test")]
        load = self.ns["load_row_artworks"]
        result = load(0, row)
        self.assertEqual([call.args[0] for call in fetch.call_args_list], ["design-a", "design-b"])
        self.assertEqual(result["design_url_count"], 2)
        self.assertEqual(result["artworks"][0]["source"], "design")
        self.assertEqual(len(result["errors"]), 1)
        fetch.reset_mock()
        fetch.side_effect = [ValueError("stub"), ValueError("stub"), (b"synthetic", "image/test")]
        result = load(0, row)
        self.assertEqual([call.args[0] for call in fetch.call_args_list], ["design-a", "design-b", "thumb"])
        self.assertEqual(result["artworks"][0]["source"], "thumbnail")


def detail(label, confidence, **overrides):
    return dict({"label": label, "confidence": confidence, "source": "design", "face_count": 0,
                 "clip_photo_minus_art": 0.0, "ocr_text": "", "real_human_photo": False,
                 "personal_name_in_artwork": False, "exception": "none", "visible_personal_names": [],
                 "reason": "synthetic result", "clip_top": "unavailable", "error": ""}, **overrides)
