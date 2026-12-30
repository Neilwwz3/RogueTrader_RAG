import argparse
import asyncio
import json
import re
import time
from collections import deque
from pathlib import Path
from typing import List, Set
from urllib.parse import urljoin, urlparse, urldefrag
from urllib.robotparser import RobotFileParser

from bs4 import BeautifulSoup
from markdownify import markdownify as md
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from playwright.async_api import async_playwright


DEFAULT_START = "https://roguetrader.wiki.fextralife.com/"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36 "
    "RogueTraderRAGCrawler/1.0"
)


def sanitize_filename(text: str, max_len: int = 120) -> str:
    text = text.strip().replace("\\", "_").replace("/", "_")
    text = re.sub(r"[^a-zA-Z0-9._\-\u4e00-\u9fff]+", "_", text)
    text = re.sub(r"_+", "_", text).strip("_")
    if not text:
        text = "page"
    return text[:max_len]


def normalize_url(base: str, href: str) -> str:
    url = urljoin(base, href)
    url, _ = urldefrag(url)
    parsed = urlparse(url)
    clean = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
    if clean.endswith("/"):
        return clean
    return clean


def same_host(url: str, host: str) -> bool:
    return urlparse(url).netloc == host


def build_robot_checker(start_url: str) -> RobotFileParser:
    p = urlparse(start_url)
    robots_url = f"{p.scheme}://{p.netloc}/robots.txt"
    rp = RobotFileParser()
    rp.set_url(robots_url)
    try:
        rp.read()
    except Exception:
        # 读不到 robots 时不阻断，后续按礼貌速率抓取
        pass
    return rp


def write_progress(output_dir: Path, data: dict) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "progress.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def load_existing_urls(index_path: Path) -> List[str]:
    if not index_path.exists():
        return []
    urls: List[str] = []
    for line in index_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            u = obj.get("url")
            if isinstance(u, str) and u:
                urls.append(u)
        except Exception:
            continue
    return urls


def load_failed_urls(failed_urls_path: Path) -> List[str]:
    if not failed_urls_path.exists():
        return []
    out: List[str] = []
    for line in failed_urls_path.read_text(encoding="utf-8").splitlines():
        u = line.strip()
        if u:
            out.append(u)
    return out


