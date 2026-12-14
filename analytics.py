"""Dallas 311 intake, source validation, and operating metrics."""

import os
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

SOURCE = "https://www.dallasopendata.com/Services/311-Service-Requests-October-1-2020-to-Present/d7e7-envw/about_data"
API = "https://www.dallasopendata.com/resource/d7e7-envw.json"
FIRST_DAY = date(2020, 10, 1)
MAX_DAYS = 92
PAGE_SIZE = 10_000
FIELDS = {
    "service_request_number": "request_id",
    "created_date": "created_at",
    "closed_date": "closed_at",
    "update_date": "updated_at",
    "overall_service_request_due_date": "due_at",
    "department": "department",
    "service_request_type": "service_type",
    "city_council_district": "district",
    "status": "status",
    "lat_location": "location",
}
CSV_FIELDS = {
    "Service Request Number": "service_request_number",
    "Created Date": "created_date",
    "Closed Date": "closed_date",
    "Update Date": "update_date",
    "Overall Service Request Due Date": "overall_service_request_due_date",
    "Department": "department",
    "Service Request Type": "service_request_type",
    "City Council District": "city_council_district",
    "Status": "status",
    "Lat_Long Location": "lat_location",
}
OPEN_STATUSES = {"new", "open", "in progress", "escalated", "assigned", "reopened", "pending", "on hold"}
OTHER_TERMINAL = {"closed (transferred)", "canceled", "cancelled", "transferred"}
UNKNOWN = "Unknown"
PORTAL_DATE_FORMAT = "%Y %b %d %I:%M:%S %p"


def dallas_now():
    return pd.Timestamp(datetime.now(ZoneInfo("America/Chicago")).replace(tzinfo=None))


def recent_window(today):
    # Eight Monday–Sunday weeks, with a short buffer for source publication.
    cutoff = today - timedelta(days=2)
    monday = cutoff - timedelta(days=cutoff.weekday())
    return monday - timedelta(weeks=8), monday - timedelta(days=1)


def fetch_requests(start, end, fields=tuple(FIELDS)):
    """Fetch a bounded creation cohort, checking the expected raw row count."""
    if start < FIRST_DAY or not 1 <= (end - start).days + 1 <= MAX_DAYS:
        raise ValueError(f"Choose 1–{MAX_DAYS} days starting on or after {FIRST_DAY}.")
    until = end + timedelta(days=1)
    where = f"created_date >= '{start}T00:00:00' AND created_date < '{until}T00:00:00'"
    with requests.Session() as session:
        retry = Retry(total=2, backoff_factor=0.6, status_forcelist=[429, 500, 502, 503, 504],
                      respect_retry_after_header=False)
        session.mount("https://", HTTPAdapter(max_retries=retry))
        if token := os.getenv("SOCRATA_APP_TOKEN"):
            session.headers["X-App-Token"] = token

        def query(**params):
            response = session.get(API, params={"$where": where, **params}, timeout=(5, 15))
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, list):
                raise ValueError("Dallas OpenData returned an unexpected response.")
            return payload

        expected = int(query(**{"$select": "count(*) AS row_count"})[0]["row_count"])
        records = []
        for offset in range(0, expected, PAGE_SIZE):
            records.extend(query(**{
                "$select": f":id AS source_row_id,{','.join(fields)}",
                "$order": ":id ASC",
                "$limit": PAGE_SIZE,
                "$offset": offset,
            }))
        if len(records) != expected or len({row["source_row_id"] for row in records}) != expected:
            raise ValueError("The source row count changed during download. Reload the window.")
    return records, dallas_now()


def read_export(path, start, end):
    """Stream a portal CSV and keep only allowlisted fields in the selected cohort."""
    header = set(pd.read_csv(path, nrows=0, encoding="utf-8-sig").columns)
    portal_export = "Service Request Number" in header
    aliases = CSV_FIELDS if portal_export else {name: name for name in FIELDS}
    if not {column for column, field in aliases.items() if field != "lat_location"}.issubset(header):
        raise ValueError("CSV must contain the analysis fields from the Dallas 311 portal.")
    aliases = {column: field for column, field in aliases.items() if column in header}
    lower = pd.Timestamp(start)
    upper = pd.Timestamp(end) + pd.Timedelta(days=1)
    batches = []
    for chunk in pd.read_csv(path, usecols=list(aliases), dtype="string",
                             chunksize=100_000, encoding="utf-8-sig"):
        chunk = chunk.rename(columns=aliases)
        dates = chunk["created_date"]
        date_only = pd.to_datetime(
            dates.str.slice(0, 11 if portal_export else 10),
            format="%Y %b %d" if portal_export else "%Y-%m-%d",
            errors="coerce",
        )
        # Portal and API exports usually use distinct formats. Accept either.
        unresolved = date_only.isna() & dates.notna()
        date_only.loc[unresolved] = parse_date(dates.loc[unresolved])
        batches.append(chunk.loc[date_only.ge(lower) & date_only.lt(upper)])
    return pd.concat(batches, ignore_index=True) if batches else pd.DataFrame(columns=FIELDS)


