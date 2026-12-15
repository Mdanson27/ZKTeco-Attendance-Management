from datetime import date, time
from uuid import UUID

import pytest
from fastapi import HTTPException

from backend.gaz import bulk_work_dates, bulk_assignment_status

DAY = date(2026, 12, 14)
SHIFT = UUID("00000000-0000-0000-0000-000000000001")
OTHER = UUID("00000000-0000-0000-0000-000000000002")
DAYTIME = {"starts_at": time(8), "ends_at": time(17)}

def old(day, shift=SHIFT, start=time(8), end=time(17)):
    return {"work_date": day, "shift_id": shift, "starts_at": start, "ends_at": end}

def test_explicit_workdays():
    assert bulk_work_dates(DAY, date(2026, 12, 20), [0, 2, 6]) == [
        DAY, date(2026, 12, 16), date(2026, 12, 20)
    ]

@pytest.mark.parametrize("start,end,days", [
    (DAY, DAY, []), (DAY, DAY, [7]), (DAY, DAY, [0, 0]),
    (DAY, DAY, [1]), (DAY, date(2026, 12, 13), [0]),
    (DAY, date(2027, 4, 1), [0])
])
def test_invalid_schedule(start,end,days):
    with pytest.raises(HTTPException):
        bulk_work_dates(start,end,days)

def test_new_existing_and_same_date_conflict():
    assert bulk_assignment_status(DAY, SHIFT, DAYTIME, []) == "new"
    assert bulk_assignment_status(DAY, SHIFT, DAYTIME, [old(DAY)]) == "existing"
    assert bulk_assignment_status(DAY, SHIFT, DAYTIME, [old(DAY, OTHER, time(18), time(23))]) == "conflict"

def test_overnight_overlap_in_both_directions():
    morning = {"starts_at": time(5), "ends_at": time(13)}
    night = {"starts_at": time(22), "ends_at": time(6)}
    assert bulk_assignment_status(DAY, SHIFT, morning, [old(date(2026, 12, 13), OTHER, time(22), time(6))]) == "conflict"
    assert bulk_assignment_status(DAY, SHIFT, night, [old(date(2026, 12, 15), OTHER, time(5), time(13))]) == "conflict"
    assert bulk_assignment_status(DAY, SHIFT, night, [old(date(2026, 12, 15), OTHER, time(6), time(13))]) == "new"
