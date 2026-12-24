from datetime import datetime, timedelta

from utils import reservation_logic as rl


# --- program_actual_date_iso -------------------------------------------------

def test_program_actual_date_iso_daytime_program_keeps_same_date():
    assert rl.program_actual_date_iso("2026-09-10", "09:00") == "2026-09-10"


def test_program_actual_date_iso_late_night_program_rolls_to_next_day():
    # 5:00始まり放送日の0-4時台は、実カレンダー上は翌日
    assert rl.program_actual_date_iso("2026-09-10", "02:30") == "2026-09-11"


def test_program_actual_date_iso_invalid_input_returns_original():
    assert rl.program_actual_date_iso("not-a-date", "09:00") == "not-a-date"


# --- broadcast_date ------------------------------------------------------------

def test_broadcast_date_changes_at_five_in_the_morning():
    assert rl.broadcast_date(datetime(2026, 12, 24, 23, 59)).isoformat() == "2026-12-24"
    assert rl.broadcast_date(datetime(2026, 12, 25, 0, 0)).isoformat() == "2026-12-24"
    assert rl.broadcast_date(datetime(2026, 12, 25, 4, 59)).isoformat() == "2026-12-24"
    assert rl.broadcast_date(datetime(2026, 12, 25, 5, 0)).isoformat() == "2026-12-25"


# --- program_air_window -------------------------------------------------------

def test_program_air_window_normal_program():
    program = {"date_iso": "2026-09-10", "start": "09:00", "end": "10:00"}
    start_dt, end_dt = rl.program_air_window(program)
    assert start_dt == datetime(2026, 9, 10, 9, 0)
    assert end_dt == datetime(2026, 9, 10, 10, 0)


def test_program_air_window_overnight_program_end_rolls_to_next_day():
    program = {"date_iso": "2026-09-10", "start": "23:00", "end": "01:00"}
    start_dt, end_dt = rl.program_air_window(program)
    assert start_dt == datetime(2026, 9, 10, 23, 0)
    assert end_dt == datetime(2026, 9, 11, 1, 0)


def test_program_air_window_late_night_program_uses_next_calendar_day():
    program = {"date_iso": "2026-09-10", "start": "02:30", "end": "03:00"}
    start_dt, end_dt = rl.program_air_window(program)
    assert start_dt == datetime(2026, 9, 11, 2, 30)
    assert end_dt == datetime(2026, 9, 11, 3, 0)


def test_program_air_window_invalid_time_returns_none_none():
    program = {"date_iso": "2026-09-10", "start": "bad", "end": "10:00"}
    assert rl.program_air_window(program) == (None, None)


# --- reservation_occurrence_program_dict --------------------------------------

def test_occurrence_dict_for_once_reservation_uses_its_own_date():
    reservation = {
        "repeat": "once", "date_iso": "2026-09-05",
        "start": "07:20", "end": "09:00", "title": "ジャズ・トゥナイト",
    }
    occurrence = rl.reservation_occurrence_program_dict(reservation)
    assert occurrence == {
        "date_iso": "2026-09-05", "start": "07:20", "end": "09:00",
        "title": "ジャズ・トゥナイト",
    }


def test_occurrence_dict_for_once_reservation_without_date_is_none():
    reservation = {"repeat": "once", "start": "07:20", "end": "09:00"}
    assert rl.reservation_occurrence_program_dict(reservation) is None


def test_occurrence_dict_for_weekly_reservation_picks_most_recent_matching_weekday():
    # 2026-09-10は木曜(weekday=3)。月曜(weekday=0)の直近の回は2026-09-07。
    now = datetime(2026, 9, 10, 12, 0)
    reservation = {"repeat": "weekly", "weekday": 0, "start": "06:00", "end": "06:30"}
    occurrence = rl.reservation_occurrence_program_dict(reservation, now=now)
    assert occurrence["date_iso"] == "2026-09-07"


def test_occurrence_dict_for_weekly_reservation_today_is_the_matching_weekday():
    # 2026-09-10は木曜(weekday=3)なので、weekday=3の直近の回は今日そのもの。
    now = datetime(2026, 9, 10, 12, 0)
    reservation = {"repeat": "weekly", "weekday": 3, "start": "06:00", "end": "06:30"}
    occurrence = rl.reservation_occurrence_program_dict(reservation, now=now)
    assert occurrence["date_iso"] == "2026-09-10"


def test_occurrence_dict_for_weekly_reservation_without_weekday_is_none():
    reservation = {"repeat": "weekly", "start": "06:00", "end": "06:30"}
    assert rl.reservation_occurrence_program_dict(reservation) is None


# --- 予約の直近の回 -> 放送時間帯（0-4時台） --------------------------------------
# 予約の date_iso / weekday は実カレンダー上の日付・曜日で保存されている
# （番組表から予約する際に program_actual_date_iso で変換済み）。そのため、
# 予約から求めた放送時間帯が0-4時台でもさらに翌日へずれてはいけない。

