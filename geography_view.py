"""Streamlit geography views backed by aggregate tables."""

import json
from pathlib import Path

import altair as alt
import pandas as pd
import requests
import streamlit as st

from geography import (
    AGED, BIN_MINIMUM, BOUNDARY_SOURCE, CLOSED, COUNTS, COVERAGE, DISTRICTS, DUE, ELIGIBLE,
    MAPPED, OPEN, RATE, REQUESTS, UNASSIGNED, district_labels, hex_coordinates,
    persistent_hotspots, rollup,
)

ALL_TYPES = "All request types"
MAP_METRICS = [REQUESTS, AGED, RATE, COVERAGE]
RATE_DENOMINATORS = {RATE: ELIGIBLE, COVERAGE: OPEN}


@st.cache_data(show_spinner=False)
def load_case_geography():
    return json.loads(Path(__file__).with_name("geography_case.json").read_text(encoding="utf-8"))


@st.cache_data(ttl=86400, show_spinner=False)
def council_boundaries():
    response = requests.get(f"{BOUNDARY_SOURCE}/query", params={
        "f": "geojson", "where": "1=1", "outFields": "DISTRICT",
        "outSR": 4326, "maxAllowableOffset": 0.00015,
    }, timeout=(4, 10))
    response.raise_for_status()
    features = response.json()["features"]
    raw_ids = pd.Series([feature["properties"].get("DISTRICT") for feature in features], dtype="string")
    ids = district_labels(raw_ids)
    if len(ids) != len(DISTRICTS) or set(ids) != set(DISTRICTS):
        raise ValueError("Council boundary layer did not include all 14 districts.")
    for feature, district in zip(features, ids):
        feature["properties"] = {"district": district}
    return features


def show_heatmap(summary):
    st.subheader("Request-type heatmap")
    display = st.radio("Heatmap measure", ["Request count", "Share of district requests"], horizontal=True)
    top = summary.groupby("service_type")[REQUESTS].sum().nlargest(10).index.tolist()
    order = [*DISTRICTS, UNASSIGNED]
    district_totals = summary.groupby("district")[REQUESTS].sum()
    grid = pd.MultiIndex.from_product([order, top], names=["district", "service_type"])
    chart_data = summary.set_index(["district", "service_type"])[REQUESTS].reindex(grid, fill_value=0).reset_index()
    chart_data["District requests"] = chart_data["district"].map(district_totals).fillna(0)
    chart_data["District share"] = chart_data[REQUESTS].div(chart_data["District requests"].where(
        chart_data["District requests"].gt(0)))
    share = display == "Share of district requests"
    measure = "District share" if share else REQUESTS
    chart = alt.Chart(chart_data, height=355).mark_rect(stroke="#f6f8fb", strokeWidth=1).encode(
        x=alt.X("service_type:N", title=None, sort=top, axis=alt.Axis(labelAngle=-35, labelLimit=190)),
        y=alt.Y("district:N", title="Council district", sort=order),
        color=alt.Color(f"{measure}:Q", scale=alt.Scale(scheme="tealblues"),
                        legend=alt.Legend(format=".0%" if share else ",")),
        tooltip=[
            alt.Tooltip("district:N", title="Council district"),
            alt.Tooltip("service_type:N", title="Request type"),
            alt.Tooltip("Requests:Q", format=","),
            alt.Tooltip("District requests:Q", format=","),
            alt.Tooltip("District share:Q", format=".1%"),
        ],
    ).configure_view(stroke=None)
    st.altair_chart(chart, width="stretch")
    st.caption("Shows up to 10 leading request types. Shares use all requests in each district under the current filters.")


def map_chart(features, tooltip, scheme, rate=False, outline=None):
    fill = alt.Color("properties.value:Q", title=None, scale=alt.Scale(scheme=scheme),
                     legend=alt.Legend(format=".0%" if rate else ",", orient="top"))
    layer = alt.Chart(alt.Data(values=features)).mark_geoshape(
        stroke="#ffffff", strokeWidth=0.7
    ).encode(
        color=alt.condition("isValid(datum.properties.value)", fill, alt.value("#d8e3e9")), tooltip=tooltip
    )
    if outline:
        boundaries = alt.Chart(alt.Data(values=outline)).mark_geoshape(
            fill="#f2f5f9", stroke="#78909c", strokeWidth=0.85
        )
        layer = boundaries + layer
    st.altair_chart(layer.project(type="mercator").properties(height=460).configure_view(stroke=None),
                    width="stretch")


