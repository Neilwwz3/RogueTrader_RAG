"""
Clean Rogue Trader wiki markdown (Fextralife crawl) for RAG / embedding.

Reads index.jsonl + raw pages, writes cleaned markdown + clean_index.jsonl.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple


def sanitize_filename(text: str, max_len: int = 100) -> str:
    text = text.strip().replace("\\", "_").replace("/", "_")
    text = re.sub(r"[^a-zA-Z0-9._\-\u4e00-\u9fff]+", "_", text)
    text = re.sub(r"_+", "_", text).strip("_")
    if not text:
        text = "page"
    return text[:max_len]


def strip_fextralife_boilerplate(text: str) -> str:
    """Keep from first article H1: `# [Title | Rogue Trader Wiki](url)`."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        stripped = line.lstrip()
        if stripped.startswith("# [") and "](" in stripped:
            return "\n".join(lines[i:])
    return text


def strip_trailing_nav_noise(text: str) -> str:
    """Remove common trailing forum / thread blocks if present at end of file."""
    lines = text.splitlines()
    # Drop trailing empty lines first
    while lines and not lines[-1].strip():
        lines.pop()
    # Heuristic: if last ~15 lines are mostly "Posted", "Thread", "Reply" style, trim from first "---" near end
    tail = "\n".join(lines[-20:]).lower()
    if "thread starter" in tail or "reply by" in tail and "fextralife" in tail:
        for i in range(len(lines) - 1, max(0, len(lines) - 80), -1):
            if lines[i].strip() == "---":
                lines = lines[:i]
                break
    return "\n".join(lines)


