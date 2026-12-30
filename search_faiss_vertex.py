import argparse
import json
import os
from pathlib import Path

import faiss
import numpy as np
import vertexai
from vertexai.language_models import TextEmbeddingInput, TextEmbeddingModel


def load_meta(path: Path):
    out = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Search FAISS index with Vertex query embedding")
    parser.add_argument("--query", required=True, help="Chinese or English query text")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--project", default=os.getenv("GOOGLE_CLOUD_PROJECT"), required=not os.getenv("GOOGLE_CLOUD_PROJECT"))
    parser.add_argument("--location", default="us-central1")
    parser.add_argument("--model", default="gemini-embedding-001")
    parser.add_argument(
        "--credentials",
        default=os.getenv("GOOGLE_APPLICATION_CREDENTIALS", ""),
    )
    parser.add_argument(
        "--index",
        type=Path,
        default=Path("RogueTrader_Wiki_Clean/faiss.index"),
    )
    parser.add_argument(
        "--meta",
        type=Path,
        default=Path("RogueTrader_Wiki_Clean/faiss_meta.jsonl"),
    )
    args = parser.parse_args()

    if not args.index.is_file() or not args.meta.is_file():
        print("Missing FAISS index or meta file. Run build_faiss_index.py first.")
        return 1
    if not Path(args.credentials).is_file():
        print(f"Credentials file not found: {args.credentials}")
        return 1

    os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = str(Path(args.credentials).resolve())
    vertexai.init(project=args.project, location=args.location)
    model = TextEmbeddingModel.from_pretrained(args.model)

    emb = model.get_embeddings([TextEmbeddingInput(args.query, "RETRIEVAL_QUERY")])[0].values
    q = np.asarray([emb], dtype="float32")
    faiss.normalize_L2(q)

    index = faiss.read_index(str(args.index))
    meta = load_meta(args.meta)
    scores, ids = index.search(q, args.top_k)

    for rank, (score, idx) in enumerate(zip(scores[0], ids[0]), start=1):
        if idx < 0 or idx >= len(meta):
            continue
        m = meta[idx]
        print(f"[{rank}] score={score:.4f}")
        print(f" title  : {m.get('title')}")
        print(f" section: {m.get('section')}")
        print(f" url    : {m.get('url')}")
        text = (m.get("text") or "").replace("\n", " ").replace("\xa0", " ").strip()
        snippet = text[:220].encode("gbk", errors="replace").decode("gbk", errors="replace")
        print(f" snippet: {snippet}")
        print("")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
