"""Fresh database loads with one command: migrate, seed, generate reports, print counts.

Usage: uv run python data/load_all.py   (DATABASE_URL from env; defaults to the local compose database)
Report PDFs are files, not rows: ingest (Lane 4) creates the document rows from data/synthetic/reports/manifest.json.
"""

import gen_reports
import migrate
import seed


def main() -> None:
    print("migrations applied:", migrate.migrate() or "nothing new")
    counts = seed.seed()
    manifest = gen_reports.generate()
    print("rows:")
    for table, n in counts.items():
        print(f"  {table:10s} {n}")
    kinds: dict[str, int] = {}
    for m in manifest:
        kinds[m["kind"]] = kinds.get(m["kind"], 0) + 1
    print(f"report PDFs: {len(manifest)} {kinds}")


if __name__ == "__main__":
    main()
