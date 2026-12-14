"""A reproducible offline walkthrough using deliberately fictional requests."""

from datetime import date, timedelta
from random import Random

import pandas as pd

DEMO_AS_OF = pd.Timestamp("2025-12-08 12:00")
DEMO_START = date(2025, 10, 6)
DEMO_END = date(2025, 11, 30)
SERVICES = [
    ("Sanitation", "Missed garbage collection", 2, 1.3),
    ("Transportation and Public Works", "Pothole repair", 7, 5.4),
    ("Code Compliance", "High weeds", 10, 6.9),
    ("Code Compliance", "Illegal dumping", 5, 7.3),
    ("Dallas Animal Services", "Loose animal", 2, 1.4),
    ("Dallas Water Utilities", "Water leak", 2, 1.8),
    ("Transportation and Public Works", "Traffic signal concern", 3, 2.1),
]


def demo_requests():
    rng = Random(311)
    rows = []
    for day in range((DEMO_END - DEMO_START).days + 1):
        base = pd.Timestamp(DEMO_START + timedelta(days=day))
        weights = [27, 20, 15, 11 + (12 if day >= 42 else 0), 11, 9, 7]
        for _ in range(rng.randint(52, 106) if base.weekday() < 5 else rng.randint(25, 59)):
            department, service, target, typical = rng.choices(SERVICES, weights=weights)[0]
            created = base + pd.Timedelta(hours=rng.randrange(7, 22), minutes=rng.randrange(60))
            duration = rng.lognormvariate(0, 0.85) * typical
            closed = created + pd.Timedelta(days=duration)
            outcome = rng.random()
            status = "Closed"
            if outcome < .025:
                status = "Closed (Duplicate)"
            elif outcome < .045:
                status = "Canceled"
            elif outcome < .050:
                status = "Imported"
                closed = None
            elif closed > DEMO_AS_OF or outcome < .080:
                status = rng.choice(["New", "In Progress", "Escalated"])
                closed = None
            if closed is not None and closed > DEMO_AS_OF:
                closed = None
            due = created + pd.Timedelta(days=target) if rng.random() > .10 else None
            rows.append({
                "service_request_number": f"DEMO-{len(rows) + 1:05}",
                "created_date": created.isoformat(),
                "closed_date": closed.isoformat() if closed is not None else None,
                "update_date": (closed if closed is not None else created).isoformat(),
                "overall_service_request_due_date": due.isoformat() if due is not None else None,
                "department": department,
                "service_request_type": service,
                "city_council_district": str(rng.randint(1, 14)) if rng.random() > .06 else None,
                "status": status,
            })
    rows[11]["service_request_type"] = "TEST CRM"
    rows[12]["service_request_number"] = None
    rows.append(rows[50].copy())
    return rows
