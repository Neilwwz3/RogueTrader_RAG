"""
Chunk cleaned wiki markdown for RAG: heading-based splits + metadata (title, url, section).

Reads clean_index.jsonl from clean_roguetrader_wiki.py output.
"""

from __future__ import annotations

import argparse
import json
import re
import hashlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


# Trim discussion/footer (keep in sync with clean_roguetrader_wiki.cut_fextralife_page_chrome)
FOOTER_MARKERS = [
    "\nJoin the page discussion\n",
    "\nJoin the page discussion",
    "\nPOPULAR MODS\n",
    "\nPOPULAR MODS",
    "Tired of anon posting?",
    "\nSubmit\n",
    "Accept Terms and Save",
    "Load more\n",
    "Close Preview",
    "Contributions to Fextralife Wikis are licensed",
    "[![Valnet Logo]",
    "Copyright ©",
]


def strip_rag_footer(text: str) -> str:
    cut = len(text)
    for m in FOOTER_MARKERS:
        i = text.find(m)
        if i != -1:
            cut = min(cut, i)
    return text[:cut].rstrip()


def clean_section_body(text: str) -> str:
    """Drop standalone horizontal-rule lines (often empty section bodies in wiki source)."""
    out: List[str] = []
    for line in text.splitlines():
        s = line.strip()
        if s in ("---", "***", "___", "- - -"):
            continue
        out.append(line)
    return "\n".join(out).strip()


