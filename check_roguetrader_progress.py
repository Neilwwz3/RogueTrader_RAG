import json
from pathlib import Path


def main() -> int:
    progress_file = Path("RogueTrader_Wiki_Free/progress.json")
    if not progress_file.exists():
        print("No progress file yet. Crawl may not have started.")
        return 1

    try:
        data = json.loads(progress_file.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"Failed to read progress file: {e}")
        return 1

    print("status:", data.get("status", "unknown"))
    print("written:", data.get("written", 0))
    print("queue:", data.get("queue_size", 0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
