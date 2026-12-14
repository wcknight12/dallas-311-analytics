"""Explore Dallas 311 demand, closure times, and open work."""

import json
from datetime import timedelta
from pathlib import Path

import altair as alt
import pandas as pd
import requests
import streamlit as st

from analytics import (
    FIELDS, FIRST_DAY, MAX_DAYS, SOURCE, breakdown, dallas_now, fetch_requests,
    metrics, operational_scope, prepare, recent_window, weekly_volume,
)
from demo import DEMO_AS_OF, DEMO_END, DEMO_START, demo_requests
from geography import (
    add_geography, district_labels, district_summary, hex_counts, last_complete_months, monthly_district_counts,
)
from geography_view import ALL_TYPES, render_case_geography, render_geography

st.set_page_config(page_title="Dallas 311 | Service Request Explorer", layout="wide", page_icon="📊")

TEAL = "#087c79"
NAVY = "#17334f"

st.markdown("""
<style>
.stApp {background: #f6f8fb;}
.stAppHeader {background: #f6f8fb;}
.block-container {padding-top: 3.1rem; padding-bottom: 3rem; max-width: 1280px;}
.cover {background: #102d46; color: #ffffff; border-radius: 16px; padding: 1.75rem 2rem;
        margin-bottom: 1.05rem; border-left: 7px solid #38c4ad;}
.cover h1 {color: #ffffff; font-size: clamp(1.9rem, 4vw, 3rem); padding: 0; margin: 0 0 .35rem;}
.cover p {color: #d5e6ee; margin: 0; font-size: 1.05rem;}
[data-testid="stMetric"] {background: #fff; border-radius: 12px; padding: .9rem 1rem;}
[data-testid="stMetricLabel"] p {font-weight: 650;}
</style>
<header class="cover">
<h1>Dallas 311 Service Request Explorer</h1>
<p>Track what residents report, how long cases take to close, and where overdue work is concentrated.</p>
</header>
""", unsafe_allow_html=True)


@st.cache_data(ttl=3600, max_entries=12, show_spinner=False)
def load_live(start, end, fields):
    return fetch_requests(start, end, fields)


@st.cache_data(show_spinner=False)
def load_demo():
    return prepare(demo_requests(), DEMO_AS_OF)


@st.cache_data(ttl=3600, max_entries=4, show_spinner=False)
def load_hotspot_history(as_of_date):
    months = last_complete_months(as_of_date)
    start = months[0].start_time.date()
    end = months[-1].end_time.date()
    records = []
    while start <= end:
        until = min(end, start + timedelta(days=MAX_DAYS - 1))
        batch, as_of = load_live(start, until, tuple(FIELDS))
        records.extend(batch)
        start = until + timedelta(days=1)
    frame, _ = prepare(records, as_of)
    return operational_scope(frame), months


def format_days(value):
    return "—" if value is None else f"{value:,.1f} d"


def format_rate(value):
    return "—" if value is None else f"{value:.1%}"


def selector(label, column, frame, key):
    return st.sidebar.multiselect(label, sorted(frame[column].unique()), key=key)


def horizontal_bars(frame, category, value, color=TEAL):
    chart = alt.Chart(frame, height=max(210, 31 * len(frame))).mark_bar(
        color=color, cornerRadiusEnd=4
    ).encode(
        x=alt.X(f"{value}:Q", title=value),
        y=alt.Y(f"{category}:N", sort="-x", title=None, axis=alt.Axis(labelLimit=310)),
        tooltip=[alt.Tooltip(f"{category}:N"), alt.Tooltip(f"{value}:Q", format=",")],
    ).configure_view(stroke=None)
    st.altair_chart(chart, width="stretch")


def grouped_table(frame, dimension, columns):
    results = breakdown(frame, dimension).rename(columns={dimension: dimension.replace("_", " ").title()})
    return results.loc[:, [results.columns[0], *columns]]


@st.cache_data
def read_case_study():
    return json.loads(Path(__file__).with_name("case_study.json").read_text(encoding="utf-8"))