def parse_date(values):
    if pd.api.types.is_datetime64_any_dtype(values):
        return values
    parsed = pd.to_datetime(values, format="ISO8601", errors="coerce")
    remaining = parsed.isna() & values.notna()
    parsed.loc[remaining] = pd.to_datetime(values.loc[remaining], format=PORTAL_DATE_FORMAT, errors="coerce")
    return parsed


def prepare(records, as_of):
    """Keep the latest row per ID and return the analysis frame and exclusions."""
    frame = pd.DataFrame(records).reindex(columns=FIELDS).rename(columns=FIELDS)
    frame["request_id"] = frame["request_id"].astype("string").str.strip().replace("", pd.NA)
    for column in ("created_at", "closed_at", "updated_at", "due_at"):
        frame[column] = parse_date(frame[column])
    quality = {"Source rows": len(frame), "Rows without a request ID": int(frame["request_id"].isna().sum())}
    frame = frame.dropna(subset=["request_id"]).sort_values("updated_at", kind="stable", na_position="first")
    quality["Repeat request ID rows removed"] = int(frame.duplicated("request_id").sum())
    frame = frame.drop_duplicates("request_id", keep="last").copy()
    valid_creation = frame["created_at"].notna() & frame["created_at"].le(as_of)
    quality["Unique rows with invalid or future creation"] = int((~valid_creation).sum())
    frame = frame.loc[valid_creation].copy()
    for column in ("department", "service_type", "district", "status"):
        frame[column] = frame[column].astype("string").str.strip().replace("", pd.NA).fillna(UNKNOWN)
    status = frame["status"].str.lower()
    duplicate = status.str.endswith("(duplicate)")
    frame["is_test"] = frame["service_type"].str.upper().eq("TEST CRM")
    frame["state"] = "Unmapped"
    frame.loc[status.isin(OPEN_STATUSES), "state"] = "Open"
    frame.loc[status.isin(OTHER_TERMINAL), "state"] = "Other terminal"
    frame.loc[status.eq("closed"), "state"] = "Closed"
    frame.loc[duplicate, "state"] = "Marked duplicate"

    elapsed = (frame["closed_at"] - frame["created_at"]).dt.total_seconds() / 86400
    frame["closure_days"] = elapsed.where(
        frame["state"].eq("Closed") & elapsed.ge(0) & frame["closed_at"].le(as_of)
    )
    frame["age_days"] = ((as_of - frame["created_at"]).dt.total_seconds() / 86400).where(
        frame["state"].eq("Open")
    )
    valid_due = frame["due_at"].ge(frame["created_at"])
    frame["on_time"] = frame["closed_at"].le(frame["due_at"]).astype("boolean").where(
        frame["closure_days"].notna() & valid_due
    )
    frame["overdue"] = frame["state"].eq("Open") & valid_due & frame["due_at"].lt(as_of)
    frame["valid_due"] = valid_due
    frame["week"] = frame["created_at"].dt.to_period("W-SUN").dt.start_time
    quality["Unique requests retained"] = len(frame)
    return frame, quality


def operational_scope(frame):
    return frame.loc[~frame["is_test"] & frame["state"].ne("Marked duplicate")]


def metrics(frame):
    active = frame["state"].eq("Open")
    close_days = frame["closure_days"].dropna()
    on_time = frame["on_time"].dropna()
    return {
        "Requests": len(frame),
        "Open now": int(active.sum()),
        "Overdue open": int(frame["overdue"].sum()),
        "Open with valid due date": int((active & frame["valid_due"]).sum()),
        "Closed with valid duration": len(close_days),
        "Median closure days": close_days.median() if len(close_days) else None,
        "P90 closure days": close_days.quantile(0.90) if len(close_days) else None,
        "Closed with valid due date": len(on_time),
        "On-time closure rate": float(on_time.mean()) if len(on_time) else None,
    }


def breakdown(frame, dimension):
    labels = [dimension, *metrics(frame)]
    rows = [
        {dimension: value, **metrics(group)}
        for value, group in frame.groupby(dimension, dropna=False, sort=True)
    ]
    return pd.DataFrame(rows, columns=labels).sort_values("Requests", ascending=False, kind="stable")


def weekly_volume(frame, start, end):
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    weeks = pd.date_range(start.to_period("W-SUN").start_time, end.to_period("W-SUN").start_time, freq="W-MON")
    counts = frame.groupby("week").size().reindex(weeks, fill_value=0)
    result = counts.rename_axis("Week beginning").reset_index(name="Requests")
    result["Coverage"] = result["Week beginning"].apply(
        lambda week: "Partial week" if week < start or week + pd.Timedelta(days=6) > end else "Full week"
    )
    return result