def test_occurrence_air_window_for_once_late_night_reservation_keeps_its_date():
    reservation = {
        "repeat": "once", "date_iso": "2026-09-11",
        "start": "02:30", "end": "03:00", "title": "ラジオ深夜便",
    }
    occurrence = rl.reservation_occurrence_program_dict(reservation)
    start_dt, end_dt = rl.program_air_window(occurrence)
    assert start_dt == datetime(2026, 9, 11, 2, 30)
    assert end_dt == datetime(2026, 9, 11, 3, 0)


def test_occurrence_air_window_for_weekly_late_night_reservation_keeps_its_weekday():
    # 2026-09-10は木曜(weekday=3)。木曜1:00の直近の回は当日2026-09-10の1:00。
    now = datetime(2026, 9, 10, 12, 0)
    reservation = {"repeat": "weekly", "weekday": 3, "start": "01:00", "end": "02:00"}
    occurrence = rl.reservation_occurrence_program_dict(reservation, now=now)
    start_dt, end_dt = rl.program_air_window(occurrence)
    assert start_dt == datetime(2026, 9, 10, 1, 0)
    assert end_dt == datetime(2026, 9, 10, 2, 0)


def test_occurrence_air_window_for_once_daytime_reservation_is_unchanged():
    reservation = {
        "repeat": "once", "date_iso": "2026-09-11", "start": "23:00", "end": "01:00",
    }
    occurrence = rl.reservation_occurrence_program_dict(reservation)
    start_dt, end_dt = rl.program_air_window(occurrence)
    assert start_dt == datetime(2026, 9, 11, 23, 0)
    assert end_dt == datetime(2026, 9, 12, 1, 0)


# --- reservation_is_overdue_pending --------------------------------------------

def _not_recording(station):
    return False


def _always_recording(station):
    return True


def test_overdue_pending_true_when_end_time_passed_and_never_run():
    now = datetime(2026, 9, 10, 12, 0)
    reservation = {
        "repeat": "once", "station": "NHK-FM", "date_iso": "2026-09-10",
        "start": "09:00", "end": "10:00",
    }
    assert rl.reservation_is_overdue_pending(reservation, _not_recording, now=now) is True


def test_overdue_pending_false_when_still_in_future():
    now = datetime(2026, 9, 10, 8, 0)
    reservation = {
        "repeat": "once", "station": "NHK-FM", "date_iso": "2026-09-10",
        "start": "09:00", "end": "10:00",
    }
    assert rl.reservation_is_overdue_pending(reservation, _not_recording, now=now) is False


def test_overdue_pending_false_when_already_run():
    now = datetime(2026, 9, 10, 12, 0)
    reservation = {
        "repeat": "once", "station": "NHK-FM", "date_iso": "2026-09-10",
        "start": "09:00", "end": "10:00", "last_run_date": "2026-09-10",
    }
    assert rl.reservation_is_overdue_pending(reservation, _not_recording, now=now) is False


def test_overdue_pending_false_when_currently_recording():
    now = datetime(2026, 9, 10, 12, 0)
    reservation = {
        "repeat": "once", "station": "NHK-FM", "date_iso": "2026-09-10",
        "start": "09:00", "end": "10:00",
    }
    assert rl.reservation_is_overdue_pending(reservation, _always_recording, now=now) is False


def test_overdue_pending_true_for_late_night_reservation_on_the_same_day():
    # 2026-09-11の2:30-3:00の予約は、同日の昼には終了時刻を過ぎている
    now = datetime(2026, 9, 11, 12, 0)
    reservation = {
        "repeat": "once", "station": "NHK-FM", "date_iso": "2026-09-11",
        "start": "02:30", "end": "03:00",
    }
    assert rl.reservation_is_overdue_pending(reservation, _not_recording, now=now) is True


# --- reservation_needs_timefree_recovery ---------------------------------------

def test_needs_recovery_true_for_failed_reservation():
    reservation = {"last_result": "failed"}
    assert rl.reservation_needs_timefree_recovery(reservation, _not_recording) is True


def test_needs_recovery_true_for_partial_reservation():
    reservation = {"last_result": "partial"}
    assert rl.reservation_needs_timefree_recovery(reservation, _not_recording) is True


def test_needs_recovery_false_when_already_downloaded():
    reservation = {"last_result": "failed", "timefree_downloaded": True}
    assert rl.reservation_needs_timefree_recovery(reservation, _not_recording) is False


def test_needs_recovery_false_for_successful_reservation():
    reservation = {"last_result": "success"}
    assert rl.reservation_needs_timefree_recovery(reservation, _not_recording) is False


def test_needs_recovery_true_for_overdue_pending_reservation():
    now = datetime(2026, 9, 10, 12, 0)
    reservation = {
        "repeat": "once", "station": "NHK-FM", "date_iso": "2026-09-10",
        "start": "09:00", "end": "10:00",
    }
    assert rl.reservation_needs_timefree_recovery(reservation, _not_recording, now=now) is True


