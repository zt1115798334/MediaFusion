"""Enrichment benchmark: measures the real cost of TMDB scraping through enrich_media().

Usage:
    .venv\\Scripts\\python.exe scripts\\bench_enrich.py --items 24
    .venv\\Scripts\\python.exe scripts\\bench_enrich.py --items 24 --duplicates 2

It builds a throw-away SQLite database + artwork directory, seeds it with a
realistic TVBox-style library (Chinese titles, wrong years, noisy names), then
runs the production enrichment path sequentially and prints timing statistics.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FIXTURE: list[tuple[str, str, int | None]] = [
    ("流浪地球", "movie", 2019),
    ("战狼2", "movie", 2017),
    ("肖申克的救赎", "movie", 1994),
    ("泰坦尼克号", "movie", 1997),
    ("阿凡达", "movie", 2009),
    ("让子弹飞", "movie", 2010),
    ("蜘蛛侠：平行宇宙", "movie", 2018),
    ("疯狂的石头", "movie", 2006),
    ("我不是药神", "movie", 2018),
    ("无双", "movie", 2018),
    ("老友记", "tv", 1994),
    ("纸牌屋", "tv", 2013),
    ("权力的游戏", "tv", 2011),
    ("甄嬛传", "tv", 2011),
    ("绝命毒师", "tv", 2008),
    ("琅琊榜", "tv", 2015),
    # noisy / unmatchable rows, typical of TVBox sources
    ("【高清修复版】某年某月 1080P", "movie", None),
    ("测试频道合集 001", "movie", None),
    # wrong year, should still be matchable with tolerance
    ("流浪地球", "movie", 2021),
    ("老友记", "tv", 2004),
]


def build_library(items: int, duplicates: int) -> list[tuple[str, str, int | None]]:
    rows: list[tuple[str, str, int | None]] = []
    while len(rows) < items:
        for entry in FIXTURE:
            for _ in range(duplicates):
                rows.append(entry)
                if len(rows) >= items:
                    return rows
    return rows


async def run(items: int, duplicates: int, keep: bool, mode: str = "sequential") -> int:
    tmpdir = Path(tempfile.mkdtemp(prefix="mf-bench-"))
    db_path = tmpdir / "bench.db"
    artwork = tmpdir / "artwork"
    os.environ["DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"
    os.environ["ARTWORK_DIR"] = artwork.as_posix()
    os.environ["HTTP_TIMEOUT_SECONDS"] = "20"

    from mediafusion.config import get_settings

    get_settings.cache_clear()

    from mediafusion.database import SessionLocal, init_db
    from mediafusion.enrichment import enrich_batch, enrich_media
    from mediafusion.models import Media, Season
    from mediafusion.normalizers import normalize_title
    from sqlalchemy import func, select

    init_db()
    library = build_library(items, duplicates)
    with SessionLocal() as session:
        for title, media_type, year in library:
            session.add(Media(title=title, normalized_title=normalize_title(title),
                              media_type=media_type, year=year))
        session.commit()

    timings: list[float] = []
    results = {"matched": 0, "review": 0, "failed": 0}
    failed_ms: list[float] = []
    started = time.monotonic()
    with SessionLocal() as session:
        pending_ids = session.scalars(
            select(Media.id).where(Media.tmdb_id.is_(None))
            .order_by(Media.id).limit(items)
        ).all()
        if mode == "batch":
            rows = [session.get(Media, media_id) for media_id in pending_ids]
            batch = await enrich_batch(session, rows)
            for key in results:
                results[key] = batch.get(key, 0)
            print(f"batch: {batch}")
        else:
            for media_id in pending_ids:
                media = session.get(Media, media_id)
                one_start = time.monotonic()
                try:
                    enriched = await enrich_media(session, media)
                    results[enriched.status if enriched.status in results else "failed"] += 1
                except Exception as exc:  # noqa: BLE001
                    session.rollback()
                    results["failed"] += 1
                    failed_ms.append(round((time.monotonic() - one_start) * 1000))
                    print(f"  ! {media.title}: {type(exc).__name__}: {exc}"[:160])
                timings.append((time.monotonic() - one_start) * 1000)

    wall = time.monotonic() - started
    artwork_files = list(artwork.glob("*")) if artwork.is_dir() else []
    artwork_bytes = sum(p.stat().st_size for p in artwork_files if p.is_file())
    with SessionLocal() as session:
        seasons = session.scalar(select(func.count(Season.id))) or 0

    print("\n=== result ===")
    print(f"items          : {len(timings)}")
    print(f"matched/review/failed : {results['matched']}/{results['review']}/{results['failed']}")
    print(f"wall clock     : {wall:.1f} s  ({wall / max(len(timings), 1):.2f} s/item)")
    if timings:
        ordered = sorted(timings)
        print(f"per item ms    : mean {statistics.mean(timings):.0f} | "
              f"median {statistics.median(timings):.0f} | "
              f"p90 {ordered[int(len(ordered) * 0.9) - 1]:.0f} | max {ordered[-1]:.0f}")
    print(f"artwork files  : {len(artwork_files)} ({artwork_bytes / 1024 / 1024:.1f} MB)")
    print(f"season rows    : {seasons}")
    print(f"throughput     : {len(timings) / wall * 60:.1f} items/min")
    if failed_ms:
        print(f"first failures ms: {failed_ms[:3]}")

    with SessionLocal() as session:
        print("\n--- per item ---")
        for row in session.scalars(select(Media).order_by(Media.id).limit(items)):
            extra = ""
            if row.media_type == "tv" and row.tmdb_id:
                season_rows = session.scalars(select(Season).where(
                    Season.media_id == row.id)).all()
                extra = (f" | seasons={len(season_rows)} "
                         f"posters={sum(1 for s in season_rows if s.poster_path)}")
            print(f"  {row.enrichment_status:8s} {row.title[:28]:30s} "
                  f"{row.year or '-'} tmdb={row.tmdb_id}{extra}")

    if keep:
        print(f"kept temp dir  : {tmpdir}")
    else:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--items", type=int, default=24)
    parser.add_argument("--duplicates", type=int, default=1)
    parser.add_argument("--mode", choices=("sequential", "batch"), default="sequential")
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args()
    return asyncio.run(run(args.items, args.duplicates, args.keep, args.mode))


if __name__ == "__main__":
    raise SystemExit(main())
