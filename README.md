# Dallas 311 Service Request Explorer

[Open the live Streamlit dashboard and verified case study](https://dallas-311-analytics-vkcrjtfmvxjoi9wsmbv7g9.streamlit.app/?view=case-study) · [Open geography and service performance](https://dallas-311-analytics-vkcrjtfmvxjoi9wsmbv7g9.streamlit.app/?view=case-study&section=geography)

An independent analytics portfolio project by Chris Knight. It uses Dallas 311 service requests to answer three operational questions.

| Question | Dashboard view | Decision |
| --- | --- | --- |
| What are residents reporting, and where? | Weekly intake, leading request types, counts by council district | Identify where to investigate a change in demand |
| How long do requests take to close? | Median, 90th percentile, and share closed by the published due date | Look for a long tail and check due-date coverage before comparing teams |
| Which work needs follow-up? | Open age bands and overdue counts by request type | Choose a queue to review with its owning department |
| Where do demand and follow-up needs differ? | District heatmap, district map, location clusters, and fixed 30-day metrics | Compare the same request type across districts and separate persistent demand from aged open work |

## Run the app

Use Python 3.12 or newer. The examples below use PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```

The default view queries Dallas OpenData. **Verified case study** opens an offline snapshot built from the City's published records. **Offline demo** provides fictional records with interactive filters for a walkthrough. You can open either directly with `?view=case-study` or `?view=demo`. The live API accepts an optional `SOCRATA_APP_TOKEN` environment variable.

## Walk through the analysis

1. **Define the question.** Start with a creation window and find the request types contributing the most volume or overdue open work.
2. **Load and reconcile.** The app requests only the fields used in the analysis, pages in a stable source-row order, and reconciles downloaded rows and source row keys against the API count. The live dashboard accepts up to 92 days per load. The command-line report can process longer periods in 92-day batches.
3. **Validate and model.** Keep one row per service request number. Parse Dallas-local timestamps, audit missing IDs and repeated keys, and assign explicit status groups. City-marked duplicates and `TEST CRM` records are excluded from operational totals.
4. **Investigate.** Compare weekly intake and district volumes. Use median and 90th-percentile closure time together, then check the rate denominator and due-date coverage before comparing request types.
5. **Choose a follow-up.** Review the request type with the most overdue open work. Use its age mix, due-date gaps, and owning department to guide the case review. Download the open-work summary to support discussion.

### Case study using Dallas records

The City export contained **62,260 eligible requests** created from **September 28 through November 22, 2026**, with statuses observed on **December 14, 2026**. The app includes [the aggregate snapshot](case_study.json) used for these figures.

| Finding | Operational follow-up |
| --- | --- |
| **Code Concern** made up 15,466 requests, about one quarter of intake. Only 2 of its 1,082 open requests had a usable due date. | Verify whether this request type is expected to carry a deadline before using overdue counts to prioritize Code Concern work. |
| **Complaint/Compliment** accounted for 224 of the cohort’s 463 overdue open requests, about 48%. | Have the queue owner review the 224 cases and verify whether the open statuses and published deadlines reflect the current workflow. |
| Median closure was **1.2 days** and the 90th percentile was **12.5 days**. **93.3%** closed on time among the 42,949 cases with usable closure and due timestamps. | Review the longest-running cases by request type. Compare rates with their denominators, since only about 75% of cases with a valid closure duration had a usable due date. |

### Geographic case study

**Districts 2 and 4** ranked in the top two for Code Concern intake in each complete month from August through November 2026. **District 11** led aged open work for Code Concern in the separate eight-week creation cohort, with **118** still open at least 30 days after creation, versus **68** in District 4. District 11 closed **519 of 709** eligible Code Concern requests within 30 days (**73.2%**), versus **1,584 of 1,712** (**92.5%**) in District 4. Ask the department to compare case mix and workflow before treating the difference as a performance gap. District 11 had usable due dates for **0 of its 132** open Code Concern requests, making age and the fixed observation metric especially useful in this comparison.

The geography tab shows request type by district as counts or shares of district intake. The council map uses [City of Dallas boundaries effective May 6, 2023](https://gis.dallascityhall.com/arcgis/rest/services/Basemap/CouncilAreas/MapServer/0). Location clusters use approximately 700 m hexagons and a minimum of 10 requests per visible cell. The City snapshot includes **62,250 of 62,260** requests with usable Dallas-area coordinates. This is a coordinate coverage check using a local bounding box. Published figures and downloads use geographic aggregates. The case-study tables and monthly counts are available in [geography_case.json](geography_case.json).

### Example walkthrough using fictional data

In the supplied eight-week demo, **3,679** requests qualified for analysis. Missed garbage collection led intake with **977** requests. Illegal dumping had the largest overdue open count, **56 of 188** across the demo. This puts missed collection on the demand review and illegal dumping on the follow-up list.

The median closure took **2.8 days** and the 90th percentile took **11.1 days** across **3,367** eligible closed records. Of the **3,060** with usable due dates, **62.8%** closed on time. Check which request types have missing deadlines before interpreting differences in on-time rates.

These figures come from the reproducible fictional demo. Switch to **Dallas OpenData** to generate findings from City records.

## Reproduce the outputs

```powershell
.\.venv\Scripts\python.exe report.py --demo
.\.venv\Scripts\python.exe report.py --start 2025-10-06 --end 2025-11-30 --out analysis_output/live_oct_nov_2025
.\.venv\Scripts\python.exe report.py --csv "C:\path\to\dallas_311_export.csv" --start 2026-09-28 --end 2026-11-22 --as-of 2026-12-14T08:39:58 --out analysis_output/case_study
.\.venv\Scripts\python.exe report.py --csv "C:\path\to\dallas_311_export.csv" --start 2026-09-28 --end 2026-11-22 --as-of 2026-12-14T08:39:58 --geography-snapshot --out analysis_output/geography_case
```

The report writes a JSON brief with the cohort, extraction timestamp, metrics, and validation counts. It also exports weekly intake and grouped CSVs for department, request type, and council district, plus a combined `snapshot.json` in the same format as the published case study. Each live run reflects request statuses observed during extraction. A multi-batch report can span multiple API reads. To reproduce the published snapshot exactly, use the same December 14, 2026 export. A newer City export can reflect later case activity or corrections.

## Metric definitions

| Metric | Definition |
| --- | --- |
| Requests received | One eligible request per service request number, grouped by creation date. Partial weeks are labeled in the trend. |
| Open now | Explicitly mapped active status at retrieval among requests created in the selected dates. A cohort can omit open requests created earlier. |
| Overdue open | Open request with a published due timestamp at or after creation and earlier than the extraction timestamp. |
| Time to close | Elapsed calendar days for records with exact `Closed` status and a closure time between creation and extraction. |
| On-time closure | Closures at or before the published due timestamp divided by closures with valid creation, closure, and due timestamps. |
| 30-day closure | Requests with a valid closure within 30 days, divided by eligible intake that had at least 30 days to close by the snapshot. Open, canceled and unmapped requests remain in the denominator. |
| Open 30+ days | Requests in the selected creation cohort still in an active status and aged at least 30 days at the snapshot. |
| Open due-date coverage | Open requests with usable due dates divided by all open requests in the selected cohort. |
| Persistent district hotspot | District that ranks in the top two of 14 for positive request volume in at least three of the four complete months before the snapshot. Ties count. The live analysis uses the same department, district and request type filters and its own four-month window. |

For repeat service request numbers, the most recent update wins; equal timestamps use the last row in source order. Unmapped statuses count toward eligible intake and are surfaced in **Data quality**. The export reports sample sizes alongside rates and percentiles. Read recent closure cohorts with care because open cases have had less time to close. District comparisons reflect reporting activity and are affected by reporting behavior and missing district values. The app uses the published due timestamps as supplied, and reports descriptive performance for this dataset.

## Source and deployment

The source is [City of Dallas OpenData · 311 Service Requests October 1, 2020 to Present](https://www.dallasopendata.com/Services/311-Service-Requests-October-1-2020-to-Present/d7e7-envw/about_data), maintained by 311 Customer Service. The live pull uses the [Socrata API](https://www.dallasopendata.com/resource/d7e7-envw.json). Request numbers are used for validation and deduplication, and published coordinates are used server-side to build hexagon counts. The dashboard and downloads display aggregates. Street address and free-text fields are excluded from ingestion.

For [Streamlit Community Cloud deployment](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app), select the GitHub repository and branch, set the entry point to `app.py`, and select Python 3.12 or newer. To find the methodology after deployment, open **Data quality** in the app.
