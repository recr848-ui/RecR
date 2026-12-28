import threading
import time
from datetime import datetime, timedelta

import pytest
import requests


# --- _sanitize_filename ---------------------------------------------------

def test_sanitize_filename_replaces_illegal_characters(manager):
    assert manager._sanitize_filename('a/b\\c:d*e?f"g<h>i|j') == "a_b_c_d_e_f_g_h_i_j"


def test_sanitize_filename_leaves_normal_text_untouched(manager):
    assert manager._sanitize_filename("ミュージックライン") == "ミュージックライン"


@pytest.mark.parametrize("title", ["前\n後", "前\t後\x00", "あ" * 300, "😀" * 200, "a" + "😀" * 200])
def test_recording_file_can_be_created_for_any_title(manager, title):
    """制御文字や長すぎる番組名でも、ファイルを作れる名前になる（作れないと録音が失敗する）"""
    name = manager._build_recording_filename(
        "title_date", "TBS", title, datetime(2026, 9, 10, 9, 0, 0), "aac"
    )
    path = manager.output_dir / name
    path.write_bytes(b"x")
    assert path.exists() and name.endswith("_20260910.aac")


# --- _build_recording_filename ---------------------------------------------

@pytest.mark.parametrize("hour, upcoming, timefree", [
    (4, ["2026-12-24", "2026-12-25", "2026-12-26"], ["2026-12-25", "2026-12-24", "2026-12-23"]),
    (5, ["2026-12-25", "2026-12-26"], ["2026-12-25", "2026-12-24"]),
])
def test_schedule_fetch_keeps_the_current_broadcast_day_after_midnight(
        manager, monkeypatch, hour, upcoming, timefree):
    """0〜4時台に取得しても、放送中の前の放送日の分が抜けないこと"""
    from utils.radiko_manager import schedule

    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 25, hour, 30)

    monkeypatch.setattr(schedule, "datetime", FixedDatetime)
    monkeypatch.setitem(manager.station_mapping, "テスト局", "TEST")
    monkeypatch.setattr(manager, "_fetch_days_parallel",
                        lambda station_id, dates, cancel_event: [d.strftime("%Y-%m-%d") for d in dates])
    assert manager.get_program_schedule("テスト局", days=2) == upcoming
    assert manager.get_timefree_schedule("テスト局", days_back=2) == timefree


def test_build_recording_filename_default_pattern(manager):
    dt = datetime(2026, 9, 10, 14, 30, 5)
    name = manager._build_recording_filename(
        "station_datetime", "NHK-FM", "テスト番組", dt, "aac"
    )
    assert name == "NHK-FM_20260910_143005.aac"


def test_build_recording_filename_title_date_pattern(manager):
    dt = datetime(2026, 9, 5, 7, 20, 0)
    name = manager._build_recording_filename(
        "title_date", "TBSラジオ", "ジャズ・トゥナイト", dt, "mp3"
    )
    assert name == "ジャズ・トゥナイト_20260905.mp3"


def test_build_recording_filename_falls_back_to_station_when_title_missing(manager):
    dt = datetime(2026, 9, 10, 9, 0, 0)
    name = manager._build_recording_filename(
        "date_title", "NHK-FM", "", dt, "aac"
    )
    assert name == "20260910_NHK-FM.aac"


def test_build_recording_filename_unknown_pattern_falls_back_to_default(manager):
    dt = datetime(2026, 9, 10, 9, 0, 0)
    name = manager._build_recording_filename(
        "no_such_pattern", "NHK-FM", "番組", dt, "aac"
    )
    assert name == "NHK-FM_20260910_090000.aac"


def test_build_recording_filename_sanitizes_title(manager):
    dt = datetime(2026, 9, 10, 9, 0, 0)
    name = manager._build_recording_filename(
        "date_title", "NHK-FM", "特集：明日/どうなる？", dt, "aac"
    )
    assert "/" not in name and ":" not in name and "?" not in name


# --- _unique_output_path ----------------------------------------------------

def test_unique_output_path_returns_same_path_when_no_collision(manager, tmp_path):
    path = tmp_path / "foo.aac"
    assert manager._unique_output_path(path) == path


def test_unique_output_path_appends_counter_on_collision(manager, tmp_path):
    path = tmp_path / "foo.aac"
    path.write_bytes(b"")
    (tmp_path / "foo_1.aac").write_bytes(b"")
    result = manager._unique_output_path(path)
    assert result == tmp_path / "foo_2.aac"


# --- _parse_medialist --------------------------------------------------------

SAMPLE_MEDIALIST = """#EXTM3U
#EXT-X-VERSION:6
#EXT-X-TARGETDURATION:5
#EXT-X-ALLOW-CACHE:NO
#EXT-X-MEDIA-SEQUENCE:27104814
#EXT-X-DISCONTINUITY-SEQUENCE:0
#EXT-X-START:TIME-OFFSET=0
#EXT-X-PROGRAM-DATE-TIME:2026-09-10T05:00:00.004+09:00
#EXTINF:5.035,
https://tf-f-rpaa-radiko.smartstream.ne.jp/tf/segments/m/JOAK-FM/20260910/20260910_050000_mvta7.aac
#EXT-X-PROGRAM-DATE-TIME:2026-09-10T05:00:05.039+09:00
#EXTINF:5.035,
https://tf-f-rpaa-radiko.smartstream.ne.jp/tf/segments/m/JOAK-FM/20260910/20260910_050005_ihyel.aac
#EXT-X-PROGRAM-DATE-TIME:2026-09-10T05:00:10.074+09:00
#EXTINF:5.035,
https://tf-f-rpaa-radiko.smartstream.ne.jp/tf/segments/m/JOAK-FM/20260910/20260910_050010_zf7dr.aac
"""


def test_parse_medialist_extracts_sequence_and_duration(manager):
    media_sequence, target_duration, entries = manager._parse_medialist(SAMPLE_MEDIALIST)
    assert media_sequence == 27104814
    assert target_duration == 5.0
    assert len(entries) == 3


def test_parse_medialist_assigns_incrementing_sequence_numbers(manager):
    _, _, entries = manager._parse_medialist(SAMPLE_MEDIALIST)
    assert [e[0] for e in entries] == [27104814, 27104815, 27104816]


def test_parse_medialist_pairs_program_date_time_with_following_segment(manager):
    _, _, entries = manager._parse_medialist(SAMPLE_MEDIALIST)
    assert entries[0][1].endswith("20260910_050000_mvta7.aac")
    assert entries[0][2] == "2026-09-10T05:00:00.004+09:00"
    assert entries[2][2] == "2026-09-10T05:00:10.074+09:00"


def test_parse_medialist_empty_text_returns_no_entries(manager):
    media_sequence, target_duration, entries = manager._parse_medialist("#EXTM3U\n")
    assert entries == []
    assert media_sequence == 0
    assert target_duration == 5.0


# --- _parse_program_date_time ------------------------------------------------

def test_parse_program_date_time_strips_timezone(manager):
    dt = manager._parse_program_date_time("2026-09-10T05:00:00.004+09:00")
    assert dt == datetime(2026, 9, 10, 5, 0, 0, 4000)
    assert dt.tzinfo is None


def test_parse_program_date_time_none_for_empty_value(manager):
    assert manager._parse_program_date_time(None) is None
    assert manager._parse_program_date_time("") is None


def test_parse_program_date_time_none_for_garbage(manager):
    assert manager._parse_program_date_time("not-a-date") is None


# --- _carry_over_query_params -------------------------------------------------

def test_carry_over_query_params_adds_missing_keys(manager):
    source = "https://example.com/playlist.m3u8?station_id=JOAK-FM&ft=1&to=2&l=15&lsid=abc&type=b"
    target = "https://example.com/medialist?session=1.xxx&station_id=JOAK-FM"
    result = manager._carry_over_query_params(source, target, ("ft", "to", "l"))
    assert "ft=1" in result
    assert "to=2" in result
    assert "l=15" in result
    assert "session=1.xxx" in result
    assert "station_id=JOAK-FM" in result


