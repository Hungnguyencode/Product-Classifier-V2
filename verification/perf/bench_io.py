"""Benchmark plumbing shared by the client and the container: media in small chunks, and every raw Qwen output.

Only the standard library at import time, so both sides can load it.
"""

import base64
import hashlib
import json
import re
import threading
import time

CHUNK, PARTITION_BYTES, BLOCK = 512 * 1024, 40 * 1024 * 1024, 1 << 23  # A Queue item <= 1 MiB, a partition <= 64 MiB.
_STRING = rb'"(?:[^"\\]|\\.)*"'
_ENTRY = re.compile(rb'(' + _STRING + rb'): \["([A-Za-z0-9+/=]*)", (' + _STRING + rb')\](, |\}\})')


def stream_snapshot(path):
    """Yield the rows list first, then ``(url, base64 bytes, mime)`` per asset, holding one entry at a time."""
    with open(path, "rb") as stream:
        buffer = b""

        def more():
            nonlocal buffer
            block = stream.read(BLOCK)
            if not block:
                raise ValueError("Snapshot is truncated")
            buffer += block

        while b'], "assets": {' not in buffer:
            more()
        marker = buffer.index(b'], "assets": {')
        if buffer[:9] != b'{"rows": ':
            raise ValueError("Unexpected snapshot")
        yield json.loads(buffer[9:marker + 1])
        position = marker + len(b'], "assets": {')
        if buffer[position:position + 2] == b"}}":
            return
        while True:
            found = _ENTRY.match(buffer, position)
            if not found:
                buffer, position = buffer[position:], 0
                if len(buffer) > 40 * BLOCK:
                    raise ValueError("Malformed asset entry")
                more()
                continue
            yield json.loads(found[1]), found[2], json.loads(found[3])
            position = found.end()
            if found[4] == b"}}":
                return


def send_media(queue, entries):
    """``entries``: ``(url, base64 bytes, mime)``. One asset in memory at a time. Returns the manifest."""
    manifest, partition, used = [], 0, 0
    for url, encoded, mime in entries:
        data = base64.b64decode(encoded, validate=True)
        if used and used + len(data) > PARTITION_BYTES:
            partition, used = partition + 1, 0
        chunks = [data[i:i + CHUNK] for i in range(0, len(data), CHUNK)]
        for chunk in chunks:
            queue.put(chunk, partition=f"p{partition}")
        manifest.append({"url": url, "mime": mime, "partition": f"p{partition}", "chunks": len(chunks),
                         "sha256": hashlib.sha256(data).hexdigest()})
        used += len(data)
    return manifest


def receive_media(queue, manifest, timeout=60):
    """Rebuild ``{url: (bytes, mime)}`` in manifest order and verify every asset."""
    assets = {}
    for item in manifest:
        parts = []
        while len(parts) < item["chunks"]:
            got = queue.get_many(min(16, item["chunks"] - len(parts)), partition=item["partition"], timeout=timeout)
            if not got:
                raise RuntimeError("Media did not arrive")
            parts += got
        data = b"".join(parts)
        if hashlib.sha256(data).hexdigest() != item["sha256"]:
            raise RuntimeError("Media arrived damaged")
        assets[item["url"]] = (data, item["mime"])
    return assets


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class _FirstStep:
    """Logits processor that keeps the probabilities of the label tokens at the first generated step, unchanged."""

    def __init__(self, ids):
        self.ids, self.seen = ids, None

    def __call__(self, input_ids, scores):
        if self.seen is None:
            self.seen = scores.float().softmax(-1)[:, list(self.ids)].tolist()
        return scores


def label_token_ids(tokenizer):
    """``(PER, FIX)`` token ids as the model writes them right after the forced prefix."""
    from product_classifier.runtime_v2 import RESPONSE_PREFIX

    prefix = tokenizer(RESPONSE_PREFIX, add_special_tokens=False)["input_ids"]
    ids = []
    for label in ("PER", "FIX"):
        whole = tokenizer(RESPONSE_PREFIX + label + '","', add_special_tokens=False)["input_ids"]
        if whole[:len(prefix)] != prefix:
            raise ValueError("The prefix does not end on a token boundary")
        ids.append(whole[len(prefix)])
    return tuple(ids)


