"""Run the same pipeline as the dashboard and export a reproducible brief."""

import argparse
import json
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from analytics import (
    FIRST_DAY, MAX_DAYS, breakdown, dallas_now, fetch_requests, metrics,
    operational_scope, prepare, read_export, recent_window, weekly_volume,
)
from demo import DEMO_AS_OF, DEMO_END, DEMO_START, demo_requests


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat, help="First creation date, YYYY-MM-DD")
    parser.add_argument("--end", type=date.fromisoformat, help="Last creation date, inclusive")
    parser.add_argument("--demo", action="store_true", help="Use the fixed fictional dataset")
    parser.add_argument("--csv", type=Path, help="Use a downloaded Dallas OpenData CSV")
    parser.add_argument("--as-of", type=pd.Timestamp, help="CSV export time, Dallas-local ISO timestamp")
    parser.add_argument("--out", type=Path, default=Path("analysis_output"))
    args = parser.parse_args()
    if (args.start is None) != (args.end is None) or (args.demo and args.start is not None):
        parser.error("Supply both dates for a live run, or use --demo on its own.")
    if args.csv and (args.demo or args.as_of is None or args.start is None):
        parser.error("CSV mode requires --start, --end, and the local --as-of export time.")
    if args.as_of is not None and (not args.csv or pd.isna(args.as_of) or args.as_of.tzinfo is not None):
        parser.error("--as-of is for CSV mode and must be a Dallas-local timestamp without a UTC offset.")

    if args.demo:
        start, end = DEMO_START, DEMO_END
        records, as_of = demo_requests(), DEMO_AS_OF
        source = "Fictional offline demo"
    elif args.csv:
        start, end, as_of = args.start, args.end, args.as_of
        if not FIRST_DAY <= start <= end <= as_of.date():
            parser.error(f"Dates must be ordered and fall between {FIRST_DAY} and {as_of.date()}.")
        records = read_export(args.csv, start, end)
        source = "Dallas OpenData d7e7-envw (portal CSV export)"
    else:
        today = dallas_now().date()
        start, end = (args.start, args.end) if args.start is not None else recent_window(today)
        if not FIRST_DAY <= start <= end <= today:
            parser.error(f"Dates must be ordered and fall between {FIRST_DAY} and {today}.")
        # The CLI can cover multiple API windows. The dashboard bounds each interactive load.
        records = []
        cursor = start
        while cursor <= end:
            page_end = min(end, cursor + timedelta(days=MAX_DAYS - 1))
            batch, as_of = fetch_requests(cursor, page_end)
            records.extend(batch)
            cursor = page_end + timedelta(days=1)
        source = "Dallas OpenData d7e7-envw (live API)"

    frame, quality = prepare(records, as_of)
    scoped = operational_scope(frame)
    summary = {
        "source": source,
        "creation_start": start.isoformat(),
        "creation_end_inclusive": end.isoformat(),
        "extraction_completed_dallas_time": as_of.isoformat(),
        "metrics": metrics(scoped),
        "source_quality": quality,
        "window_quality": {
            "test_requests": int(frame["is_test"].sum()),
            "city_marked_duplicates": int(frame["state"].eq("Marked duplicate").sum()),
            "eligible_unmapped_status": int(scoped["state"].eq("Unmapped").sum()),
        },
    }
    summaries = {
        "weekly_intake": weekly_volume(scoped, start, end),
        "by_department": breakdown(scoped, "department"),
        "by_service_type": breakdown(scoped, "service_type"),
        "by_council_district": breakdown(scoped, "district"),
    }
    args.out.mkdir(parents=True, exist_ok=True)
    for name, table in summaries.items():
        # Unavailable estimates remain empty in CSV.
        table.to_csv(args.out / f"{name}.csv", index=False)
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    snapshot = {"summary": summary, **{
        name: json.loads(table.to_json(orient="records", date_format="iso"))
        for name, table in summaries.items()
    }}
    (args.out / "snapshot.json").write_text(
        json.dumps(snapshot, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