def test_carry_over_query_params_does_not_overwrite_existing(manager):
    source = "https://example.com/playlist.m3u8?ft=1"
    target = "https://example.com/medialist?ft=999"
    result = manager._carry_over_query_params(source, target, ("ft",))
    assert "ft=999" in result
    assert "ft=1" not in result


# --- reservation CRUD --------------------------------------------------------

def test_add_and_get_reservation(manager):
    reservation = manager.add_reservation({
        "station": "NHK-FM", "repeat": "once", "date_iso": "2026-09-10",
        "start": "09:00", "end": "10:00", "title": "テスト番組",
    })
    assert reservation["id"]
    assert reservation["enabled"] is True
    assert reservation["last_run_date"] is None

    fetched = manager.get_reservation(reservation["id"])
    assert fetched == reservation


def test_update_reservation_merges_fields(manager):
    reservation = manager.add_reservation({
        "station": "NHK-FM", "repeat": "once", "date_iso": "2026-09-10",
        "start": "09:00", "end": "10:00", "title": "テスト番組",
    })
    manager.update_reservation(reservation["id"], {"enabled": False})
    fetched = manager.get_reservation(reservation["id"])
    assert fetched["enabled"] is False
    assert fetched["title"] == "テスト番組"


def test_delete_reservation_removes_it(manager):
    reservation = manager.add_reservation({
        "station": "NHK-FM", "repeat": "once", "date_iso": "2026-09-10",
        "start": "09:00", "end": "10:00", "title": "テスト番組",
    })
    manager.delete_reservation(reservation["id"])
    assert manager.get_reservation(reservation["id"]) is None


def test_mark_reservation_run_records_date_and_result(manager):
    reservation = manager.add_reservation({
        "station": "NHK-FM", "repeat": "once", "date_iso": "2026-09-10",
        "start": "09:00", "end": "10:00", "title": "テスト番組",
    })
    manager.mark_reservation_run(reservation["id"], "2026-09-10", result="failed")
    fetched = manager.get_reservation(reservation["id"])
    assert fetched["last_run_date"] == "2026-09-10"
    assert fetched["last_result"] == "failed"


def test_get_due_reservations_returns_reservation_within_grace_window(manager):
    now = datetime.now()
    start = now - timedelta(seconds=30)
    end = now + timedelta(minutes=30)
    manager.add_reservation({
        "station": "NHK-FM", "repeat": "once", "date_iso": now.date().isoformat(),
        "start": start.strftime("%H:%M"), "end": end.strftime("%H:%M"), "title": "現在放送中",
    })
    due = manager.get_due_reservations()
    assert len(due) == 1
    assert due[0][0]["title"] == "現在放送中"


def test_get_due_reservations_skips_disabled(manager):
    now = datetime.now()
    start = now - timedelta(seconds=30)
    end = now + timedelta(minutes=30)
    reservation = manager.add_reservation({
        "station": "NHK-FM", "repeat": "once", "date_iso": now.date().isoformat(),
        "start": start.strftime("%H:%M"), "end": end.strftime("%H:%M"), "title": "無効化済み",
    })
    manager.update_reservation(reservation["id"], {"enabled": False})
    assert manager.get_due_reservations() == []


def test_get_due_reservations_skips_already_run_occurrence(manager):
    now = datetime.now()
    start = now - timedelta(seconds=30)
    end = now + timedelta(minutes=30)
    reservation = manager.add_reservation({
        "station": "NHK-FM", "repeat": "once", "date_iso": now.date().isoformat(),
        "start": start.strftime("%H:%M"), "end": end.strftime("%H:%M"), "title": "実行済み",
    })
    manager.mark_reservation_run(reservation["id"], now.date().isoformat(), result="success")
    assert manager.get_due_reservations() == []


def test_get_due_reservations_returns_occurrence_iso_matching_scheduled_date(manager):
    now = datetime.now()
    start = now - timedelta(seconds=30)
    end = now + timedelta(minutes=30)
    manager.add_reservation({
        "station": "NHK-FM", "repeat": "once", "date_iso": now.date().isoformat(),
        "start": start.strftime("%H:%M"), "end": end.strftime("%H:%M"), "title": "現在放送中",
    })
    due = manager.get_due_reservations()
    _, _, _, occurrence_iso = due[0]
    assert occurrence_iso == now.date().isoformat()


def test_get_due_reservations_margin_triggers_before_scheduled_start(manager):
    # マージン無しではまだ「未来」で対象外の予約が、マージンを付けると
    # record_start_dt が繰り上がって対象に入ることを確認する。
    manager.recording_margin_before_seconds = 30
    manager.recording_margin_after_seconds = 30
    now = datetime.now()
    start = now + timedelta(seconds=20)
    end = now + timedelta(minutes=30)
    manager.add_reservation({
        "station": "NHK-FM", "repeat": "once", "date_iso": now.date().isoformat(),
        "start": start.strftime("%H:%M"), "end": end.strftime("%H:%M"), "title": "もうすぐ開始",
    })
    due = manager.get_due_reservations()
    assert len(due) == 1


def test_get_due_reservations_margin_extends_record_end_dt(manager):
    manager.recording_margin_before_seconds = 30
    manager.recording_margin_after_seconds = 30
    now = datetime.now()
    start = now - timedelta(seconds=30)
    end = now + timedelta(minutes=5)
    manager.add_reservation({
        "station": "NHK-FM", "repeat": "once", "date_iso": now.date().isoformat(),
        "start": start.strftime("%H:%M"), "end": end.strftime("%H:%M"), "title": "延長対象",
    })
    due = manager.get_due_reservations()
    _, record_start_dt, record_end_dt, _ = due[0]
    # 分単位に丸めた end（分単位フォーマット由来の誤差はあるが）に30秒のマージンが
    # 加算されていることを確認する。
    expected_end = datetime.combine(now.date(), end.replace(second=0, microsecond=0).time())
    assert record_end_dt == expected_end + timedelta(seconds=30)


@pytest.mark.parametrize("repeat", ["once", "weekly"])
def test_get_due_reservations_margin_crosses_midnight(manager, monkeypatch, repeat):
    # 0:00開始の番組は、前のマージンの分だけ前日のうちに録音を始める
    class _Clock(datetime):
        current = datetime(2026, 12, 28, 23, 58, 0)

        @classmethod
        def now(cls, tz=None):
            return cls.current

    monkeypatch.setattr("utils.radiko_manager.storage.datetime", _Clock)
    manager.recording_margin_before_seconds = 90
    manager.recording_margin_after_seconds = 90
    reservation = manager.add_reservation({
        "station": "NHK-FM", "repeat": repeat, "date_iso": "2026-12-29", "weekday": 1,
        "start": "00:00", "end": "00:30", "title": "0時の番組",
    })
    assert manager.get_due_reservations() == []  # 23:58:00 はまだマージンの前

    _Clock.current = datetime(2026, 12, 28, 23, 58, 45)
    (_, record_start_dt, _, occurrence_iso), = manager.get_due_reservations()
    assert record_start_dt == datetime(2026, 12, 28, 23, 58, 30)
    assert occurrence_iso == "2026-12-29"

    # 録音を始めた回は、日付が変わっても二重に始めない
    manager.mark_reservation_run(reservation["id"], occurrence_iso)
    _Clock.current = datetime(2026, 12, 29, 0, 0, 30)
    assert manager.get_due_reservations() == []


@pytest.mark.parametrize("own, expected", [
    ({}, (30, 90)),
    ({"margin_before": None, "margin_after": None}, (30, 90)),
    ({"margin_before": 0}, (0, 90)),
    ({"margin_after": 120}, (30, 120)),
])
def test_reservation_margins_override_settings(manager, own, expected):
    manager.recording_margin_before_seconds = 30
    manager.recording_margin_after_seconds = 90
    now = datetime.now()
    start = (now - timedelta(seconds=40)).replace(second=0, microsecond=0)
    end = start + timedelta(minutes=10)
    manager.add_reservation({
        "station": "NHK-FM", "repeat": "once", "date_iso": start.date().isoformat(),
        "start": start.strftime("%H:%M"), "end": end.strftime("%H:%M"), **own,
    })
    (_, record_start_dt, record_end_dt, _), = manager.get_due_reservations()
    assert (start - record_start_dt, record_end_dt - end) == tuple(timedelta(seconds=s) for s in expected)


