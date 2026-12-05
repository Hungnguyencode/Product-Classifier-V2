"""Batch selection stays FIFO (length-aware grouping was measured without benefit and removed); the surplus counter
records how often a different choice would even have been possible. PC_FAST_THREADS is the validated opt-in."""

from product_classifier.fast_v2.batching import BatchingQwen, _Request
from product_classifier.fast_v2.engine import FastConfig


class Recorder:
    oom_error = MemoryError

    def generate_batch(self, images, contexts, *, image_limit):
        return contexts

    def empty_cache(self):
        pass


def test_selection_is_fifo_per_image_limit_and_counts_surplus():
    batcher = BatchingQwen(Recorder(), max_batch=3, max_wait=0.0)
    batcher.close()
    with batcher._cv:
        for context, limit in (("old", 768), ("a", 768), ("small", 512), ("b", 768), ("c", 768)):
            batcher._queue.append(_Request(None, context, limit))
    batcher._closed = False
    assert [r.context for r in batcher._take()] == ["old", "a", "b"]
    assert [r.context for r in batcher._queue] == ["small", "c"]
    assert batcher.stats["surplus_takes"] == 1


def test_threads_env_is_opt_in():
    assert FastConfig.from_env({}).classify_threads == 0 and FastConfig.from_env({}).threads == 14
    assert FastConfig.from_env({"PC_FAST_THREADS": "24"}).threads == 24