def show_location(summary, selected_type, boundary_note, load_hex):
    st.subheader("Map and district comparison")
    view = st.radio("Map view", ["Council districts", "Location clusters"], horizontal=True)
    district_data = rollup(summary, "district")
    rows = district_data.set_index("district").to_dict(orient="index")
    try:
        boundary = council_boundaries()
    except (requests.RequestException, ValueError, KeyError, TypeError):
        boundary = []
    if view == "Council districts":
        metric = st.selectbox("Map metric", MAP_METRICS)
        if boundary:
            denominator = RATE_DENOMINATORS.get(metric)
            features = []
            for feature in boundary:
                district = feature["properties"]["district"]
                row = rows.get(district, {})
                value = row.get(metric, 0)
                if denominator and (row.get(denominator, 0) < BIN_MINIMUM or pd.isna(value)):
                    value = None
                properties = {"district": district, "value": value, "requests": row.get(REQUESTS, 0)}
                if denominator:
                    properties["denominator"] = row.get(denominator, 0)
                features.append({**feature, "properties": properties})
            tips = [alt.Tooltip("properties.district:N", title="Council district"),
                    alt.Tooltip("properties.value:Q", title=metric, format=".1%" if denominator else ",")]
            if denominator:
                tips.append(alt.Tooltip("properties.denominator:Q", title=denominator, format=","))
                st.caption(f"Rates are shaded for districts with at least {BIN_MINIMUM} eligible requests for the selected metric.")
            map_chart(features, tips, "tealblues", rate=bool(denominator))
        else:
            st.info("The City boundary layer is unavailable. Use the district table or switch to Location clusters.")
        st.caption(boundary_note)
    else:
        total, mapped = int(summary[REQUESTS].sum()), int(summary[MAPPED].sum())
        st.caption(f"{mapped:,} of {total:,} requests have usable coordinates ({mapped / total:.1%}). "
                   f"Hexagons use an approximate 700 m radius and display counts of {BIN_MINIMUM} or more.")
        cells = load_hex(selected_type)
        if cells.empty:
            st.info(f"No location clusters meet the {BIN_MINIMUM}-request display threshold in this selection.")
        else:
            features = [
                {"type": "Feature", "properties": {"value": int(row[REQUESTS])},
                 "geometry": {"type": "Polygon", "coordinates": [hex_coordinates(row["q"], row["r"])]}}
                for row in cells.to_dict(orient="records")
            ]
            map_chart(features, [alt.Tooltip("properties.value:Q", title=REQUESTS, format=",")],
                      "tealblues", outline=boundary)
            st.caption(f"Visible hexagons account for {int(cells[REQUESTS].sum()):,} of the {mapped:,} mapped requests.")
    unassigned = rows.get(UNASSIGNED, {}).get(REQUESTS, 0)
    if unassigned:
        st.caption(f"{unassigned:,} requests lack a usable council district. They remain in the table.")

    district_filter = st.multiselect("Districts to compare", [d for d in DISTRICTS if d in rows],
                                     help="Choose two or more districts to narrow the comparison table.")
    if district_filter:
        district_data = district_data.loc[district_data["district"].isin(district_filter)]
    columns = ["district", REQUESTS, RATE, CLOSED, ELIGIBLE, AGED, OPEN, COVERAGE, DUE]
    table = district_data[columns].sort_values(REQUESTS, ascending=False).rename(columns={"district": "District"})
    st.dataframe(table, hide_index=True, width="stretch", column_config={
        RATE: st.column_config.NumberColumn(format="percent"),
        COVERAGE: st.column_config.NumberColumn(format="percent"),
    })
    st.download_button("Download district comparison", table.to_csv(index=False), "dallas_311_geography.csv", "text/csv")
    st.caption("30-day closure uses requests with at least 30 days of observation. Open 30+ days counts currently "
               "open requests created in the selected dates. Open due-date coverage divides open requests with "
               "usable due dates by all open requests.")


def show_hotspots(monthly, months, selected_type):
    if selected_type != ALL_TYPES:
        monthly = monthly.loc[monthly["service_type"].eq(selected_type)]
    st.caption(f"{months[0].strftime('%b %Y')} to {months[-1].strftime('%b %Y')}. A district is persistent when it "
               "ranks in the top two for request volume in at least three months. Ties count, with zero-volume months excluded.")
    table = persistent_hotspots(monthly, months).rename(columns={"district": "District"})
    hot = table.loc[table["Persistent hotspot"], "District"].tolist()
    if hot:
        st.write("**Persistent districts:** " + ", ".join(hot))
    else:
        st.write("No districts reached the persistence threshold for this selection.")
    st.dataframe(table, width="stretch", hide_index=True)


def render_geography(summary, start, load_hex, load_hotspots=None, historical=False):
    if summary.empty:
        st.info("No requests match the geographic selection.")
        return
    types = sorted(summary["service_type"].unique())
    selected_type = st.selectbox("Request type for maps and metrics", [ALL_TYPES, *types])
    selection = summary if selected_type == ALL_TYPES else summary.loc[summary["service_type"].eq(selected_type)]
    show_heatmap(summary)
    note = ("City of Dallas boundaries effective May 6, 2023. Earlier requests use their reported district labels, "
            "which can represent earlier boundaries.") if pd.Timestamp(start) < pd.Timestamp("2023-05-06") else (
            "City of Dallas council boundaries effective May 6, 2023. Colors show reported requests and service metrics.")
    show_location(selection, selected_type, note, load_hex)
    if load_hotspots is not None:
        st.subheader("Persistent district hotspots")
        st.caption("This analysis uses the four complete months before the snapshot, independently of the intake date filter.")
        if historical or st.toggle("Load four-month hotspot analysis"):
            try:
                with st.spinner("Preparing four complete months…"):
                    monthly, months = load_hotspots()
                show_hotspots(monthly, months, selected_type)
            except (requests.RequestException, ValueError, KeyError, TypeError):
                st.warning("Could not load the complete four-month trend. The district comparison is still available.")
    st.caption(f"Map source: [City of Dallas council districts]({BOUNDARY_SOURCE}).")


def render_case_geography(start):
    data = load_case_geography()
    summary = pd.DataFrame(data["district_by_type"], columns=["district", "service_type", *COUNTS])

    def load_hex(service_type):
        if service_type == ALL_TYPES:
            return pd.DataFrame(data["hex_all"], columns=["q", "r", REQUESTS])
        bins = pd.DataFrame(data["hex_by_type"], columns=["service_type", "q", "r", REQUESTS])
        return bins.loc[bins["service_type"].eq(service_type)]

    def load_hotspots():
        return (pd.DataFrame(data["hotspot_counts"], columns=["month", "district", "service_type", REQUESTS]),
                pd.PeriodIndex(data["hotspot_months"], freq="M"))

    render_geography(summary, start, load_hex, load_hotspots, historical=True)