def test_freeword_margins_are_copied_to_its_reservations(manager):
    start = (datetime.now() + timedelta(days=1)).replace(hour=12, minute=0)
    programs = [{"date_iso": start.date().isoformat(), "start": "12:00", "end": "12:30", "title": "朗読の時間"}]
    freeword = manager.add_freeword({"keyword": "朗読", "stations": ["NHK-FM"], "margin_after": 120})
    manager.scan_freewords_for_station("NHK-FM", programs)
    reservation, = manager.load_reservations()
    assert (reservation["margin_before"], reservation["margin_after"]) == (None, 120)

    # キーワードの指定を変えると、まだ録音していない自動予約にも反映する
    manager.update_freeword(freeword["id"], {"margin_before": 60, "margin_after": None})
    manager.scan_freewords_for_station("NHK-FM", programs)
    reservation, = manager.load_reservations()
    assert (reservation["margin_before"], reservation["margin_after"]) == (60, None)


# --- download concurrency helpers --------------------------------------------

class _FakeThread:
    def __init__(self, alive):
        self._alive = alive

    def is_alive(self):
        return self._alive


def test_is_download_active_true_when_thread_alive(manager):
    manager._downloads["NHK-FM|20260910050000"] = {"thread": _FakeThread(True)}
    assert manager.is_download_active("NHK-FM", "20260910050000") is True


def test_is_download_active_false_when_no_entry(manager):
    assert manager.is_download_active("NHK-FM", "20260910050000") is False


def test_is_download_limit_reached_respects_max_concurrent(manager):
    manager.max_concurrent_timefree_downloads = 2
    manager._downloads["a"] = {"thread": _FakeThread(True)}
    assert manager.is_download_limit_reached() is False
    manager._downloads["b"] = {"thread": _FakeThread(True)}
    assert manager.is_download_limit_reached() is True


def test_is_download_limit_reached_ignores_dead_threads(manager):
    manager.max_concurrent_timefree_downloads = 1
    manager._downloads["a"] = {"thread": _FakeThread(False)}
    assert manager.is_download_limit_reached() is False


# --- prune_stale_schedule_cache -----------------------------------------------

def test_prune_stale_schedule_cache_removes_unknown_station_keys(manager):
    manager.station_mapping = {"NHK-FM": "JOAK-FM", "TBSラジオ": "TBS"}
    manager._save_cache_file({
        "NHK-FM": {"fetched_at": "2026-09-10T00:00:00", "programs": []},
        "TBS": {"fetched_at": "2026-09-02T00:00:00", "programs": []},  # 改称前の古いキー
        "bayfm78": {"fetched_at": "2026-09-02T00:00:00", "programs": []},  # 表記違いの古いキー
    })
    removed = manager.prune_stale_schedule_cache()
    assert sorted(removed) == ["TBS", "bayfm78"]
    cache = manager._load_cache_file()
    assert set(cache.keys()) == {"NHK-FM"}


def test_prune_stale_schedule_cache_keeps_timefree_keys_for_current_stations(manager):
    manager.station_mapping = {"NHK-FM": "JOAK-FM"}
    manager._save_cache_file({
        "NHK-FM": {"fetched_at": "2026-09-10T00:00:00", "programs": []},
        "NHK-FM::timefree": {"fetched_at": "2026-09-10T00:00:00", "programs": []},
        "OldStation::timefree": {"fetched_at": "2026-09-02T00:00:00", "programs": []},
    })
    removed = manager.prune_stale_schedule_cache()
    assert removed == ["OldStation::timefree"]
    cache = manager._load_cache_file()
    assert set(cache.keys()) == {"NHK-FM", "NHK-FM::timefree"}


def test_prune_stale_schedule_cache_no_op_when_nothing_stale(manager):
    manager.station_mapping = {"NHK-FM": "JOAK-FM"}
    manager._save_cache_file({"NHK-FM": {"fetched_at": "2026-09-10T00:00:00", "programs": []}})
    assert manager.prune_stale_schedule_cache() == []


# --- ライブ再生 --------------------------------------------------------------

def test_playback_output_worker_stops_fetch_side_when_output_fails(manager, monkeypatch):
    """出力側が異常終了したら stop_event を立てて取得側も止める
    （立てないと、消費されないPCMがバッファに溜まり続けてメモリを食い潰す）"""
    import sys
    import threading
    import types

    from utils.radiko_manager import _LiveAudioBuffer

    def failing_stream(**kwargs):
        raise RuntimeError("audio device lost")

    monkeypatch.setitem(
        sys.modules, "sounddevice", types.SimpleNamespace(RawOutputStream=failing_stream)
    )
    monkeypatch.setattr(manager, "PLAYBACK_PREBUFFER_SECONDS", 0.0)
    buffer = _LiveAudioBuffer()
    buffer.sample_rate = 48000
    buffer.push(b"\x00" * 4096)
    stop_event = threading.Event()

    manager._playback_output_worker(stop_event, buffer)

    assert stop_event.is_set()


# --- 設定・予約ファイルの保存と破損からの復元 ------------------------------------

def test_save_leaves_no_temp_file_and_updates_backup(manager):
    import json

    manager.add_reservation({"station": "TBS", "start": "01:00", "end": "02:00"})

    assert not list(manager.cache_dir.glob("*.tmp"))
    backup = json.loads(manager.export_file.read_text(encoding="utf-8"))
    assert len(backup["reservations"]) == 1


def test_interrupted_save_keeps_previous_file(manager, monkeypatch):
    """書き込みの途中で落ちても、元のファイルは直前の内容のまま残る"""
    import json

    import utils.json_store as json_store

    manager.add_reservation({"station": "TBS", "start": "01:00", "end": "02:00"})

    def crash(*args, **kwargs):
        raise KeyboardInterrupt("killed mid-write")

    monkeypatch.setattr(json_store.json, "dump", crash)
    try:
        manager.add_reservation({"station": "QRR", "start": "03:00", "end": "04:00"})
    except KeyboardInterrupt:
        pass
    monkeypatch.undo()

    saved = json.loads(manager.reservations_file.read_text(encoding="utf-8"))
    assert [r["station"] for r in saved] == ["TBS"]


def test_corrupt_reservations_are_restored_from_backup(manager):
    """壊れた予約ファイルを空扱いにせず、自動バックアップから復元する
    （空扱いにすると、次の保存でバックアップまで空で上書きされる）"""
    import json

    manager.add_reservation({"station": "TBS", "start": "01:00", "end": "02:00"})
    manager.add_reservation({"station": "QRR", "start": "03:00", "end": "04:00"})
    manager.reservations_file.write_text('[{"station": "TB', encoding="utf-8")

    manager.save_settings({"prevent_sleep": True})

    assert [r["station"] for r in manager.load_reservations()] == ["TBS", "QRR"]
    backup = json.loads(manager.export_file.read_text(encoding="utf-8"))
    assert len(backup["reservations"]) == 2
    assert (manager.cache_dir / "reservations.json.corrupt").exists()


def test_corrupt_reservations_without_backup_load_as_empty(manager):
    manager.reservations_file.write_text("", encoding="utf-8")

    assert manager.load_reservations() == []
    assert not manager.reservations_file.exists()
    assert (manager.cache_dir / "reservations.json.corrupt").exists()


# --- 通信エラー時の再試行 ------------------------------------------------------

class _FakeResponse:
    def __init__(self, status_code=200, text="", content=b""):
        self.status_code = status_code
        self.text = text
        self.content = content

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            raise requests.HTTPError(f"{self.status_code}")


class _InstantEvent:
    """wait()で実際には待たない threading.Event の代用（再試行の待ち時間を省く）"""

    def __init__(self):
        self._set = False

    def is_set(self):
        return self._set

    def set(self):
        self._set = True

    def wait(self, timeout=None):
        return self._set