async def crawl(start_url: str, output_dir: Path, limit: int, delay_ms: int, resume: bool) -> None:
    parsed = urlparse(start_url)
    host = parsed.netloc
    rp = build_robot_checker(start_url)

    pages_dir = output_dir / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)
    index_path = output_dir / "index.jsonl"
    failed_urls_path = output_dir / "failed_urls.txt"
    existing_urls = load_existing_urls(index_path) if resume else []
    existing_set = set(existing_urls)
    retry_failed = load_failed_urls(failed_urls_path) if resume else []

    initial_queue: List[str] = []
    for u in retry_failed + [start_url]:
        if same_host(u, host) and u not in initial_queue and u not in existing_set:
            initial_queue.append(u)
    q = deque(initial_queue or [start_url])
    seen: Set[str] = set()
    queued: Set[str] = set(q)
    written = len(existing_urls)
    skipped_by_robots = 0
    failed_urls = []
    started_at = int(time.time())
    append_mode = resume and index_path.exists()
    if resume:
        print(f"Resume mode ON. existing={len(existing_urls)}, retry_failed={len(retry_failed)}")
    else:
        print("Resume mode OFF. starting fresh.")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        # 关闭 JS，避免站点广告/统计脚本触发二次跳转抢占导航
        ctx = await browser.new_context(user_agent=UA, java_script_enabled=False)

        with index_path.open("a" if append_mode else "w", encoding="utf-8") as out:
            while q and written < limit:
                url = q.popleft()
                queued.discard(url)
                if url in seen:
                    continue
                seen.add(url)

                if not rp.can_fetch(UA, url):
                    skipped_by_robots += 1
                    print(f"[robots skip] {url}")
                    continue

                print(f"[{written + 1}/{limit}] Fetching: {url}")
                html = ""
                title = "untitled"
                success = False
                last_err = None
                for attempt in (1, 2):
                    page = await ctx.new_page()
                    try:
                        await page.goto(url, wait_until="domcontentloaded", timeout=45000)
                        await page.wait_for_timeout(300)
                        # 命中 chrome-error 页面时直接重试
                        if page.url.startswith("chrome-error://"):
                            raise RuntimeError(f"chrome error page: {page.url}")
                        html = await page.content()
                        title = (await page.title()) or "untitled"
                        success = True
                        await page.close()
                        break
                    except PlaywrightTimeoutError:
                        last_err = "timeout"
                    except Exception as e:
                        last_err = str(e)
                    finally:
                        if not page.is_closed():
                            await page.close()

                    await asyncio.sleep(0.8)

                if not success:
                    print(f"[error] {url} -> {last_err}")
                    failed_urls.append({"url": url, "error": last_err})
                    continue

                soup = BeautifulSoup(html, "lxml")
                main = soup.select_one("main") or soup.select_one("#content") or soup.body
                if main is None:
                    continue

                markdown = md(str(main), heading_style="ATX").strip()
                if markdown and url not in existing_set:
                    written += 1
                    safe = sanitize_filename(f"{written:04d}_{title}")
                    md_path = pages_dir / f"{safe}.md"
                    md_path.write_text(markdown, encoding="utf-8")

                    rec = {"id": str(written), "title": title, "url": url, "path": str(md_path)}
                    out.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    out.flush()
                    existing_set.add(url)

                progress = {
                    "status": "scraping",
                    "written": written,
                    "limit": limit,
                    "queue_size": len(q),
                    "seen": len(seen),
                    "robots_skipped": skipped_by_robots,
                    "current_url": url,
                    "started_at": started_at,
                    "updated_at": int(time.time()),
                }
                write_progress(output_dir, progress)

                for a in soup.select("a[href]"):
                    href = a.get("href", "").strip()
                    if not href or href.startswith(("javascript:", "mailto:", "tel:")):
                        continue
                    nxt = normalize_url(url, href)
                    if same_host(nxt, host) and nxt not in seen and nxt not in queued:
                        q.append(nxt)
                        queued.add(nxt)

                await asyncio.sleep(max(delay_ms, 0) / 1000.0)

        await ctx.close()
        await browser.close()

    write_progress(
        output_dir,
        {
            "status": "completed",
            "written": written,
            "limit": limit,
            "queue_size": len(q),
            "seen": len(seen),
            "robots_skipped": skipped_by_robots,
            "started_at": started_at,
            "updated_at": int(time.time()),
        },
    )

    discovered_urls_path = output_dir / "discovered_urls.txt"
    frontier_urls_path = output_dir / "frontier_urls.txt"
    failed_urls_path = output_dir / "failed_urls.txt"
    report_path = output_dir / "crawl_report.json"

    discovered_urls_path.write_text(
        "\n".join(sorted(seen)),
        encoding="utf-8",
    )
    frontier_urls_path.write_text(
        "\n".join(sorted(q)),
        encoding="utf-8",
    )
    failed_urls_path.write_text(
        "\n".join(item["url"] for item in failed_urls),
        encoding="utf-8",
    )
    report = {
        "status": "completed",
        "written": written,
        "limit": limit,
        "resumed": resume,
        "existing_before_run": len(existing_urls),
        "seen": len(seen),
        "queue_left": len(q),
        "estimated_reachable_total": len(seen) + len(q),
        "robots_skipped": skipped_by_robots,
        "failed": len(failed_urls),
        "coverage_by_seen": round((written / len(seen) * 100), 2) if seen else 0,
        "coverage_by_candidates": round(
            (written / (written + skipped_by_robots + len(failed_urls)) * 100), 2
        )
        if (written + skipped_by_robots + len(failed_urls)) > 0
        else 0,
        "started_at": started_at,
        "updated_at": int(time.time()),
    }
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(
        f"Done. total_pages={written}, newly_added={max(0, written - len(existing_urls))}, "
        f"seen_this_run={len(seen)}, robots_skipped={skipped_by_robots}"
    )
    print(f"Output: {output_dir}")
    print(f"Report: {report_path}")
    print(f"Frontier URLs: {frontier_urls_path}")
    print(f"Failed URLs: {failed_urls_path}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Free local crawler for Rogue Trader wiki (Playwright)")
    parser.add_argument("--url", default=DEFAULT_START)
    parser.add_argument("--limit", type=int, default=300)
    parser.add_argument("--delay-ms", type=int, default=1500)
    parser.add_argument("--output-dir", default="RogueTrader_Wiki_Free")
    parser.add_argument("--resume", action="store_true", default=True)
    parser.add_argument("--no-resume", dest="resume", action="store_false")
    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    write_progress(
        output_dir,
        {
            "status": "starting",
            "written": 0,
            "limit": args.limit,
            "queue_size": 1,
            "seen": 0,
            "robots_skipped": 0,
            "current_url": args.url,
            "resume": args.resume,
            "started_at": int(time.time()),
            "updated_at": int(time.time()),
        },
    )

    asyncio.run(crawl(args.url, output_dir, args.limit, args.delay_ms, args.resume))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
