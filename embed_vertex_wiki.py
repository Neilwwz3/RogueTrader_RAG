"""
Batch embed Rogue Trader wiki pages via Vertex AI (gemini-embedding-001).

Uses service account JSON via GOOGLE_APPLICATION_CREDENTIALS or --credentials.

Do NOT commit your *.json key file to any repo.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Sequence, Set, Tuple

import vertexai
from vertexai.language_models import TextEmbeddingInput, TextEmbeddingModel

# Rough guard: model doc says 2048 tokens per text; ~4 chars/token for English-heavy wiki
def truncate_text(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 20] + "\n\n...[truncated]"


def strip_fextralife_boilerplate(text: str) -> str:
    """Drop shared site nav/header so the first ~2k tokens are not identical on every page.

    Fextralife wiki exports usually put the real article under the first markdown H1 with a link:
    `# [Page Title | Rogue Trader Wiki](...)`
    """
    lines = text.splitlines()
    for i, line in enumerate(lines):
        stripped = line.lstrip()
        if stripped.startswith("# [") and "](" in stripped:
            return "\n".join(lines[i:])
    return text


def load_index(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        rows.append(json.loads(line))
    return rows


def load_rag_chunks(path: Path) -> List[Dict[str, Any]]:
    """Records from chunk_for_rag.py (must include 'text')."""
    rows: List[Dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        rows.append(json.loads(line))
    return rows


def embed_batch(
    model: TextEmbeddingModel,
    texts: Sequence[str],
    task_type: str,
    output_dimensionality: int | None,
) -> List[List[float]]:
    # gemini-embedding-001：部分环境/版本下多 instance 一批 predict 会返回重复向量；
    # 默认 --batch-size 1 最稳。
    inputs = [TextEmbeddingInput(t, task_type) for t in texts]
    kwargs: Dict[str, Any] = {"auto_truncate": True}
    if output_dimensionality is not None:
        kwargs["output_dimensionality"] = output_dimensionality
    out = model.get_embeddings(list(inputs), **kwargs)
    return [list(e.values) for e in out]


def content_fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:16]


def main() -> int:
    parser = argparse.ArgumentParser(description="Vertex AI embeddings for wiki RAG corpus")
    parser.add_argument("--project", default=os.getenv("GOOGLE_CLOUD_PROJECT"), required=not os.getenv("GOOGLE_CLOUD_PROJECT"))
    parser.add_argument("--location", default="us-central1", help="Vertex region, e.g. us-central1")
    parser.add_argument(
        "--credentials",
        default="",
        help="Path to service account JSON. If empty, uses GOOGLE_APPLICATION_CREDENTIALS.",
    )
    parser.add_argument(
        "--index",
        type=Path,
        default=Path("RogueTrader_Wiki_Free/index.jsonl"),
    )
    parser.add_argument(
        "--rag-chunks",
        type=Path,
        default=None,
        help="Embed 'text' from chunk_for_rag JSONL; ignores --index when set",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("RogueTrader_Wiki_Free/embeddings.jsonl"),
    )
    parser.add_argument("--model", default="gemini-embedding-001")
    parser.add_argument(
        "--task-type",
        default="RETRIEVAL_DOCUMENT",
        help="Use RETRIEVAL_DOCUMENT when indexing corpus",
    )
    parser.add_argument(
        "--max-chars",
        type=int,
        default=7500,
        help="Truncate page text to this many chars (token limit safety)",
    )
    parser.add_argument(
        "--strip-boilerplate",
        action="store_true",
        default=True,
        help="Strip Fextralife nav before first '# [...](' (recommended)",
    )
    parser.add_argument(
        "--no-strip-boilerplate",
        dest="strip_boilerplate",
        action="store_false",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=1,
        help="Use 1 for gemini-embedding-001 unless you verified multi-batch returns distinct vectors",
    )
    parser.add_argument("--limit", type=int, default=0, help="Only process first N pages (0=all)")
    parser.add_argument(
        "--output-dimensionality",
        type=int,
        default=0,
        help="If set (e.g. 768), reduce embedding dims; 0 means model default",
    )
    parser.add_argument("--sleep", type=float, default=0.0, help="Seconds between batches (rate limits)")
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Skip chunk_id/id already present in --output; append to file (for rag-chunks or page index)",
    )

    args = parser.parse_args()

    creds = args.credentials.strip() or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
    if not creds:
        print("Set GOOGLE_APPLICATION_CREDENTIALS or pass --credentials /path/to/key.json")
        return 1
    key_path = Path(creds)
    if not key_path.is_file():
        print(f"Credentials file not found: {key_path}")
        return 1
    os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = str(key_path.resolve())

    vertexai.init(project=args.project, location=args.location)

    dim = args.output_dimensionality if args.output_dimensionality > 0 else None

    print(f"Loading model {args.model} in {args.location} ...")
    model = TextEmbeddingModel.from_pretrained(args.model)

    if args.rag_chunks:
        if not args.rag_chunks.is_file():
            print(f"Missing --rag-chunks file: {args.rag_chunks}")
            return 1
        rows = load_rag_chunks(args.rag_chunks)
    else:
        rows = load_index(args.index)
    if args.limit > 0:
        rows = rows[: args.limit]

    args.output.parent.mkdir(parents=True, exist_ok=True)

    done_ids: Set[str] = set()
    if args.resume and args.output.is_file():
        with args.output.open(encoding="utf-8") as existing:
            for line in existing:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    key = obj.get("chunk_id") if args.rag_chunks else obj.get("id")
                    if key is not None:
                        done_ids.add(str(key))
                except json.JSONDecodeError:
                    continue
        before_n = len(rows)
        rows = [
            r
            for r in rows
            if str(r.get("chunk_id" if args.rag_chunks else "id", "")) not in done_ids
        ]
        print(
            f"Resume: {len(done_ids)} lines already in output, "
            f"{len(rows)} remaining to embed (input had {before_n})."
        )

    out_mode = "a" if (args.resume and done_ids) else "w"
    n_ok = 0
    n_skip = 0
    with args.output.open(out_mode, encoding="utf-8") as fout:
        batch_texts: List[str] = []
        batch_meta: List[Dict[str, Any]] = []

        fp_to_vec: Dict[str, Tuple[List[float], str]] = {}

        def flush() -> None:
            nonlocal n_ok, batch_texts, batch_meta
            if not batch_texts:
                return
            vecs = embed_batch(model, batch_texts, args.task_type, dim)
            fps_batch = [content_fingerprint(t) for t in batch_texts]
            unique_fp = len(set(fps_batch))
            unique_vec = len({tuple(v) for v in vecs})
            if unique_fp > 1 and unique_vec == 1:
                print(
                    "ERROR: This batch got one repeated vector for different texts. "
                    "Re-run with --batch-size 1 (default).",
                    file=sys.stderr,
                )
            for meta, text, vec in zip(batch_meta, batch_texts, vecs):
                fp = content_fingerprint(text)
                if fp in fp_to_vec:
                    prev_vec, prev_url = fp_to_vec[fp]
                    if prev_vec != vec:
                        print(
                            f"WARN: same text fingerprint but different vectors "
                            f"(url={meta.get('url')} vs {prev_url})",
                            file=sys.stderr,
                        )
                else:
                    fp_to_vec[fp] = (vec, str(meta.get("url")))
                rec = {
                    **meta,
                    "text_fingerprint": fp,
                    "embedding": vec,
                    "model": args.model,
                    "task_type": args.task_type,
                }
                fout.write(json.dumps(rec, ensure_ascii=False) + "\n")
            n_ok += len(batch_texts)
            batch_texts = []
            batch_meta = []
            fout.flush()

        for i, rec in enumerate(rows):
            if args.rag_chunks:
                text = rec.get("text") or ""
                if not text.strip():
                    n_skip += 1
                    continue
                if args.strip_boilerplate:
                    text = strip_fextralife_boilerplate(text)
                text = truncate_text(text, args.max_chars)
                meta = {
                    "chunk_id": rec.get("chunk_id"),
                    "page_id": rec.get("page_id"),
                    "title": rec.get("title"),
                    "url": rec.get("url"),
                    "section": rec.get("section"),
                    "source_path": rec.get("source_path"),
                }
            else:
                p = Path(rec["path"])
                if not p.is_file():
                    n_skip += 1
                    continue
                text = p.read_text(encoding="utf-8", errors="replace")
                if args.strip_boilerplate:
                    text = strip_fextralife_boilerplate(text)
                text = truncate_text(text, args.max_chars)
                meta = {
                    "id": rec.get("id"),
                    "title": rec.get("title"),
                    "url": rec.get("url"),
                    "path": str(p),
                }
            batch_texts.append(text)
            batch_meta.append(meta)
            if len(batch_texts) >= args.batch_size:
                flush()
                print(f"Embedded {n_ok}/{len(rows)} items this run ...")
                if args.sleep > 0:
                    time.sleep(args.sleep)

        flush()

    with args.output.open(encoding="utf-8") as f:
        final_count = sum(1 for ln in f if ln.strip())
    print(
        f"Done. wrote_this_run={n_ok}, total_lines_in_output={final_count}, "
        f"missing_skipped={n_skip}, output={args.output}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