def test_get_with_retry_recovers_from_transient_errors(manager):

    outcomes = [
        requests.exceptions.ReadTimeout("timed out"),
        requests.exceptions.ConnectionError("unreachable"),
        _FakeResponse(503),
        _FakeResponse(200, text="ok"),
    ]

    def fake_get(url, **kwargs):
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    res = manager._get_with_retry(fake_get, "http://x/", _InstantEvent(), timeout=10)

    assert res.text == "ok"
    assert outcomes == []


def test_get_with_retry_does_not_retry_client_errors(manager):
    calls = []

    def fake_get(url, **kwargs):
        calls.append(url)
        return _FakeResponse(403)

    res = manager._get_with_retry(fake_get, "http://x/", _InstantEvent())

    assert res.status_code == 403
    assert len(calls) == 1


def test_get_with_retry_gives_up_after_budget(manager, monkeypatch):
    import pytest

    monkeypatch.setattr(manager, "FETCH_RETRY_BUDGET_SECONDS", 0)

    def fake_get(url, **kwargs):
        raise requests.exceptions.ConnectionError("unreachable")

    with pytest.raises(requests.exceptions.ConnectionError):
        manager._get_with_retry(fake_get, "http://x/", _InstantEvent())


def test_get_with_retry_returns_none_when_stopped_while_waiting(manager):
    import threading


    stop_event = threading.Event()

    def fake_get(url, **kwargs):
        stop_event.set()
        raise requests.exceptions.ConnectionError("unreachable")

    assert manager._get_with_retry(fake_get, "http://x/", stop_event) is None


def test_iter_live_segments_survives_single_medialist_failure(manager, monkeypatch):
    """medialistの取得が1回失敗しただけでは録音を打ち切らない"""


    polls = {"count": 0}

    def fake_get(url, headers=None, timeout=None):
        if "master" in url:
            return _FakeResponse(text="#EXTM3U\nhttp://x/medialist.m3u8\n")
        if "medialist" in url:
            polls["count"] += 1
            if polls["count"] == 3:
                raise requests.exceptions.ReadTimeout("timed out")
            return _FakeResponse(text=(
                "#EXTM3U\n#EXT-X-TARGETDURATION:5\n"
                f"#EXT-X-MEDIA-SEQUENCE:{polls['count']}\nhttp://x/seg{polls['count']}.aac\n"
            ))
        return _FakeResponse(content=url.encode())

    monkeypatch.setattr(requests, "get", fake_get)
    monkeypatch.setattr(time, "sleep", lambda seconds: None)

    segments = []
    for segment in manager._iter_live_segments("http://x/master.m3u8", {}, _InstantEvent()):
        segments.append(segment)
        if len(segments) == 5:
            break

    assert len(segments) == 5


def _fake_live_get_with_expiring_session(expired_sessions):
    """マスタープレイリストを取るたびに新しいセッションを払い出し、expired_sessions に
    含まれるセッションのmedialistは404を返す requests.get の代用"""
    state = {"session": 0, "polls": 0}

    def fake_get(url, headers=None, timeout=None):
        if "master" in url:
            state["session"] += 1
            return _FakeResponse(text=f"#EXTM3U\nhttp://x/medialist.m3u8?session={state['session']}\n")
        if "medialist" in url:
            state["polls"] += 1
            session = int(url.rsplit("=", 1)[1])
            if session in expired_sessions(state):
                return _FakeResponse(404)
            return _FakeResponse(text=(
                "#EXTM3U\n#EXT-X-TARGETDURATION:5\n"
                f"#EXT-X-MEDIA-SEQUENCE:{state['polls']}\nhttp://x/s{session}_{state['polls']}.aac\n"
            ))
        return _FakeResponse(content=url.encode())

    return fake_get, state


def test_iter_live_segments_renews_session_when_medialist_expires(manager, monkeypatch):
    """通信断のあいだにセッションが切れてmedialistが404になっても、取り直して続行する"""

    # 3回目のポーリング以降、最初のセッションは期限切れになる
    fake_get, state = _fake_live_get_with_expiring_session(
        lambda state: {1} if state["polls"] >= 3 else set()
    )
    monkeypatch.setattr(requests, "get", fake_get)
    monkeypatch.setattr(time, "sleep", lambda seconds: None)

    segments = []
    for segment in manager._iter_live_segments("http://x/master.m3u8", {}, _InstantEvent()):
        segments.append(segment)
        if len(segments) == 5:
            break

    assert len(segments) == 5
    assert state["session"] == 2
    assert segments[-1].startswith(b"http://x/s2_")


def test_iter_live_segments_gives_up_when_renewed_session_also_fails(manager, monkeypatch):
    """取り直したセッションも直後に4xxなら、無限に取り直さず例外にする"""
    import pytest


    fake_get, state = _fake_live_get_with_expiring_session(lambda state: {1, 2, 3, 4})
    monkeypatch.setattr(requests, "get", fake_get)
    monkeypatch.setattr(time, "sleep", lambda seconds: None)

    with pytest.raises(requests.HTTPError):
        list(manager._iter_live_segments("http://x/master.m3u8", {}, _InstantEvent()))

    assert state["session"] == 2


# --- タイムフリー取得中のセッション切れ ----------------------------------------

_TF_BASE = datetime(2026, 10, 4, 19, 30, 0)


def _install_fake_timefree_server(monkeypatch, expired_sessions):
    """タイムフリー配信の代用を requests.Session に差し込む

    プレイリストを取るたびに新しいセッションを払い出す。medialistは5秒刻みの
    セグメントを3件ずつ、ポーリングのたびに1件ずつ進めて返す。expired_sessions に
    含まれるセッションは、3回目のポーリングから404を返す（通信断で期限切れになった
    状況の再現）。取り直したセッションは、指定された開始時刻の1件手前から始める
    （開始時刻を秒単位に丸めたせいで取得済みの1件が重複する状況の再現）。
    """
    from urllib.parse import parse_qs, urlparse


    sessions = {}

    def fake_get(url, headers=None, timeout=None):
        query = parse_qs(urlparse(url).query)
        if "/playlist" in url:
            number = len(sessions) + 1
            start = datetime.strptime(query["ft"][0], "%Y%m%d%H%M%S")
            if number > 1:
                start -= timedelta(seconds=5)
            sessions[number] = {"start": start, "polls": 0}
            return _FakeResponse(text=f"#EXTM3U\nhttp://x/medialist?session={number}\n")
        if "/medialist" in url:
            number = int(query["session"][0])
            state = sessions[number]
            if number in expired_sessions and state["polls"] >= 2:
                return _FakeResponse(404)
            first = state["polls"]
            state["polls"] += 1
            lines = ["#EXTM3U", "#EXT-X-TARGETDURATION:5", f"#EXT-X-MEDIA-SEQUENCE:{first}"]
            for i in range(first, first + 3):
                seg_dt = state["start"] + timedelta(seconds=5 * i)
                lines.append(f"#EXT-X-PROGRAM-DATE-TIME:{seg_dt.isoformat()}+09:00")
                lines.append(f"http://x/seg/{seg_dt:%H%M%S}")
            return _FakeResponse(text="\n".join(lines) + "\n")
        return _FakeResponse(content=url.rsplit("/", 1)[1].encode())

    class FakeSession:
        get = staticmethod(fake_get)

    monkeypatch.setattr(requests, "Session", FakeSession)
    monkeypatch.setattr(time, "sleep", lambda seconds: None)
    return sessions


def _tf_playlist_url(ft_dt):
    return f"http://x/playlist?ft={ft_dt:%Y%m%d%H%M%S}"


def test_iter_timefree_segments_resumes_from_where_session_expired(manager, monkeypatch):
    """途中でmedialistが404になっても完了扱いにせず、続きの時刻から取り直して最後まで取る"""
    sessions = _install_fake_timefree_server(monkeypatch, expired_sessions={1})

    segments = list(manager._iter_timefree_segments(
        _tf_playlist_url(_TF_BASE), {}, _InstantEvent(), _TF_BASE + timedelta(seconds=60),
        renew_playlist_url=_tf_playlist_url,
    ))

    expected = [f"1930{second:02d}".encode() for second in range(0, 60, 5)]
    assert segments == expected
    assert len(sessions) == 2


