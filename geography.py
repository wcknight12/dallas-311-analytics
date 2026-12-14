"""District comparisons and privacy-aware spatial aggregates for Dallas 311."""

import math

import pandas as pd

DISTRICTS = [str(number) for number in range(1, 15)]
UNASSIGNED = "Unassigned"
BIN_MINIMUM = 10
BIN_RADIUS_METERS = 700
BOUNDARY_SOURCE = (
    "https://gis.dallascityhall.com/arcgis/rest/services/Basemap/CouncilAreas/MapServer/0"
)
ORIGIN_LAT, ORIGIN_LON = 32.78, -96.8
METERS_PER_LAT = 111_195
METERS_PER_LON = METERS_PER_LAT * math.cos(math.radians(ORIGIN_LAT))
SQRT3 = math.sqrt(3)

REQUESTS = "Requests"
AGED = "Open 30+ days"
OPEN = "Open requests"
DUE = "Open with usable due date"
ELIGIBLE = "Requests observed for 30 days"
CLOSED = "Closed within 30 days"
RATE = "30-day closure rate"
COVERAGE = "Open due-date coverage"
MAPPED = "Requests with usable coordinates"
COUNTS = [REQUESTS, AGED, OPEN, DUE, ELIGIBLE, CLOSED, MAPPED]


def district_labels(values):
    numeric = pd.to_numeric(values, errors="coerce")
    numeric = numeric.where(numeric.between(1, 14) & numeric.mod(1).eq(0))
    return numeric.astype("Int64").astype("string").fillna(UNASSIGNED)


def add_geography(frame, as_of):
    """Derive geography flags and fixed-observation metrics without dropping intake."""
    result = frame.copy()
    result["district"] = district_labels(result["district"])
    coordinates = result["location"].astype("string").str.extract(
        r"^\s*\(?\s*(?P<latitude>[+-]?\d+(?:\.\d+)?)\s*,\s*"
        r"(?P<longitude>[+-]?\d+(?:\.\d+)?)\s*\)?\s*$"
    ).apply(pd.to_numeric, errors="coerce")
    nearby = coordinates["latitude"].between(32.55, 33.10) & coordinates["longitude"].between(-97.08, -96.43)
    result[["latitude", "longitude"]] = coordinates.where(nearby, axis=0)
    result[REQUESTS] = 1
    result[OPEN] = result["state"].eq("Open")
    result[AGED] = result["age_days"].ge(30)
    result[DUE] = result[OPEN] & result["valid_due"]
    result[ELIGIBLE] = result["created_at"].le(as_of - pd.Timedelta(days=30))
    result[CLOSED] = result[ELIGIBLE] & result["closure_days"].between(0, 30, inclusive="both")
    result[MAPPED] = nearby
    return result


def district_summary(frame):
    return frame.groupby(["district", "service_type"], as_index=False, sort=True)[COUNTS].sum()


def rollup(frame, dimension):
    grouped = frame.groupby(dimension, as_index=False, sort=False)[COUNTS].sum()
    grouped[RATE] = grouped[CLOSED].div(grouped[ELIGIBLE].where(grouped[ELIGIBLE].gt(0)))
    grouped[COVERAGE] = grouped[DUE].div(grouped[OPEN].where(grouped[OPEN].gt(0)))
    return grouped


def hex_cell(latitude, longitude):
    """Round local planar coordinates to a pointy-top axial hex cell."""
    x = (longitude - ORIGIN_LON) * METERS_PER_LON / BIN_RADIUS_METERS
    y = (latitude - ORIGIN_LAT) * METERS_PER_LAT / BIN_RADIUS_METERS
    q, r = x / SQRT3 - y / 3, 2 * y / 3
    s = -q - r
    i, j, k = round(q), round(r), round(s)
    dq, dr, ds = abs(i - q), abs(j - r), abs(k - s)
    if dq > dr and dq > ds:
        i = -j - k
    elif dr > ds:
        j = -i - k
    return i, j


def hex_coordinates(q, r):
    """Return only the public polygon vertices, never individual point locations."""
    center_x = BIN_RADIUS_METERS * SQRT3 * (q + r / 2)
    center_y = BIN_RADIUS_METERS * 1.5 * r
    ring = []
    for angle in range(30, 390, 60):
        radians = math.radians(angle)
        x = center_x + BIN_RADIUS_METERS * math.cos(radians)
        y = center_y + BIN_RADIUS_METERS * math.sin(radians)
        ring.append([ORIGIN_LON + x / METERS_PER_LON, ORIGIN_LAT + y / METERS_PER_LAT])
    return [*ring, ring[0]]


def hex_counts(frame, split_types=False):
    """Publish only cells meeting the minimum for the selected cohort or type."""
    points = frame.loc[frame[MAPPED], ["latitude", "longitude", "service_type"]].copy()
    cells = [hex_cell(lat, lon) for lat, lon in points[["latitude", "longitude"]].itertuples(index=False, name=None)]
    points[["q", "r"]] = pd.DataFrame(cells, index=points.index, columns=["q", "r"])
    keys = ["service_type", "q", "r"] if split_types else ["q", "r"]
    counts = points.groupby(keys, as_index=False).size().rename(columns={"size": REQUESTS})
    return counts.loc[counts[REQUESTS].ge(BIN_MINIMUM)].reset_index(drop=True)


def last_complete_months(as_of):
    current = pd.Timestamp(as_of).to_period("M")
    return pd.period_range(current - 4, current - 1, freq="M")


def monthly_district_counts(frame, months):
    selected = frame.loc[frame["district"].isin(DISTRICTS), ["created_at", "district", "service_type"]].copy()
    selected["month"] = selected["created_at"].dt.to_period("M").astype(str)
    return selected.loc[selected["month"].isin(months.astype(str))].groupby(
        ["month", "district", "service_type"], as_index=False
    ).size().rename(columns={"size": REQUESTS})


def persistent_hotspots(monthly, months):
    """Count top-decile months. The top two districts qualify, with ties included."""
    labels = list(months.astype(str))
    index = pd.MultiIndex.from_product([labels, DISTRICTS], names=["month", "district"])
    counts = monthly.groupby(["month", "district"])[REQUESTS].sum().reindex(index, fill_value=0)
    ranks = counts.groupby(level="month").rank(ascending=False, method="min")
    high = counts.gt(0) & ranks.le(math.ceil(len(DISTRICTS) * 0.1))
    table = counts.unstack("month").reindex(columns=labels)
    table["Top-decile months"] = high.groupby(level="district").sum().astype(int)
    table["Persistent hotspot"] = table["Top-decile months"].ge(3)
    return table.reset_index().sort_values("Top-decile months", ascending=False, kind="stable")


def records(frame):
    return frame.to_dict(orient="records")


def geography_snapshot(case, history, as_of):
    months = last_complete_months(as_of)
    return {
        "district_by_type": records(district_summary(case)),
        "hex_all": records(hex_counts(case)),
        "hex_by_type": records(hex_counts(case, split_types=True)),
        "hotspot_months": list(months.astype(str)),
        "hotspot_counts": records(monthly_district_counts(history, months)),
    }