class Recorder:
    """Wraps (never changes) the engine to keep each raw output with its rows, tokens, stop reason and batch latency.

    With the forced JSON prefix, the next token is the label: its probabilities (PER, FIX) are kept as well. Greedy
    decoding reads the same logits, so outputs are unchanged.

    The records hold model text about customer products: keep them outside the repository.
    """

    def __init__(self, batching, adapter_cls, classifier_cls):
        self._targets = ((batching, "_record_tokens"), (batching.BatchingQwen, "generate"),
                         (adapter_cls, "generate_batch"), (classifier_cls, "classify"))
        self._saved, self._records, self._rows = [], [], {}
        self._local, self._lock, self._batches, self._label_ids = threading.local(), threading.Lock(), 0, None

    def __enter__(self):
        recorder = self
        # Only attributes defined on the target itself are put back by value; inherited ones are removed again.
        self._saved = [(owner, name, name in vars(owner), getattr(owner, name)) for owner, name in self._targets]
        record_tokens, request, generate_batch, classify = (saved[3] for saved in self._saved)

        def tokens(inputs, generated, prompt_length, pad_id):
            record_tokens(inputs, generated, prompt_length, pad_id)
            frames = getattr(recorder._local, "frames", None)
            if frames and frames[-1] is not None and "new" not in frames[-1]:
                frames[-1].update(new=generated[:, prompt_length:].tolist(),
                                  prompt=inputs["attention_mask"].sum(1).tolist())

        def proxy(self, image, model_context, **kwargs):
            row = getattr(recorder._local, "row", None)
            if row is not None:
                with recorder._lock:
                    recorder._rows.setdefault(digest(model_context), set()).add(row)
            return request(self, image, model_context, **kwargs)

        def batch(self, images, contexts, **kwargs):
            frames = recorder._local.__dict__.setdefault("frames", [])
            frames.append({})
            capture, model_generate = None, None
            if recorder._label_ids is None:
                try:  # A measurement problem must never fail a row: the capture is then simply off.
                    recorder._label_ids = label_token_ids(self.processor.tokenizer)
                except Exception:
                    recorder._label_ids = ()
            if self.forced_start() and recorder._label_ids and "generate" not in vars(self.model):  # Not nested.
                from transformers import LogitsProcessorList

                capture, model_generate = _FirstStep(recorder._label_ids), self.model.generate
                self.model.generate = lambda **kw: model_generate(**kw, logits_processor=LogitsProcessorList([capture]))
            tick = time.perf_counter()
            try:
                texts = generate_batch(self, images, contexts, **kwargs)
            finally:
                frame = frames.pop()
                if model_generate is not None:
                    del self.model.generate  # Back to the class method.
            seconds = time.perf_counter() - tick
            ends = self._end_tokens(self.processor.tokenizer)
            with recorder._lock:
                recorder._batches += 1
                for i, (context, text) in enumerate(zip(contexts, texts)):
                    new = frame["new"][i]
                    end = next((n for n, token in enumerate(new) if token in ends), None)
                    recorder._records.append({
                        "context_sha256": digest(context), "raw": text, "batch": recorder._batches,
                        "batch_size": len(contexts), "batch_seconds": seconds,
                        "prompt_tokens": int(frame["prompt"][i]),
                        "output_tokens": len(new) if end is None else end + 1,
                        "stop": "max_new_tokens" if end is None else "end_token",
                        "label_probability": dict(zip(("PER", "FIX"), capture.seen[i])) if capture and capture.seen
                        else None,
                    })
            return texts

        def row(self, position, *args, **kwargs):
            recorder._local.row = position
            try:
                return classify(self, position, *args, **kwargs)
            finally:
                recorder._local.row = None

        for (owner, name), wrapper in zip(self._targets, (tokens, proxy, batch, row)):
            setattr(owner, name, wrapper)
        return self

    def __exit__(self, *_):
        for owner, name, own, value in self._saved:
            if own:
                setattr(owner, name, value)
            else:
                delattr(owner, name)

    def take(self):
        """The records since the last call, each with the sample positions that asked for it."""
        with self._lock:
            records, rows, self._records, self._rows = self._records, self._rows, [], {}
        for record in records:
            record["rows"] = sorted(rows.get(record["context_sha256"], ()))
        return records