def test_fetch_timefree_ranges_parallel_reports_each_range(manager, monkeypatch):
    """区間ごとに、取れたセグメントを開始時刻つきで渡し、最後まで取れたかを返す"""
    import threading

    logs = []

    def fake_iter(url, headers, stop_event, to_dt, renew_playlist_url=None, log=None, with_times=False):
        assert with_times
        logs.append(log)
        from_dt = datetime.strptime(url.split("ft=")[1][:14], "%Y%m%d%H%M%S")
        while from_dt < to_dt and not stop_event.wait(0.01):
            yield from_dt, f"{from_dt:%H%M%S}".encode()
            from_dt += timedelta(seconds=5)

    monkeypatch.setattr(manager, "_iter_timefree_segments", fake_iter)
    got = []
    lock = threading.Lock()

    def on_segment(idx, seg_dt, data):
        with lock:
            got.append((idx, data))

    ranges = [(_TF_BASE, _TF_BASE + timedelta(seconds=10)),
              (_TF_BASE + timedelta(seconds=10), _TF_BASE + timedelta(seconds=20))]
    outcomes = manager._fetch_timefree_ranges_parallel(
        "http://x/playlist", "TBS", "token", ranges, threading.Event(), on_segment, log="fp-log",
    )
    assert outcomes == ['done', 'done']
    assert sorted(got) == [(0, b"193000"), (0, b"193005"), (1, b"193010"), (1, b"193015")]
    assert logs == ["fp-log", "fp-log"]

    # 終わらない区間でも、should_stop が True を返せば止まる
    endless = [(_TF_BASE, _TF_BASE + timedelta(days=1))]
    outcomes = manager._fetch_timefree_ranges_parallel(
        "http://x/playlist", "TBS", "token", endless, threading.Event(), lambda *a: None,
        should_stop=lambda: True,
    )
    assert outcomes == ['stopped']


def test_iter_timefree_segments_fails_when_it_cannot_resume(manager, monkeypatch):
    """取り直しても進まない（取り直した先も404）なら、途中までを成功扱いにせず例外にする"""
    import pytest

    _install_fake_timefree_server(monkeypatch, expired_sessions={1, 2, 3})

    def renew_without_progress(ft_dt):
        # 取り直した先が1件も新しいセグメントを返さない状況にするため、
        # 取得済みの範囲しか載らない時刻から始めさせる
        return _tf_playlist_url(_TF_BASE - timedelta(seconds=5))

    with pytest.raises(requests.HTTPError):
        list(manager._iter_timefree_segments(
            _tf_playlist_url(_TF_BASE), {}, _InstantEvent(), _TF_BASE + timedelta(seconds=60),
            renew_playlist_url=renew_without_progress,
        ))


def test_iter_timefree_segments_treats_404_near_the_end_as_complete(manager, monkeypatch):
    """番組の終端付近での404は、これまでどおり正常終了とする"""
    _install_fake_timefree_server(monkeypatch, expired_sessions={1})

    segments = list(manager._iter_timefree_segments(
        _tf_playlist_url(_TF_BASE), {}, _InstantEvent(), _TF_BASE + timedelta(seconds=30),
        renew_playlist_url=_tf_playlist_url,
    ))

    assert segments == [b"193000", b"193005", b"193010", b"193015"]


def _install_stalling_timefree_server(monkeypatch, segment_count, offset=timedelta(0)):
    """medialistが毎回同じ segment_count 件（5秒刻み）だけを返し、それ以上進まない配信。
    offset を渡すと、各セグメントの開始時刻をその分ずらす"""

    def fake_get(url, headers=None, timeout=None):
        if "/playlist" in url:
            return _FakeResponse(text="#EXTM3U\nhttp://x/medialist?session=1\n")
        if "/medialist" in url:
            lines = ["#EXTM3U", "#EXT-X-TARGETDURATION:5", "#EXT-X-MEDIA-SEQUENCE:0"]
            for i in range(segment_count):
                seg_dt = _TF_BASE + timedelta(seconds=5 * i) + offset
                lines.append(f"#EXT-X-PROGRAM-DATE-TIME:{seg_dt.isoformat()}+09:00")
                lines.append(f"http://x/seg/{seg_dt:%H%M%S}")
            return _FakeResponse(text="\n".join(lines) + "\n")
        return _FakeResponse(content=url.rsplit("/", 1)[1].encode())

    class FakeSession:
        get = staticmethod(fake_get)

    monkeypatch.setattr(requests, "Session", FakeSession)
    monkeypatch.setattr(time, "sleep", lambda seconds: None)


def test_iter_timefree_segments_ends_without_stall_when_times_are_slightly_early(manager, monkeypatch, caplog):
    """セグメントの開始時刻が数ミリ秒早くても、最後のセグメントを取った時点で終わる
    （続きが無いことを確かめる約25秒の待ちに落ちない）"""
    import logging

    _install_stalling_timefree_server(monkeypatch, segment_count=6, offset=timedelta(milliseconds=-4))
    with caplog.at_level(logging.INFO, logger="utils.radiko_manager"):
        segments = list(manager._iter_timefree_segments(
            _tf_playlist_url(_TF_BASE), {}, _InstantEvent(), _TF_BASE + timedelta(seconds=30),
        ))

    assert len(segments) == 6
    assert not any("区間の終わりまで取得しました" in r.getMessage() for r in caplog.records)


def test_iter_timefree_segments_stall_at_the_end_is_logged_as_info(manager, monkeypatch, caplog):
    """終端付近まで取り終えてから新規セグメントが来なくなったのは正常終了。警告は出さない"""
    import logging

    _install_stalling_timefree_server(monkeypatch, segment_count=6)
    with caplog.at_level(logging.INFO, logger="utils.radiko_manager"):
        segments = list(manager._iter_timefree_segments(
            _tf_playlist_url(_TF_BASE), {}, _InstantEvent(), _TF_BASE + timedelta(seconds=40),
        ))

    assert len(segments) == 6
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert any("区間の終わりまで取得しました" in r.getMessage() for r in caplog.records)


def test_iter_timefree_segments_stall_in_the_middle_warns_and_fails(manager, monkeypatch, caplog):
    import logging

    import pytest

    _install_stalling_timefree_server(monkeypatch, segment_count=6)
    with caplog.at_level(logging.INFO, logger="utils.radiko_manager"):
        with pytest.raises(RuntimeError):
            list(manager._iter_timefree_segments(
                _tf_playlist_url(_TF_BASE), {}, _InstantEvent(), _TF_BASE + timedelta(seconds=120),
            ))

    assert any(
        r.levelno == logging.WARNING and "新規セグメントを取得できず" in r.getMessage()
        for r in caplog.records
    )


# --- 番組画像のディスクキャッシュ ------------------------------------------------

def test_prune_image_cache_removes_oldest_until_under_limit(manager, monkeypatch):
    import os

    manager.image_cache_dir.mkdir(parents=True, exist_ok=True)
    for i in range(10):
        path = manager.image_cache_dir / f"{i}.jpg"
        path.write_bytes(b"x" * 100)
        os.utime(path, (1_000_000 + i, 1_000_000 + i))
    monkeypatch.setattr(manager, "IMAGE_CACHE_MAX_BYTES", 500)

    removed = manager.prune_image_cache()

    # 上限500の8割（400バイト＝4件）まで、古いものから削除する
    assert removed == 6
    assert sorted(p.name for p in manager.image_cache_dir.iterdir()) == [
        "6.jpg", "7.jpg", "8.jpg", "9.jpg"
    ]


def test_prune_image_cache_no_op_when_under_limit_or_missing(manager):
    assert manager.prune_image_cache() == 0

    manager.image_cache_dir.mkdir(parents=True, exist_ok=True)
    (manager.image_cache_dir / "a.jpg").write_bytes(b"x" * 100)

    assert manager.prune_image_cache() == 0
    assert (manager.image_cache_dir / "a.jpg").exists()


