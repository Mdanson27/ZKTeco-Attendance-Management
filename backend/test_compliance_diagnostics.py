from datetime import date, datetime, time, timezone
from backend.compliance import diagnostic_flags

DAY=date(2026,12,14)
AFTER=datetime(2026,12,15,12,tzinfo=timezone.utc)

def row(**values):
    return {"work_date":DAY,"starts_at":time(8),"ends_at":time(17),"status":"complete",**values}

def test_clean_shift():
    assert diagnostic_flags(row(),AFTER)==[]

def test_late_and_early_observations():
    assert diagnostic_flags(row(late_seconds=600,early_departure_seconds=900),AFTER)==["observed_late_arrival","possible_early_departure"]

def test_missing_checkout_not_absence():
    assert diagnostic_flags(row(status="review",checkout_missing=True),AFTER)==["missing_clock_out"]

def test_missing_punches_are_observations():
    assert diagnostic_flags(row(status="coverage_unverified"),AFTER)==["no_linked_punches"]

def test_overnight_not_yet_ended():
    assert diagnostic_flags(row(starts_at=time(22),ends_at=time(6),status="coverage_unverified"),datetime(2026,12,15,2,tzinfo=timezone.utc))==[]

def test_review_without_missing_checkout():
    assert diagnostic_flags(row(status="review"),AFTER)==["punch_review"]