# --- format_duration -----------------------------------------------------------

def test_format_duration_seconds_only():
    assert rl.format_duration(45) == "45秒"


def test_format_duration_minutes():
    assert rl.format_duration(125) == "2分"


def test_format_duration_hours_and_minutes():
    assert rl.format_duration(3725) == "1時間2分"


def test_format_duration_negative_clamped_to_zero():
    assert rl.format_duration(-10) == "0秒"


# --- should_hand_off_recording ---------------------------------------------------

def _hand_off(now, prior_end, next_start=datetime(2026, 11, 2, 0, 59, 30), margin=30, lead=15):
    return rl.should_hand_off_recording(now, next_start, prior_end, margin, lead)


def test_hand_off_waits_until_just_before_next_program():
    prior_end = datetime(2026, 11, 2, 1, 0, 30)
    assert not _hand_off(datetime(2026, 11, 2, 0, 59, 40), prior_end)
    assert _hand_off(datetime(2026, 11, 2, 0, 59, 45), prior_end)
    assert _hand_off(datetime(2026, 11, 2, 1, 0, 0), prior_end)


def test_hand_off_refuses_when_prior_program_runs_past_next_start():
    """番組表の上で重なる予約は、録音中の方を途中で切らない"""
    prior_end = datetime(2026, 11, 2, 1, 30, 30)
    assert not _hand_off(datetime(2026, 11, 2, 1, 0, 0), prior_end)


# --- reservation_sort_datetime -------------------------------------------------

def test_sort_datetime_uses_next_occurrence_for_weekly():
    weekly = {"repeat": "weekly", "weekday": 3, "start": "06:00", "end": "06:30"}  # 木曜
    sort_dt = rl.reservation_sort_datetime
    # 2026-09-10は木曜
    assert sort_dt(weekly, now=datetime(2026, 9, 9, 12, 0)) == datetime(2026, 9, 10, 6, 0)
    assert sort_dt(weekly, now=datetime(2026, 9, 10, 5, 0)) == datetime(2026, 9, 10, 6, 0)
    assert sort_dt(weekly, now=datetime(2026, 9, 10, 6, 10)) == datetime(2026, 9, 10, 6, 0)  # 放送中
    assert sort_dt(weekly, now=datetime(2026, 9, 10, 6, 30)) == datetime(2026, 9, 17, 6, 0)


def test_sort_datetime_keeps_past_and_late_night_once_reservations_in_place():
    sort_dt = rl.reservation_sort_datetime
    now = datetime(2026, 9, 10, 12, 0)
    once = {"repeat": "once", "date_iso": "2026-09-08", "start": "01:00", "end": "02:00"}
    assert sort_dt(once, now=now) == datetime(2026, 9, 8, 1, 0)
    assert sort_dt({"repeat": "once"}, now=now) == datetime.max


# --- upcoming_reservations ---------------------------------------------------

def test_upcoming_reservations_lists_future_enabled_ones_in_start_order():
    now = datetime(2026, 12, 16, 20, 0)  # 水曜
    later = {"date_iso": "2026-12-16", "start": "22:00", "end": "23:00", "title": "後"}
    sooner = {"date_iso": "2026-12-16", "start": "21:00", "end": "21:30", "title": "先"}
    past = {"date_iso": "2026-12-16", "start": "18:00", "end": "19:00"}
    airing = {"date_iso": "2026-12-16", "start": "19:30", "end": "20:30"}
    disabled = {"date_iso": "2026-12-16", "start": "21:00", "end": "22:00", "enabled": False}
    result = rl.upcoming_reservations([later, past, airing, disabled, sooner], now=now)
    assert [r for _, _, r in result] == [sooner, later]
    assert result[0][:2] == (datetime(2026, 12, 16, 21, 0), datetime(2026, 12, 16, 21, 30))


def test_upcoming_reservations_weekly_already_started_moves_to_next_week():
    now = datetime(2026, 12, 16, 20, 0)  # 水曜
    weekly = {"repeat": "weekly", "weekday": 2, "start": "19:30", "end": "20:30"}
    [(start_dt, end_dt, _)] = rl.upcoming_reservations([weekly], now=now)
    assert start_dt == datetime(2026, 12, 23, 19, 30)
    assert end_dt == datetime(2026, 12, 23, 20, 30)


def test_upcoming_reservations_within_limits_how_far_ahead():
    now = datetime(2026, 12, 16, 20, 0)
    soon = {"date_iso": "2026-12-16", "start": "21:59", "end": "23:00"}
    far = {"date_iso": "2026-12-16", "start": "22:01", "end": "23:00"}
    result = rl.upcoming_reservations([soon, far], now=now, within=timedelta(hours=2))
    assert [r for _, _, r in result] == [soon]
