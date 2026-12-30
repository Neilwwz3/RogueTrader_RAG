import argparse
import json
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="Rebuild FAISS meta with text from rag_chunks by chunk_id")
    parser.add_argument(
        "--meta-in",
        type=Path,
        default=Path("RogueTrader_Wiki_Clean/faiss_meta.jsonl"),
    )
    parser.add_argument(
        "--rag-chunks",
        type=Path,
        default=Path("RogueTrader_Wiki_Clean/rag_chunks.jsonl"),
    )
    parser.add_argument(
        "--meta-out",
        type=Path,
        default=Path("RogueTrader_Wiki_Clean/faiss_meta.jsonl"),
    )
    args = parser.parse_args()

    if not args.meta_in.is_file() or not args.rag_chunks.is_file():
        print("Missing meta-in or rag-chunks file.")
        return 1

    text_by_chunk = {}
    with args.rag_chunks.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            cid = obj.get("chunk_id")
            if cid is not None:
                text_by_chunk[str(cid)] = obj.get("text", "")

    total = 0
    filled = 0
    args.meta_out.parent.mkdir(parents=True, exist_ok=True)
    with args.meta_in.open(encoding="utf-8") as fin, args.meta_out.open("w", encoding="utf-8") as fout:
        for line in fin:
            line = line.strip()
            if not line:
                continue
            total += 1
            obj = json.loads(line)
            cid = obj.get("chunk_id")
            if cid is not None:
                txt = text_by_chunk.get(str(cid))
                if txt is not None:
                    obj["text"] = txt
                    filled += 1
            fout.write(json.dumps(obj, ensure_ascii=False) + "\n")

    print(f"Done. total_meta={total}, text_filled={filled}, output={args.meta_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
