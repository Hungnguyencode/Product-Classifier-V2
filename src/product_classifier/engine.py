"""One V1 inference loop with Main/Resume selection and injectable scheduling."""

import gc
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed

from .checkpoint import CheckpointStore, result_bucket
from .classifier import failed_result
from .media import MediaLoader


def run_v1(dataset, output_dir, classifier, *, mode="main", media=None, input_root=None,
           resume_seed=None, on_progress=None, executor_factory=ThreadPoolExecutor,
           completion_order=as_completed, clock=time.monotonic):
    """Classify one dataset. Concrete model initialization is owned by the caller."""
    if mode not in ("main", "resume"):
        raise ValueError("mode must be 'main' or 'resume'")
    if mode == "main" and resume_seed is not None:
        raise ValueError("resume_seed is only supported in resume mode")
    config = classifier.config
    if media is None:
        media = MediaLoader(config)
    store = CheckpointStore(dataset, config.run_signature, output_dir)
    if resume_seed is not None:
        store.restore_seed(resume_seed)
    classifier.image_cache.clear()
    store.restore(classifier.image_cache, input_root=input_root)
    store.export()

    pending = store.pending(retry_failed=mode == "main")
    counts = Counter(result_bucket(row) for row in store.results.values()) if mode == "resume" else None
    start = clock() if mode == "resume" else None
    attempts = 0
    try:
        with executor_factory(max_workers=config.download_workers) as pool:
            for base in range(0, len(pending), config.prefetch_rows):
                batch = pending[base:base + config.prefetch_rows]
                futures = {pool.submit(media.load_row, i, dataset.rows[i]): i for i in batch}
                for future in completion_order(futures):
                    index = futures[future]
                    try:
                        result = classifier.combine_row(dataset.rows[index], future.result())
                    except Exception as exc:
                        result = failed_result("Pipeline exception", [repr(exc)[:500]])
                    old = store.results.get(index)
                    store.append(index, result)
                    attempts += 1

                    if mode == "resume":
                        if old is not None:
                            counts[result_bucket(old)] -= 1
                        counts[result_bucket(result)] += 1
                        mean = (clock() - start) / attempts
                        if on_progress is not None:
                            on_progress({
                                "row_index": index, "csv_data_row": index + 1, "csv_file_line": index + 2,
                                "status": result.get("status", "failed"), "label": result.get("classification") or "unclassified",
                                "attempts": attempts, "pending_at_start": len(pending),
                                "processed": len(store.results), "remaining": len(dataset.rows) - len(store.results),
                                "target_rows": len(dataset.rows), "counts": dict(counts),
                                "average_seconds": mean, "eta_hours": mean * (len(pending) - attempts) / 3600,
                            })
                    if attempts % config.checkpoint_every == 0:
                        store.export()
                del futures
                if base % max(config.prefetch_rows * 3, 1) == 0:
                    gc.collect()
    finally:
        summary = store.export()

    assert summary["personalized"] + summary["fixed"] + summary["failed"] == summary["processed_rows"]
    assert summary["processed_rows"] + summary["remaining_rows"] == summary["target_rows"]
    return summary