def is_junk_chunk(text: str, min_chars: int) -> bool:
    """Filter separator-only or near-empty chunks."""
    t = text.strip()
    if len(t) < min_chars:
        return True
    # Only markdown hr / whitespace
    core = re.sub(r"[\s\-_*#`>|]+", "", t)
    if len(core) < max(8, min_chars // 4):
        return True
    return False


def strip_leading_h1(text: str) -> str:
    lines = text.splitlines()
    if lines and lines[0].lstrip().startswith("# [") and "](" in lines[0]:
        return "\n".join(lines[1:]).lstrip()
    return text


def _is_heading(line: str, level: int) -> bool:
    prefix = "#" * level + " "
    if not line.startswith(prefix):
        return False
    # ### must not match as ##
    if level < 6 and line.startswith("#" * (level + 1) + " "):
        return False
    return True


def split_by_heading_level(block: str, level: int) -> List[Tuple[str, str]]:
    """Split by ## or ###. Returns [(heading_title, body), ...]. First tuple may be ('', preamble)."""
    lines = block.splitlines()
    segments: List[Tuple[str, List[str]]] = []
    cur_title = ""
    cur_buf: List[str] = []

    def flush() -> None:
        nonlocal cur_title, cur_buf
        body = "\n".join(cur_buf).strip()
        if cur_title or body:
            segments.append((cur_title, body))
        cur_buf = []

    for line in lines:
        if _is_heading(line, level):
            flush()
            cur_title = line[(level + 1) :].strip()
            cur_buf = []
        else:
            cur_buf.append(line)
    flush()

    return segments if segments else [("", block.strip())]


def heading_to_plain(title_md: str) -> str:
    """Strip markdown links: [text](url) -> text."""
    t = title_md.strip()
    m = re.match(r"^\[([^\]]+)\]\([^\)]*\)\s*$", t)
    if m:
        return m.group(1).strip()
    return t


def hard_split(text: str, max_chars: int, overlap: int) -> List[str]:
    """Split long text into overlapping windows. Prefer paragraph boundaries when safe."""
    text = text.strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]
    overlap = min(overlap, max_chars // 2)
    chunks: List[str] = []
    start = 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        window = text[start:end]
        if end < len(text):
            br = window.rfind("\n\n")
            # Only break at paragraph if it's in the second half (avoid tiny tail steps)
            if br > max_chars // 2:
                window = window[: br + 2]
                end = start + len(window)
        piece = window.strip()
        if piece:
            chunks.append(piece)
        if end >= len(text):
            break
        nxt = end - overlap
        if nxt <= start:
            nxt = start + max(1, max_chars // 4)
        start = nxt
    return chunks


def _page_has_h2(body: str) -> bool:
    return any(_is_heading(line, 2) for line in body.splitlines())


def chunk_page(
    body: str,
    page_title: str,
    max_chars: int,
    overlap: int,
) -> List[Dict[str, Any]]:
    body = strip_leading_h1(body)
    body = strip_rag_footer(body)

    sections: List[Tuple[str, str]] = []

    if not _page_has_h2(body):
        # Home-style pages: only ### blocks, no ## — treat ### as section titles
        for h3_title_raw, h3_body in split_by_heading_level(body, 3):
            h3_plain = heading_to_plain(h3_title_raw) if h3_title_raw else ""
            if not h3_plain:
                tb = clean_section_body(h3_body)
                if tb:
                    sections.append(("", tb))
            else:
                tb = clean_section_body(h3_body)
                if tb:
                    sections.append((h3_plain, tb))
    else:
        h2_blocks = split_by_heading_level(body, 2)
        for h2_title_raw, h2_body in h2_blocks:
            h2_plain = heading_to_plain(h2_title_raw) if h2_title_raw else ""

            if not h2_plain:
                tb = clean_section_body(h2_body)
                if tb:
                    sections.append(("", tb))
                continue

            h3_parts = split_by_heading_level(h2_body, 3)
            for h3_title_raw, h3_body in h3_parts:
                h3_plain = heading_to_plain(h3_title_raw) if h3_title_raw else ""
                if h3_plain:
                    sec_path = f"{h2_plain} > {h3_plain}"
                    text = clean_section_body(h3_body)
                else:
                    sec_path = h2_plain
                    text = clean_section_body(h3_body)
                if text:
                    sections.append((sec_path, text))

    if not sections:
        tb = clean_section_body(body)
        if tb:
            sections.append(("", tb))

    out_chunks: List[Dict[str, Any]] = []
    for sec_path, text in sections:
        for piece in hard_split(text, max_chars, overlap):
            out_chunks.append(
                {
                    "section": sec_path,
                    "text": piece,
                }
            )
    return out_chunks


def stable_chunk_id(page_id: str, idx: int, text: str) -> str:
    h = hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:12]
    return f"{page_id}_{idx:04d}_{h}"


def main() -> int:
    parser = argparse.ArgumentParser(description="Chunk clean wiki markdown for RAG")
    parser.add_argument(
        "--clean-index",
        type=Path,
        default=Path("RogueTrader_Wiki_Clean/clean_index.jsonl"),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("RogueTrader_Wiki_Clean/rag_chunks.jsonl"),
    )
    parser.add_argument("--max-chars", type=int, default=2500, help="Max chars per chunk before hard split")
    parser.add_argument("--overlap", type=int, default=200)
    parser.add_argument(
        "--min-chars",
        type=int,
        default=40,
        help="Drop chunks shorter than this (after cleanup); filters lone '---' etc.",
    )
    parser.add_argument("--limit", type=int, default=0, help="Only first N pages (0=all)")
    args = parser.parse_args()

    if not args.clean_index.is_file():
        print(f"Missing {args.clean_index}")
        return 1

    rows: List[Dict[str, Any]] = []
    for line in args.clean_index.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    if args.limit > 0:
        rows = rows[: args.limit]

    stats: Dict[str, Any] = {"pages": 0, "chunks": 0, "chars": 0, "skipped_junk": 0, "min_chars": args.min_chars}
    args.output.parent.mkdir(parents=True, exist_ok=True)

    with args.output.open("w", encoding="utf-8") as fout:
        for rec in rows:
            p = Path(rec["path"])
            if not p.is_file():
                continue
            raw = p.read_text(encoding="utf-8", errors="replace")
            page_id = str(rec.get("id", ""))
            title = rec.get("title") or ""
            url = rec.get("url") or ""

            parts = chunk_page(raw, title, args.max_chars, args.overlap)
            stats["pages"] += 1
            local_i = 0
            for part in parts:
                if is_junk_chunk(part["text"], args.min_chars):
                    stats["skipped_junk"] += 1
                    continue
                cid = stable_chunk_id(page_id, local_i, part["text"])
                local_i += 1
                record = {
                    "chunk_id": cid,
                    "page_id": page_id,
                    "title": title,
                    "url": url,
                    "section": part["section"],
                    "text": part["text"],
                    "source_path": str(p.resolve()),
                }
                fout.write(json.dumps(record, ensure_ascii=False) + "\n")
                stats["chunks"] += 1
                stats["chars"] += len(part["text"])

    report_path = args.output.with_name("rag_chunk_report.json")
    report_path.write_text(
        json.dumps(
            {
                **stats,
                "avg_chars_per_chunk": round(stats["chars"] / stats["chunks"], 1)
                if stats["chunks"]
                else 0,
                "output": str(args.output.resolve()),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(json.dumps(stats, indent=2))
    print(f"Wrote {args.output}")
    print(f"Wrote {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