def render_case_study():
    study = read_case_study()
    summary = study["summary"]
    stats = summary["metrics"]
    start, end = (pd.Timestamp(summary[key]) for key in ("creation_start", "creation_end_inclusive"))
    as_of = pd.Timestamp(summary["extraction_completed_dallas_time"])
    st.caption(f"Verified City export · Created {start:%b %d, %Y} – {end:%b %d, %Y} · "
               f"Status as of {as_of:%b %d, %Y} Dallas time")
    for column, (label, value) in zip(st.columns(5), [
        ("Requests received", f"{stats['Requests']:,}"),
        ("Open at export", f"{stats['Open now']:,}"),
        ("Overdue open", f"{stats['Overdue open']:,}"),
        ("Median time to close", format_days(stats["Median closure days"])),
        ("On-time closure", format_rate(stats["On-time closure rate"])),
    ]):
        column.metric(label, value)

    st.subheader("Where to focus follow-up")
    types = pd.DataFrame(study["by_service_type"]).rename(columns={"service_type": "Request type"})
    leaders = types.sort_values("Overdue open", ascending=False, kind="stable").head(8)
    horizontal_bars(leaders, "Request type", "Overdue open", NAVY)
    leader = leaders.iloc[0]
    st.write(f"**{leader['Request type']}** had the largest overdue open count "
             f"({leader['Overdue open']:,}). Review those cases with the owning department.")
    st.caption(f"{stats['Closed with valid due date']:,} closed requests had usable due dates, "
               f"out of {stats['Closed with valid duration']:,} with a valid closure duration.")

    st.subheader("Compare the published aggregates")
    options = {"Request type": ("by_service_type", "service_type"),
               "Department": ("by_department", "department"),
               "Council district": ("by_council_district", "district"),
               "Week": ("weekly_intake", "Week beginning")}
    label = st.selectbox("Break down results by", list(options))
    table_key, field = options[label]
    table = pd.DataFrame(study[table_key]).rename(columns={field: label, "Open now": "Open at export"})
    st.dataframe(table, width="stretch", hide_index=True, column_config={
        "Median closure days": st.column_config.NumberColumn(format="%.1f"),
        "P90 closure days": st.column_config.NumberColumn(format="%.1f"),
        "On-time closure rate": st.column_config.NumberColumn(format="percent"),
    })
    st.download_button("Download this summary", table.to_csv(index=False), f"dallas_311_{table_key}.csv", "text/csv")
    with st.expander("Data quality and exclusions"):
        st.dataframe(pd.DataFrame(
            [*summary["source_quality"].items(), *summary["window_quality"].items()],
            columns=["Check", "Rows"],
        ), width="stretch", hide_index=True)
        st.write("Open work reflects the status at export for requests created in the selected eight weeks. "
                 "On-time closure uses only closed cases with valid dates.")
    st.markdown(f"Source · [City of Dallas OpenData]({SOURCE}) · Independent analytics portfolio")


st.sidebar.header("Data and filters")
mode = st.sidebar.radio("Data source", ["Dallas OpenData", "Verified case study", "Offline demo"],
                        index={"case-study": 1, "demo": 2}.get(st.query_params.get("view"), 0),
                        key="data_source")
if mode == "Verified case study":
    overview, geography_tab = st.tabs(["Case study", "Geography & service performance"],
                                      default="Geography & service performance"
                                      if st.query_params.get("section") == "geography" else "Case study",
                                      on_change="rerun")
    if overview.open:
        with overview:
            render_case_study()
    if geography_tab.open:
        with geography_tab:
            summary = read_case_study()["summary"]
            st.caption(f"Verified City export · Created {summary['creation_start']} to "
                       f"{summary['creation_end_inclusive']} · Status as of "
                       f"{summary['extraction_completed_dallas_time'][:10]} Dallas time")
            render_case_geography(summary["creation_start"])
    st.stop()

today = dallas_now().date()
if mode == "Dallas OpenData":
    default_start, default_end = recent_window(today)
    with st.sidebar.form("live_dates"):
        start = st.date_input("Created on or after", default_start, min_value=FIRST_DAY, max_value=today)
        end = st.date_input("Created on or before", default_end, min_value=FIRST_DAY, max_value=today)
        st.form_submit_button("Apply dates", width="stretch")
    st.sidebar.caption(f"Select up to {MAX_DAYS} days per load. Recent dates may be incomplete.")
    if not 1 <= (end - start).days + 1 <= MAX_DAYS:
        st.warning(f"Choose a creation window of 1 to {MAX_DAYS} days.")
        st.stop()
    try:
        with st.spinner("Loading Dallas OpenData…"):
            records, as_of = load_live(start, end, tuple(FIELDS))
        frame, quality = prepare(records, as_of)
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError):
        st.warning("Dallas OpenData could not load this window. The verified case study is available offline.")
        retry_button, study_button, demo_button = st.columns(3)
        if retry_button.button("Retry Dallas OpenData"):
            load_live.clear(start, end, tuple(FIELDS))
            st.rerun()
        study_button.button("Open verified case study",
                            on_click=lambda: st.session_state.update(data_source="Verified case study"))
        demo_button.button("Open offline demo", on_click=lambda: st.session_state.update(data_source="Offline demo"))
        st.stop()