def cut_fextralife_page_chrome(text: str) -> str:
    """Remove in-page editor / forum / Valnet tail that often appears below article body."""
    markers = [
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
    cut = len(text)
    for m in markers:
        i = text.find(m)
        if i != -1:
            cut = min(cut, i)
    return text[:cut].rstrip()


def collapse_blank_lines(text: str, max_consecutive: int = 2) -> str:
    lines = text.splitlines()
    out: List[str] = []
    blank_run = 0
    for line in lines:
        if not line.strip():
            blank_run += 1
            if blank_run <= max_consecutive:
                out.append("")
        else:
            blank_run = 0
            out.append(line.rstrip())
    return "\n".join(out).strip() + "\n"


def drop_redundant_image_only_lines(text: str) -> str:
    """Remove standalone Fextralife header logo lines (repeat site chrome)."""
    lines = text.splitlines()
    filtered: List[str] = []
    for line in lines:
        s = line.strip()
        if s.startswith("[![") and "fextralife" in s.lower() and (
            "logo-short.svg" in s or "logo.svg" in s or "logo-short" in s
        ):
            continue
        filtered.append(line)
    return "\n".join(filtered)


_MD_LINK_RE = re.compile(r"\[[^\]]+\]\([^)]+\)")


def _link_only_line(line: str) -> bool:
    s = line.strip()
    if not s:
        return False
    stripped = _MD_LINK_RE.sub("", s)
    stripped = re.sub(r"[\s|*#>\-:+◆♦\u00a0]+", "", stripped)
    return stripped == ""


def compress_link_hubs(text: str) -> str:
    """Compress huge same-category link hubs into short markers."""
    lines = text.splitlines()
    out: List[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        s = line.strip()

        # Pattern A: giant one-line link bars (often with ♦ separators)
        link_count = len(_MD_LINK_RE.findall(s))
        if link_count >= 8 or ("♦" in s and link_count >= 4):
            out.append(f"[Related links removed: {link_count} entries]")
            i += 1
            continue

        # Pattern B: long runs of heading-like link-only lines (gallery nav blocks)
        if s.startswith("####") and _link_only_line(s):
            j = i
            cnt = 0
            while j < len(lines):
                sj = lines[j].strip()
                if sj.startswith("####") and _link_only_line(sj):
                    cnt += 1
                    j += 1
                    continue
                if sj == "":
                    j += 1
                    continue
                break
            if cnt >= 8:
                out.append(f"[Gallery links removed: {cnt} items]")
                i = j
                continue

        out.append(line)
        i += 1

    return "\n".join(out)


def drop_icon_nav_blocks(text: str) -> str:
    """Drop accessory/category icon nav pairs like [![...]] + 'Boots](/Boots...)'."""
    lines = text.splitlines()
    out: List[str] = []
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if s.startswith("[![") and i + 1 < len(lines):
            s2 = lines[i + 1].strip()
            # Typical broken nav pair: image line + bare "Category](/Category...)"
            if "](/" in s2:
                i += 2
                continue
        out.append(lines[i])
        i += 1
    return "\n".join(out)


def compress_large_markdown_tables(text: str, min_rows: int = 25) -> str:
    """Compress giant markdown tables (usually comparison hubs) into a single marker line."""
    lines = text.splitlines()
    out: List[str] = []
    i = 0
    while i < len(lines):
        if lines[i].lstrip().startswith("|"):
            j = i
            while j < len(lines) and lines[j].lstrip().startswith("|"):
                j += 1
            row_count = j - i
            if row_count >= min_rows:
                out.append(f"[Large comparison table removed: {row_count} rows]")
                i = j
                continue
        out.append(lines[i])
        i += 1
    return "\n".join(out)


def clean_page(raw: str) -> Tuple[str, Dict[str, Any]]:
    stats: Dict[str, Any] = {}
    before = len(raw)
    t = raw.replace("\r\n", "\n").replace("\r", "\n")
    t = strip_fextralife_boilerplate(t)
    t = drop_redundant_image_only_lines(t)
    t = drop_icon_nav_blocks(t)
    t = compress_link_hubs(t)
    t = compress_large_markdown_tables(t)
    t = strip_trailing_nav_noise(t)
    t = cut_fextralife_page_chrome(t)
    t = collapse_blank_lines(t)
    after = len(t)
    stats["chars_before"] = before
    stats["chars_after"] = after
    stats["reduction_ratio"] = round(1.0 - after / before, 4) if before else 0.0
    return t, stats


def main() -> int:
    parser = argparse.ArgumentParser(description="Clean Rogue Trader wiki markdown corpus")
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=Path("RogueTrader_Wiki_Free"),
        help="Directory containing index.jsonl and pages/",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("RogueTrader_Wiki_Clean"),
        help="Output directory for clean_index.jsonl and pages/",
    )
    parser.add_argument("--dry-run", action="store_true", help="Only print aggregate stats, no files")
    args = parser.parse_args()

    index_path = args.input_dir / "index.jsonl"
    if not index_path.is_file():
        print(f"Missing index: {index_path}")
        return 1

    rows: List[Dict[str, Any]] = []
    for line in index_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))

    out_pages = args.output_dir / "pages"
    if not args.dry_run:
        out_pages.mkdir(parents=True, exist_ok=True)

    total_before = 0
    total_after = 0
    empty_out = 0
    missing = 0

    clean_rows: List[Dict[str, Any]] = []

    for rec in rows:
        src = Path(rec["path"])
        if not src.is_file():
            missing += 1
            continue
        raw = src.read_text(encoding="utf-8", errors="replace")
        cleaned, st = clean_page(raw)
        total_before += st["chars_before"]
        total_after += st["chars_after"]
        if len(cleaned.strip()) < 50:
            empty_out += 1

        rid = rec.get("id", "0")
        title = rec.get("title") or "untitled"
        safe = sanitize_filename(f"{rid}_{title}")
        rel_path = f"pages/{safe}.md"
        out_path = args.output_dir / rel_path

        if not args.dry_run:
            out_path.write_text(cleaned, encoding="utf-8")

        clean_rows.append(
            {
                "id": str(rec.get("id", "")),
                "title": rec.get("title"),
                "url": rec.get("url"),
                "path": str(out_path.resolve()) if not args.dry_run else str(out_path),
                "source_path": str(src.resolve()),
            }
        )

    report = {
        "pages_in_index": len(rows),
        "pages_written": len(clean_rows),
        "missing_source_files": missing,
        "very_short_after_clean": empty_out,
        "total_chars_before": total_before,
        "total_chars_after": total_after,
        "overall_reduction": round(1.0 - total_after / total_before, 4) if total_before else 0.0,
    }

    if not args.dry_run:
        args.output_dir.mkdir(parents=True, exist_ok=True)
        idx_out = args.output_dir / "clean_index.jsonl"
        with idx_out.open("w", encoding="utf-8") as f:
            for r in clean_rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        (args.output_dir / "clean_report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.dry_run:
        print("(dry-run: no files written)")
    else:
        print(f"Wrote: {args.output_dir / 'clean_index.jsonl'}")
        print(f"Wrote: {args.output_dir / 'clean_report.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
