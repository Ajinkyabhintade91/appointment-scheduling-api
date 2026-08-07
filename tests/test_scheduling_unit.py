"""Unit tests for the scheduling rules, with no HTTP or database involved."""

from datetime import UTC, datetime, timedelta, timezone

from appointment_api.scheduling import compute_end, overlaps, to_naive_utc


def dt(hour: int, minute: int = 0) -> datetime:
    return datetime(2030, 6, 3, hour, minute)  # a Monday


def test_compute_end_adds_duration():
    assert compute_end(dt(10), 90) == dt(11, 30)


def test_overlapping_intervals_detected():
    assert overlaps(dt(10), dt(11), dt(10, 30), dt(11, 30))


def test_identical_intervals_overlap():
    assert overlaps(dt(10), dt(11), dt(10), dt(11))


def test_fully_contained_interval_overlaps():
    assert overlaps(dt(10), dt(12), dt(10, 30), dt(11))


def test_back_to_back_intervals_do_not_overlap():
    """10:00-11:00 and 11:00-12:00 are both bookable."""
    assert not overlaps(dt(10), dt(11), dt(11), dt(12))
    assert not overlaps(dt(11), dt(12), dt(10), dt(11))


def test_disjoint_intervals_do_not_overlap():
    assert not overlaps(dt(9), dt(10), dt(14), dt(15))


def test_to_naive_utc_converts_aware_datetimes():
    aware = datetime(2030, 6, 3, 12, 0, tzinfo=timezone(timedelta(hours=-4)))
    assert to_naive_utc(aware) == datetime(2030, 6, 3, 16, 0)


def test_to_naive_utc_passes_through_naive_datetimes():
    naive = datetime(2030, 6, 3, 16, 0)
    assert to_naive_utc(naive) == naive


def test_to_naive_utc_strips_tzinfo_from_utc():
    assert to_naive_utc(datetime(2030, 6, 3, 16, 0, tzinfo=UTC)).tzinfo is None