else:
    as_of = DEMO_AS_OF
    start = st.sidebar.date_input("Created on or after", DEMO_START, min_value=DEMO_START, max_value=DEMO_END)
    end = st.sidebar.date_input("Created on or before", DEMO_END, min_value=DEMO_START, max_value=DEMO_END)
    if start > end:
        st.warning("Choose an end date on or after the start date.")
        st.stop()
    frame, quality = load_demo()
    st.info("Offline demo · Fictional training data. All figures illustrate how the app works.")

in_window = frame["created_at"].ge(pd.Timestamp(start)) & frame["created_at"].lt(pd.Timestamp(end) + pd.Timedelta(days=1))
window = frame.loc[in_window]
eligible = operational_scope(window)
filters = {
    "department": selector("Department", "department", eligible, "department"),
    "service_type": selector("Request type", "service_type", eligible, "service_type"),
    "district": selector("Council district", "district", eligible, "district"),
}
filtered = eligible
for column, selected in filters.items():
    if selected:
        filtered = filtered.loc[filtered[column].isin(selected)]

st.caption(f"Created {start:%b %d, %Y} – {end:%b %d, %Y} · Status snapshot {as_of:%b %d, %Y %H:%M} Dallas time")
stats = metrics(filtered)
kpis = st.columns(5)
kpis[0].metric("Requests received", f"{stats['Requests']:,}")
kpis[1].metric("Open now", f"{stats['Open now']:,}", help="Currently open among requests created in the selected window.")
kpis[2].metric("Overdue open", f"{stats['Overdue open']:,}", help="Open now with a valid due timestamp earlier than the snapshot.")
kpis[3].metric("Median time to close", format_days(stats["Median closure days"]),
               help=f"{stats['Closed with valid duration']:,} requests with valid closure duration")
kpis[4].metric("On-time closure", format_rate(stats["On-time closure rate"]),
               help=f"{stats['Closed with valid due date']:,} closed requests had valid creation, closure and due times")

if filtered.empty:
    st.info("No eligible requests match these dates and filters. Expand the date range or clear a filter.")

demand, performance, follow_up, quality_tab, geography_tab = st.tabs(
    ["Demand", "Closure performance", "Open work", "Data quality", "Geography & service performance"],
    default="Geography & service performance" if st.query_params.get("section") == "geography" else "Demand",
    on_change="rerun",
)

if geography_tab.open:
    with geography_tab:
        geo = add_geography(filtered, as_of)

        def load_selection_hex(service_type):
            points = geo if service_type == ALL_TYPES else geo.loc[geo["service_type"].eq(service_type)]
            return hex_counts(points)

        def load_filtered_hotspots():
            history, months = load_hotspot_history(as_of.date())
            for column, selected in filters.items():
                if selected:
                    history = history.loc[history[column].isin(selected)]
            history = history.assign(district=district_labels(history["district"]))
            return monthly_district_counts(history, months), months

        render_geography(district_summary(geo), start, load_selection_hex,
                         load_filtered_hotspots if mode == "Dallas OpenData" else None)

with demand:
    st.subheader("Weekly intake")
    trend = weekly_volume(filtered, start, end)
    intake = alt.Chart(trend, height=240).mark_bar(cornerRadiusEnd=4).encode(
        x=alt.X("Week beginning:T", axis=alt.Axis(format="%b %d"), title=None),
        y=alt.Y("Requests:Q", title="Requests created"),
        color=alt.Color("Coverage:N", scale=alt.Scale(domain=["Full week", "Partial week"],
                        range=[TEAL, "#9dbdc4"]), legend=alt.Legend(title=None, orient="top")),
        tooltip=[alt.Tooltip("Week beginning:T", format="%b %d, %Y"), "Requests:Q", "Coverage:N"],
    ).configure_view(stroke=None)
    st.altair_chart(intake, width="stretch")
    left, right = st.columns([1.3, 1])
    with left:
        st.subheader("Top request types")
        types = grouped_table(filtered, "service_type", ["Requests"]).head(8)
        if not types.empty:
            horizontal_bars(types, "Service Type", "Requests")
            first = types.iloc[0]
            st.caption(f"{first['Service Type']} accounted for {first['Requests'] / len(filtered):.1%} "
                       "of requests in this selection.")
    with right:
        st.subheader("Intake by council district")
        districts = grouped_table(filtered, "district", ["Requests"])
        if not districts.empty:
            st.dataframe(districts, width="stretch", hide_index=True, height=282)
            st.caption("Counts describe requests submitted through 311. Reporting and district coverage can vary.")

