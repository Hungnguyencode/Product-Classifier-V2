"""Kaggle entry point for C07. The reviewed C05 worker performs real inference."""

import base64
import json
from pathlib import Path

import c07_c05_worker as production_worker
from c07_fixture import c05_job, read_manifest, snapshot, verify_attempt, verify_media

from product_classifier.config import V1Config
from product_classifier.media import MediaLoader
from product_classifier.production_artifacts import publish
from product_classifier.remote_artifacts import RESULT_FILE


def run(work, output, job, data, seed):
    projected = c05_job(job)
    verify_attempt(job)
    manifest = read_manifest((work / "c07_manifest.json").read_bytes())
    if data != snapshot(manifest):
        raise ValueError("C07 input differs from the frozen six products")
    media = {url: base64.b64decode(encoded, validate=True)
             for url, encoded in json.loads((work / "c07_media.json").read_bytes()).items()}
    verify_media(manifest, media)

    def fetch(url):
        if url not in media:
            raise ValueError("URL is not a reviewed C07 fixture alias")
        return media[url], "image/png"

    loader = MediaLoader(V1Config())
    loader.fetch_bytes = fetch
    production_worker.run(work, output, projected, data, seed, load_row=loader.load_row)


def main():
    work = Path.cwd()
    output = Path("/kaggle/working") / RESULT_FILE
    job = json.loads((work / "job.json").read_bytes())
    try:
        run(work, output, job, (work / "input.json").read_bytes(), (work / "resume.sqlite3").read_bytes())
    except Exception as exc:
        publish(output, c05_job(job), error_type=type(exc).__name__)
        print(f"C07 attempt {job['attempt']} failed: {type(exc).__name__}.")
    else:
        print(f"C07 attempt {job['attempt']} published {RESULT_FILE}.")


if __name__ == "__main__":
    main()
