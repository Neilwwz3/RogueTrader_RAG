import argparse
import json
from pathlib import Path

import faiss
import numpy as np


def main() -> int:
    parser = argparse.ArgumentParser(description="Build FAISS index from chunk_embeddings.jsonl")
    parser.add_argument(
        "--input",
        type=Path,
        default=Path("RogueTrader_Wiki_Clean/chunk_embeddings.jsonl"),
    )
    parser.add_argument(
        "--index-out",
        type=Path,
        default=Path("RogueTrader_Wiki_Clean/faiss.index"),
    )
    parser.add_argument(
        "--meta-out",
        type=Path,
        default=Path("RogueTrader_Wiki_Clean/faiss_meta.jsonl"),
    )
    parser.add_argument(
        "--rag-chunks",
        type=Path,
        default=Path("RogueTrader_Wiki_Clean/rag_chunks.jsonl"),
        help="Optional chunk source to backfill text by chunk_id",
    )
    parser.add_argument("--normalize", action="store_true", default=True)
    parser.add_argument("--no-normalize", dest="normalize", action="store_false")
    args = parser.parse_args()

    if not args.input.is_file():
        print(f"Input not found: {args.input}")
        return 1

    text_by_chunk = {}
    if args.rag_chunks.is_file():
        with args.rag_chunks.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                cid = obj.get("chunk_id")
                if cid is not None:
                    text_by_chunk[str(cid)] = obj.get("text", "")

    vectors = []
    metas = []
    bad_lines = 0
    with args.input.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                bad_lines += 1
                continue
            emb = obj.get("embedding")
            if not emb:
                continue
            vectors.append(emb)
            cid = obj.get("chunk_id")
            metas.append(
                {
                    "chunk_id": cid,
                    "page_id": obj.get("page_id"),
                    "title": obj.get("title"),
                    "url": obj.get("url"),
                    "section": obj.get("section"),
                    "source_path": obj.get("source_path"),
                    "text": text_by_chunk.get(str(cid), obj.get("text", "")),
                }
            )

    if not vectors:
        print("No embeddings found in input.")
        return 1

    x = np.asarray(vectors, dtype="float32")
    dim = x.shape[1]
    if args.normalize:
        faiss.normalize_L2(x)
    index = faiss.IndexFlatIP(dim)
    index.add(x)

    args.index_out.parent.mkdir(parents=True, exist_ok=True)
    faiss.write_index(index, str(args.index_out))
    with args.meta_out.open("w", encoding="utf-8") as f:
        for m in metas:
            f.write(json.dumps(m, ensure_ascii=False) + "\n")

    print(f"Indexed vectors: {x.shape[0]}, dim: {dim}, bad_lines_skipped: {bad_lines}")
    print(f"Index: {args.index_out}")
    print(f"Meta : {args.meta_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