with performance:
    st.subheader("Closure time and due-date performance")
    left, right = st.columns(2)
    left.metric("90th-percentile time to close", format_days(stats["P90 closure days"]))
    right.metric("Closed requests with usable due dates",
                 f"{stats['Closed with valid due date']:,} / {stats['Closed with valid duration']:,}")
    st.caption("The 90th percentile is the duration within which about 9 in 10 eligible closed requests closed. "
               "Recent intake cohorts have had less time to close.")
    dimension = st.selectbox("Group closure metrics by", ["Request type", "Department", "Council district"])
    group = {"Request type": "service_type", "Department": "department", "Council district": "district"}[dimension]
    closure = grouped_table(filtered, group, ["Requests", "Closed with valid duration", "Median closure days",
                                             "P90 closure days", "Closed with valid due date", "On-time closure rate"])
    st.dataframe(closure, width="stretch", hide_index=True, column_config={
        "Median closure days": st.column_config.NumberColumn(format="%.1f"),
        "P90 closure days": st.column_config.NumberColumn(format="%.1f"),
        "On-time closure rate": st.column_config.NumberColumn(format="percent"),
    })

with follow_up:
    st.subheader("Open requests to review")
    opened = filtered.loc[filtered["state"].eq("Open")]
    sortable = grouped_table(opened, "service_type", ["Requests", "Overdue open", "Open with valid due date"])
    sortable = sortable.rename(columns={"Requests": "Open now"}).sort_values(
        ["Overdue open", "Open now"], ascending=False, kind="stable"
    )
    if not opened.empty:
        top_overdue = sortable.loc[sortable["Overdue open"].gt(0)].head(8)
        if not top_overdue.empty:
            horizontal_bars(top_overdue, "Service Type", "Overdue open", NAVY)
            first = top_overdue.iloc[0]
            st.markdown(f"**Review first.** {first['Service Type']} has {first['Overdue open']:,} "
                        "overdue open requests, the highest count in this selection.")
        else:
            st.info("No open requests with a usable past due date in this selection.")
        ages = pd.cut(opened["age_days"], [0, 7, 14, 30, float("inf")],
                      labels=["Under 7 days", "7–13 days", "14–29 days", "30+ days"], right=False)
        bucket_counts = ages.value_counts(sort=False).rename_axis("Age").reset_index(name="Open requests")
        bucket_counts["Age"] = bucket_counts["Age"].astype(str)
        st.dataframe(bucket_counts, width="stretch", hide_index=True)
        st.dataframe(sortable, width="stretch", hide_index=True)
    else:
        st.info("No requests with a mapped open status in this selection.")
    st.caption(f"{stats['Open now'] - stats['Open with valid due date']:,} open requests lack a usable due date. "
               "Open work covers the selected intake cohort only.")
    if not sortable.empty:
        st.download_button("Download open-work summary", sortable.to_csv(index=False),
                           "dallas_311_open_work.csv", "text/csv")

with quality_tab:
    st.subheader("Coverage and validation")
    st.caption("Source checks cover the API window, or the full demo fixture. "
               "Status checks cover the selected dates before category filters.")
    st.dataframe(pd.DataFrame(quality.items(), columns=["Source check", "Rows"]), width="stretch", hide_index=True)
    closed = filtered["state"].eq("Closed")
    details = {
        "Requests in date window": len(window),
        "City-marked duplicates": int(window["state"].eq("Marked duplicate").sum()),
        "Test records (excluding city-marked duplicates)": int((window["is_test"] & window["state"].ne("Marked duplicate")).sum()),
        "Eligible requests in date window": len(eligible),
        "Unmapped statuses in eligible window": int(eligible["state"].eq("Unmapped").sum()),
        "Closed with invalid or missing closure time in current filters": int((closed & filtered["closure_days"].isna()).sum()),
        "Unknown council district in current filters": int(filtered["district"].eq("Unknown").sum()),
    }
    st.dataframe(pd.DataFrame(details.items(), columns=["Analysis check", "Requests"]), width="stretch", hide_index=True)
    with st.expander("Status definitions and observed values"):
        st.write("Open is an explicitly mapped active status. Closure metrics use the exact Closed status. "
                 "Canceled, transferred, duplicate, and unmapped statuses are tracked separately. "
                 "Unknown statuses contribute to eligible intake only.")
        st.dataframe(window.groupby(["state", "status"]).size().reset_index(name="Requests"),
                     width="stretch", hide_index=True)
    with st.expander("How the metrics are calculated"):
        st.markdown("""
- **Grain** · One row per service request number, keeping the most recently updated record where IDs repeat.
- **Demand** · Requests grouped by Dallas-local creation week. Test records and city-marked duplicates are excluded.
- **Time to close** · Calendar days from creation to closure. Invalid, negative and future closures are excluded.
- **On-time closure** · Closed by the published due timestamp among closed requests with usable dates.
- **Open work** · Current status for records created in the selected period. Dates select intake, and statuses reflect the snapshot.
""")

st.markdown(f"Source · [City of Dallas OpenData]({SOURCE}) · Independent analytics portfolio")