def test_write_json_atomic_retries_then_succeeds_when_replace_is_briefly_denied(tmp_path, monkeypatch):
    """差し替えが一時的に拒否されても（ウイルス対策ソフトの検査中など）、再試行して保存する"""
    import json
    import os

    import utils.json_store as json_store

    target = tmp_path / "data.json"
    real_replace = os.replace
    attempts = {"count": 0}

    def flaky_replace(src, dst):
        attempts["count"] += 1
        if attempts["count"] < 4:
            raise PermissionError("in use")
        real_replace(src, dst)

    monkeypatch.setattr(json_store.os, "replace", flaky_replace)
    monkeypatch.setattr(json_store.time, "sleep", lambda seconds: None)

    json_store.write_json_atomic(target, {"a": 1})

    assert json.loads(target.read_text(encoding="utf-8")) == {"a": 1}
    assert attempts["count"] == 4


def test_write_json_atomic_falls_back_to_direct_write_when_replace_keeps_failing(tmp_path, monkeypatch):
    """差し替えがずっと拒否され続ける場合も、保存自体は諦めず直接上書きする"""
    import json

    import utils.json_store as json_store

    target = tmp_path / "data.json"
    target.write_text('{"old": true}', encoding="utf-8")

    def denied(src, dst):
        raise PermissionError("in use")

    monkeypatch.setattr(json_store.os, "replace", denied)
    monkeypatch.setattr(json_store.time, "sleep", lambda seconds: None)

    json_store.write_json_atomic(target, {"a": 1})

    assert json.loads(target.read_text(encoding="utf-8")) == {"a": 1}
    assert not list(tmp_path.glob("*.tmp"))


# --- scan_freewords_for_station ------------------------------------------

_FW_STATION = "NHK FM（東京）"


def _fw_date(days=2):
    return (datetime.now() + timedelta(days=days)).date().isoformat()


def _fw_program(date_iso, start, end, title):
    return {"date_iso": date_iso, "start": start, "end": end, "title": title, "desc": "", "pfm": ""}


def _fw_setup(manager, keyword="マイ・フェイバリット・アルバム"):
    return manager.add_freeword({"keyword": keyword, "stations": [_FW_STATION]})


def _fw_reservations(manager):
    return [r for r in manager.load_reservations() if r.get("station") == _FW_STATION]


def test_scan_freewords_creates_one_reservation_per_slot(manager):
    _fw_setup(manager)
    day = _fw_date()
    programs = [
        _fw_program(day, "18:00", "18:50", "マイ・フェイバリット・アルバム　９月１日"),
        _fw_program(day, "22:30", "23:20", "マイ・フェイバリット・アルバム"),
        _fw_program(day, "21:45", "22:30", "ミュージックライン"),
    ]
    assert len(manager.scan_freewords_for_station(_FW_STATION, programs)) == 2
    assert manager.scan_freewords_for_station(_FW_STATION, programs) == []
    assert sorted(r["start"] for r in _fw_reservations(manager)) == ["18:00", "22:30"]


def test_scan_freewords_updates_title_instead_of_adding_when_subtitle_appears(manager):
    """NHKは放送が近づくと副題が付く。同じ枠に2件目を作らず、番組名を書き換える"""
    _fw_setup(manager)
    day = _fw_date()
    manager.scan_freewords_for_station(
        _FW_STATION, [_fw_program(day, "22:30", "23:20", "マイ・フェイバリット・アルバム")]
    )
    manager.scan_freewords_for_station(
        _FW_STATION, [_fw_program(day, "22:30", "23:20", "マイ・フェイバリット・アルバム　選　９月３日")]
    )
    reservations = _fw_reservations(manager)
    assert len(reservations) == 1
    assert reservations[0]["title"] == "マイ・フェイバリット・アルバム　選　９月３日"


def test_scan_freewords_moves_reservation_when_program_time_changes(manager):
    """時刻が変わった回は、古い枠の予約を消して新しい枠に作り直す
    （古い枠の予約が残ると、先に局を使って新しい枠が録れなくなる）"""
    _fw_setup(manager)
    day = _fw_date()
    other = _fw_program(day, "06:00", "07:00", "別の番組")
    manager.scan_freewords_for_station(
        _FW_STATION, [other, _fw_program(day, "22:30", "23:20", "マイ・フェイバリット・アルバム")]
    )
    manager.scan_freewords_for_station(
        _FW_STATION, [other, _fw_program(day, "22:40", "23:30", "マイ・フェイバリット・アルバム")]
    )
    assert [(r["start"], r["end"]) for r in _fw_reservations(manager)] == [("22:40", "23:30")]


def test_scan_freewords_keeps_reservations_outside_fetched_range(manager):
    """番組表の取得範囲外（取れた日より先）の予約は、一致する番組が無くても消さない"""
    _fw_setup(manager)
    far = _fw_date(days=8)
    near = _fw_date(days=2)
    manager.scan_freewords_for_station(
        _FW_STATION, [_fw_program(far, "22:30", "23:20", "マイ・フェイバリット・アルバム")]
    )
    manager.scan_freewords_for_station(
        _FW_STATION, [_fw_program(near, "06:00", "07:00", "別の番組")]
    )
    assert [r["date_iso"] for r in _fw_reservations(manager)] == [far]


def test_scan_freewords_does_not_touch_run_or_manual_or_disabled_keyword_reservations(manager):
    _fw_setup(manager)
    day = _fw_date()
    run = manager.add_reservation({
        "station": _FW_STATION, "repeat": "once", "date_iso": day, "start": "18:00", "end": "18:50",
        "title": "古い名前", "source": "freeword", "keyword_id": "deleted-keyword",
    })
    manual = manager.add_reservation({
        "station": _FW_STATION, "repeat": "once", "date_iso": day, "start": "22:30", "end": "23:20",
        "title": "手動で入れた予約",
    })
    programs = [
        _fw_program(day, "06:00", "07:00", "別の番組"),
        _fw_program(day, "18:00", "18:50", "マイ・フェイバリット・アルバム"),
        _fw_program(day, "22:30", "23:20", "マイ・フェイバリット・アルバム"),
    ]
    assert manager.scan_freewords_for_station(_FW_STATION, programs) == []
    assert manager.get_reservation(run["id"])["title"] == "古い名前"
    assert manager.get_reservation(manual["id"])["title"] == "手動で入れた予約"
    assert len(_fw_reservations(manager)) == 2


def test_scan_freewords_skips_slot_covered_by_weekly_reservation(manager):
    _fw_setup(manager)
    day = _fw_date()
    weekday = datetime.strptime(day, "%Y-%m-%d").weekday()
    manager.add_reservation({
        "station": _FW_STATION, "repeat": "weekly", "weekday": weekday,
        "start": "22:30", "end": "23:20", "title": "毎週",
    })
    manager.scan_freewords_for_station(
        _FW_STATION, [_fw_program(day, "22:30", "23:20", "マイ・フェイバリット・アルバム")]
    )
    assert [r["repeat"] for r in _fw_reservations(manager)] == ["weekly"]


def test_scan_freewords_removes_existing_duplicates_in_same_slot(manager):
    """以前の版で番組名違いのまま同じ枠に作られていた重複を、1件にまとめる"""
    freeword = _fw_setup(manager)
    day = _fw_date()
    for title in ("マイ・フェイバリット・アルバム", "マイ・フェイバリット・アルバム　選　９月３日"):
        manager.add_reservation({
            "station": _FW_STATION, "repeat": "once", "date_iso": day, "start": "22:30", "end": "23:20",
            "title": title, "source": "freeword", "keyword_id": freeword["id"],
        })
    manager.scan_freewords_for_station(
        _FW_STATION, [_fw_program(day, "22:30", "23:20", "マイ・フェイバリット・アルバム　選　９月３日")]
    )
    reservations = _fw_reservations(manager)
    assert len(reservations) == 1
    assert reservations[0]["title"] == "マイ・フェイバリット・アルバム　選　９月３日"


