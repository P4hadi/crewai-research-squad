"""Re-run CrewAI writing phase for Session 5 with patched grounding rules."""
import asyncio
import sqlite3
from datetime import datetime, timezone

from backend.main import run_writing_phase_task


def load_approved_sources(session_id: int = 5):
    conn = sqlite3.connect("research.db")
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT id, title, url, snippet FROM sources WHERE session_id=? AND status='approved'",
        (session_id,),
    ).fetchall()
    conn.close()
    return [
        {"id": r["id"], "title": r["title"], "url": r["url"], "snippet": r["snippet"]}
        for r in rows
    ]


async def main():
    sources = load_approved_sources()
    print(f"Loaded {len(sources)} approved sources for Session 5")
    for s in sources:
        print(f"  [{s['id']}] {s['title'][:60]}... -> {s['url']}")

    output_file = "output/session_5_regenerated.md"
    topic = "Addiction of Phone"

    start_time = datetime.now(timezone.utc)
    print(f"\nStarting writing phase at {start_time.strftime('%H:%M:%S')}...")
    await run_writing_phase_task(5, topic, sources, output_file)
    end_time = datetime.now(timezone.utc)

    duration = (end_time - start_time).total_seconds()
    print(f"\nWriting phase completed in {int(duration // 60)}m {int(duration % 60)}s ({duration:.1f}s total)")
    print(f"Output file: {output_file}")

    if os.path.exists(output_file):
        with open(output_file, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        print(f"\nWord count: {len(content.split())}")
        print(f"First 500 chars:\n{content[:500]}")
    else:
        print("Output file not created!")
    return content if os.path.exists(output_file) else None


import os

if __name__ == "__main__":
    asyncio.run(main())
