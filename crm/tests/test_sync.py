import sys
from datetime import date
sys.path.insert(0, "crm")
from hubspot_sync import deal_properties, task_plan, verdict  # noqa: E402

T = {"ocid": "ocds-1", "title": "Road rehabilitation", "buyer": "City of Tshwane", "fit_score": 80, "days_left": 20,
     "closing_date": "2026-12-30T11:00:00", "briefing_compulsory": "Yes", "briefing_date": "2026-12-12", "cidb_grade": "6CE"}


def test_verdict_matches_dashboard():
    assert verdict(T) == "GO"
    assert verdict({**T, "days_left": 5}) == "MAYBE"   # good fit but too little time
    assert verdict({**T, "fit_score": 40}) == "NO-GO"


def test_deal_properties_key_on_ocid_and_dates():
    p = deal_properties(T, "pipe", "stage")
    assert p["tender_ocid"] == "ocds-1" and p["closedate"] == "2026-12-30" and p["tender_closing_date"] == "2026-12-30"
    assert p["pipeline"] == "pipe" and p["dealstage"] == "stage"
    assert "pipeline" not in deal_properties(T)  # updates never move a deal's stage


def test_tasks_briefing_and_submit_three_days_before_closing():
    tasks = task_plan(T, today=date(2026, 12, 7))
    assert [s.split(":")[0] for s, _, _ in tasks] == ["Attend compulsory briefing", "Submit bid"]
    assert tasks[0][2] == date(2026, 12, 12) and tasks[1][2] == date(2026, 12, 27)


def test_tasks_never_due_in_the_past():
    tasks = task_plan({**T, "briefing_date": "2026-12-01", "closing_date": "2026-12-08"}, today=date(2026, 12, 7))
    assert all(due >= date(2026, 12, 7) for _, _, due in tasks)


def test_no_briefing_task_when_not_compulsory():
    tasks = task_plan({**T, "briefing_compulsory": "No"}, today=date(2026, 12, 7))
    assert len(tasks) == 1 and tasks[0][0].startswith("Submit bid")