def test_scan_freewords_from_parallel_threads_does_not_duplicate(manager):
    import threading

    _fw_setup(manager)
    day = _fw_date()
    programs = [_fw_program(day, "22:30", "23:20", "マイ・フェイバリット・アルバム")]
    barrier = threading.Barrier(4)

    def scan():
        barrier.wait()
        manager.scan_freewords_for_station(_FW_STATION, programs)

    threads = [threading.Thread(target=scan) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(_fw_reservations(manager)) == 1


def test_get_due_reservations_logs_missed_start_once(manager, caplog):
    import logging

    now = datetime.now()
    if (now - timedelta(minutes=10)).date() != now.date() or (now + timedelta(minutes=30)).date() != now.date():
        pytest.skip("日付をまたぐ時間帯は対象外")
    manager.add_reservation({
        "station": "NHK-FM", "repeat": "once", "date_iso": now.date().isoformat(),
        "start": (now - timedelta(minutes=10)).strftime("%H:%M"),
        "end": (now + timedelta(minutes=30)).strftime("%H:%M"), "title": "始まらなかった番組",
    })
    with caplog.at_level(logging.WARNING, logger="utils.radiko_manager"):
        assert manager.get_due_reservations() == []
        manager.get_due_reservations()
    assert len([r for r in caplog.records if "始まらなかった番組" in r.getMessage()]) == 1


# --- 録音ファイルへのタグ書き込み ------------------------------------------------

def _make_m4a(path):
    import av
    import numpy as np

    with av.open(str(path), "w", format="mp4") as container:
        stream = container.add_stream("aac", rate=24000, layout="stereo")
        for i in range(10):
            frame = av.AudioFrame.from_ndarray(
                np.zeros((1, 2048), dtype=np.int16), format="s16", layout="stereo"
            )
            frame.sample_rate = 24000
            frame.pts = i * 1024
            for packet in stream.encode(frame):
                container.mux(packet)
        for packet in stream.encode(None):
            container.mux(packet)


def test_write_metadata_tags_m4a_uses_filename_as_title_and_program_as_subtitle(manager, tmp_path):
    import av
    from mutagen.mp4 import MP4

    path = tmp_path / "20261012_2105_テスト番組.m4a"
    _make_m4a(path)
    with av.open(str(path)) as c:
        frames_before = sum(1 for _ in c.decode(audio=0))

    # 2回書き込んでも Xtra ボックスが重複せず置き換わること
    manager._write_metadata_tags(path, "m4a", {'title': '仮の番組', 'album': 'NHK AM'})
    manager._write_metadata_tags(path, "m4a", {'title': 'あとは寝るだけの時間', 'album': 'NHK AM'})

    tags = MP4(path)
    assert tags['\xa9nam'] == ["20261012_2105_テスト番組"]
    assert tags['\xa9alb'] == ["NHK AM"]
    data = path.read_bytes()
    assert data.count(b"Xtra") == 1
    assert data.count(b"WM/SubTitle") == 1
    assert "あとは寝るだけの時間".encode("utf-16-le") in data
    assert "仮の番組".encode("utf-16-le") not in data
    # チャンクオフセットが補正され、音声がそのまま再生できること
    with av.open(str(path)) as c:
        assert sum(1 for _ in c.decode(audio=0)) == frames_before


class _AliveThread:
    def __init__(self):
        self.stopped = False

    def is_alive(self):
        return True

    def join(self, timeout=None):
        self.stopped = True


def test_recordings_of_same_station_are_tracked_one_by_one(manager):
    for recording_id, reservation_id in (("a.aac", "abc"), ("b.aac", None)):
        manager._recordings[recording_id] = {
            'thread': _AliveThread(), 'stop_event': threading.Event(), 'station': "TBS",
            'reservation_id': reservation_id, 'output_path': recording_id,
        }
    assert manager.is_recording_active("TBS", reservation_id="abc")
    assert not manager.is_recording_active("TBS", reservation_id="other")
    assert manager.is_recording_active(recording_id="b.aac")

    manager.stop_recording(recording_id="a.aac")
    assert list(manager._recordings) == ["b.aac"]
    assert manager._recordings["b.aac"]['stop_event'].is_set() is False

    manager.stop_recording("TBS")
    assert manager._recordings == {}


def test_output_path_of_running_recording_is_not_reused(manager, tmp_path):
    """録音を始めた直後でファイルがまだ無くても、同じ名前にしない"""
    path = tmp_path / "番組.aac"
    manager._recordings[str(path)] = {'thread': _AliveThread(), 'output_path': path}
    assert manager.unique_output_path(path) == tmp_path / "番組_1.aac"


def test_finished_worker_removes_only_its_own_recording(manager, tmp_path):
    other = object()
    manager._recordings["other.aac"] = {'thread': other}
    path = tmp_path / "x.aac"
    manager._recordings[str(path)] = {'thread': threading.current_thread()}
    manager._recording_worker(iter([]), threading.Event(), path, "aac", 192, None, "TBS")
    assert list(manager._recordings) == ["other.aac"]


# --- フリーワードの条件（再放送・曜日・時間帯） -----------------------------

@pytest.mark.parametrize("title, station", [
    # 民放：括弧で囲んだ印（各地域の番組表で実際に見つかった書き方）
    ("（再）町田徹のふかぼり！", "ラジオNIKKEI第1"),
    ("MELONii Talkback（再）", "ラジオ日本"),
    ("［再］青春ラジメニア (1)", "ラジオ関西"),
    ("われら学生[再]", "ぎふチャン"),
    ("ラジオ健康相談(再放送)", "wbs和歌山放送"),
    ("（再放送）青春☆工業High Schoolクリップ", "CBCラジオ"),
    ("THE MUSIC OF NOTE (REPEAT)　～パフィー生活 30周年ラジオ～", "FM COCOLO"),
    ("THE GREAT TRACKSTAR（アーカイブ）", "Kiss FM KOBE"),
    ("番組【再】", "TBSラジオ"),
    # NHK：「選」「アンコール」「アーカイブ（ス）」
    ("青春アドベンチャー　選「武揚伝」（１５）", "NHK FM（東京）"),
    ("青春アドベンチャー選「あたふたオペラ　からふる物語」（１）", "NHK FM（東京）"),
    ("マイ・フェイバリット・アルバム選「小鳥と蜂とモンキーズ」", "NHK FM（東京）"),
    ("ＦＭシアター　選　「時をわたる聲」", "NHK FM（東京）"),
    ("歌謡スクランブル　選　▽太田裕美作品集", "NHK FM（東京）"),
    ("大竹しのぶの“スピーカーズコーナー”選　ミュージックタイムマシーン傑作選２", "NHK AM（東京）"),
    ("ラジオ深夜便▽人生のみちしるべアンコール", "NHK AM（大阪）"),
    ("ラジオ深夜便▽深夜便アーカイブス", "NHK AM（大阪）"),
    ("滝藤賢一　正解のない世界のこだわりさん　アーカイブ　ゲスト）小野伸二", "NHK AM（大阪）"),
])
def test_is_rerun_title_detects_rerun_marks(title, station):
    from utils.radiko_manager import is_rerun_title
    assert is_rerun_title(title, station)


@pytest.mark.parametrize("title, station", [
    ("TOKAI RADIOのポン☆コツ再生工場", "TOKAI RADIO"),
    ("恋の再燃", "TBSラジオ"),
    ("レコードアーカイブス", "ぎふチャン"),
    ("武田訓佳 SDD MESSAGE ARCHIVES", "FM大阪"),
    ("私はこう思う 選集", "ラジオ日本"),
    ("おもろい家族 総集編 Part1", "FM FUKUOKA"),
    ("J-WAVE SELECTION", "J-WAVE"),
    # 民放では括弧なしの「選」「アンコール」は見ない
    ("アンコール特集", "TBSラジオ"),
    # NHKでも「選」が言葉の一部なら再放送ではない
    ("文芸選評　俳句　兼題「兎」", "NHK AM（東京）"),
    ("ニュースで学ぶ「現代英語」　ブラジル大統領選　現職ルラ氏が勝利", "NHK FM（東京）"),
    ("ラジオ深夜便▽話芸１００選", "NHK AM（東京）"),
    ("ふんわり　なっちゃんが選ぶ名曲特集！　１０時台", "NHK AM（東京）"),
    ("マイ・フェイバリット・アルバム", "NHK FM（東京）"),
])
def test_is_rerun_title_ignores_non_rerun_titles(title, station):
    from utils.radiko_manager import is_rerun_title
    assert not is_rerun_title(title, station)


def _cond_program(date_iso="2026-12-07", start="22:00", title="番組"):
    return {"date_iso": date_iso, "start": start, "end": "23:00", "title": title}


@pytest.mark.parametrize("time_from, time_to, start, excluded", [
    ("05:00", "24:00", "05:00", False),
    ("05:00", "24:00", "23:59", False),
    ("05:00", "24:00", "01:00", True),
    ("22:00", "03:00", "22:00", False),
    ("22:00", "03:00", "02:59", False),
    ("22:00", "03:00", "03:00", True),
    ("22:00", "03:00", "12:00", True),
])
def test_freeword_time_range_includes_start_and_wraps_midnight(time_from, time_to, start, excluded):
    from utils.radiko_manager import freeword_exclusion_reason
    fw = {"time_from": time_from, "time_to": time_to}
    reason = freeword_exclusion_reason(fw, "TBSラジオ", _cond_program(start=start))
    assert reason == ("時間帯" if excluded else None)


def test_freeword_weekday_uses_radiko_broadcast_day():
    """深夜1時の番組は前の日の放送日（date_iso）の曜日で判定する"""
    from utils.radiko_manager import freeword_exclusion_reason
    fw = {"weekdays": [0]}  # 月曜だけ
    monday_late_night = _cond_program(date_iso="2026-12-07", start="01:00")  # 実際は火曜1時
    tuesday = _cond_program(date_iso="2026-12-08", start="22:00")
    assert freeword_exclusion_reason(fw, "TBSラジオ", monday_late_night) is None
    assert freeword_exclusion_reason(fw, "TBSラジオ", tuesday) == "曜日"


def test_freeword_without_conditions_excludes_nothing():
    """以前の版で登録したキーワード（条件の項目が無い）は今までどおり何も除かない"""
    from utils.radiko_manager import describe_freeword_conditions, freeword_exclusion_reason
    fw = {"keyword": "x", "stations": ["NHK FM（東京）"]}
    assert freeword_exclusion_reason(fw, "NHK FM（東京）", _cond_program(title="ＦＭシアター　選")) is None
    assert describe_freeword_conditions(fw) == ""


def test_describe_freeword_conditions():
    from utils.radiko_manager import describe_freeword_conditions
    fw = {"exclude_rerun": True, "weekdays": [0, 1, 2, 3, 4], "time_from": "22:00", "time_to": "03:00"}
    assert describe_freeword_conditions(fw) == "再放送除外・月〜金・22:00〜03:00"
    assert describe_freeword_conditions({"weekdays": [5, 6]}) == "土日"
    assert describe_freeword_conditions({"weekdays": [0, 2]}) == "月水"


@pytest.mark.parametrize("words, excluded", [
    ("", False),
    ("落語", True),                # 番組名
    ("ゲスト", True),              # 概要
    ("YAMADA", True),              # 出演者（大文字小文字を区別しない）
    ("漫才　yamada", True),        # 空白区切りはどれか1つ（全角の空白でも区切る）
    ("漫才 講談", False),
])
def test_freeword_exclude_words(words, excluded):
    from utils.radiko_manager import describe_freeword_conditions, freeword_exclusion_reason
    fw = {"exclude_words": words}
    program = {**_cond_program(title="日曜落語"), "desc": "ゲストを迎えて", "pfm": "Yamada"}
    assert freeword_exclusion_reason(fw, "TBSラジオ", program) == ("除外ワード" if excluded else None)
    assert describe_freeword_conditions(fw) == (f"除外：{' '.join(words.split())}" if words else "")


def test_scan_freewords_skips_reruns_and_removes_pending_rerun_reservation(manager):
    """「再放送は録音しない」を後から付けると、まだ録っていない再放送の予約は消える"""
    freeword = _fw_setup(manager, keyword="青春アドベンチャー")
    day = _fw_date()
    programs = [
        _fw_program(day, "06:00", "07:00", "別の番組"),
        _fw_program(day, "21:30", "21:45", "青春アドベンチャー「新作」（１）"),
        _fw_program(day, "23:00", "23:15", "青春アドベンチャー　選「武揚伝」（１５）"),
    ]
    manager.scan_freewords_for_station(_FW_STATION, programs)
    assert sorted(r["start"] for r in _fw_reservations(manager)) == ["21:30", "23:00"]

    manager.update_freeword(freeword["id"], {"exclude_rerun": True})
    manager.scan_freewords_for_station(_FW_STATION, programs)
    assert [r["start"] for r in _fw_reservations(manager)] == ["21:30"]


def test_scan_freewords_respects_weekdays_and_time_range(manager):
    freeword = _fw_setup(manager)
    manager.update_freeword(freeword["id"], {"time_from": "22:00", "time_to": "24:00"})
    day = _fw_date()
    weekday = datetime.strptime(day, "%Y-%m-%d").weekday()
    programs = [
        _fw_program(day, "18:00", "18:50", "マイ・フェイバリット・アルバム"),
        _fw_program(day, "22:30", "23:20", "マイ・フェイバリット・アルバム"),
    ]
    manager.scan_freewords_for_station(_FW_STATION, programs)
    assert [r["start"] for r in _fw_reservations(manager)] == ["22:30"]

    manager.update_freeword(freeword["id"], {"weekdays": [(weekday + 1) % 7]})
    manager.scan_freewords_for_station(_FW_STATION, programs)
    assert _fw_reservations(manager) == []


# --- get_image ---------------------------------------------------------------

class _ImageResponse:
    def __init__(self, chunks, status_code=200):
        self.chunks, self.status_code = chunks, status_code

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def iter_content(self, size):
        yield from self.chunks


def test_get_image_downloads_and_caches(manager, monkeypatch):
    monkeypatch.setattr(requests, "get", lambda url, **kwargs: _ImageResponse([b"ab", b"c"]))
    url = "https://example.invalid/a.png"
    assert manager.get_image(url) == b"abc"
    monkeypatch.setattr(requests, "get", lambda *a, **k: pytest.fail("キャッシュを使うはず"))
    assert manager.get_image(url) == b"abc"


@pytest.mark.parametrize("url", ["http://example.invalid/a.png", "file:///C:/a.png", "C:/a.png", "https:///a.png"])
def test_get_image_refuses_other_than_https(manager, monkeypatch, url):
    monkeypatch.setattr(requests, "get", lambda *a, **k: pytest.fail("取得しないはず"))
    assert manager.get_image(url) is None


def test_get_image_stops_when_too_large(manager, monkeypatch):
    def endless():
        while True:
            yield b"x" * 1024
    monkeypatch.setattr(manager, "IMAGE_MAX_BYTES", 10 * 1024)
    monkeypatch.setattr(requests, "get", lambda url, **kwargs: _ImageResponse(endless()))
    assert manager.get_image("https://example.invalid/big.png") is None
    assert not manager.image_cache_dir.exists()


def test_image_cache_extension_is_limited_to_images(manager):
    assert manager._image_cache_path("https://x/a.PNG?v=1").suffix == ".PNG"
    assert manager._image_cache_path("https://x/a.exe").suffix == ".jpg"


def test_broken_saved_reservation_does_not_stop_the_others(manager):
    now = datetime.now()
    good = {'id': 'ok', 'station': 'TBS', 'repeat': 'once', 'date_iso': now.strftime("%Y-%m-%d"),
            'start': now.strftime("%H:%M"), 'end': (now + timedelta(hours=1)).strftime("%H:%M")}
    manager.replace_reservations([{**good, 'id': 'a', 'start': 5}, {**good, 'id': 'b', 'date_iso': 5}, good])
    assert [r[0]['id'] for r in manager.get_due_reservations()] == ['ok']
