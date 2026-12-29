"""NHK聴き逃し一覧の番組の集め方と、順番に取得する処理のテスト"""

import threading

from gui.active_tasks import ActiveTasksMixin
from gui.ondemand_list import OndemandListMixin
from tests.test_gui_integration import app, shared_root  # noqa: F401
from utils.radiru_manager import RadiruManager


def _corner(series, title, corner="", broadcast="FM"):
    return {"series_site_id": series, "corner_site_id": "01" if not corner else corner,
            "title": title, "corner_name": corner, "radio_broadcast": broadcast}


def test_list_programs_merges_both_sources(monkeypatch):
    manager = RadiruManager()
    monkeypatch.setattr(manager, "fetch_new_arrivals", lambda: [_corner("B", "朗読"), _corner("A", "Ｎらじ")])
    monkeypatch.setattr(manager, "fetch_series_list", lambda: [
        _corner("B", "朗読"), _corner("A", "Ｎらじ", "特集"), {"title": "IDがない"}])

    programs = manager.list_programs()

    assert [(p["title"], p["corner_name"]) for p in programs] == [
        ("Ｎらじ", ""), ("Ｎらじ", "特集"), ("朗読", "")]


def _jobs(count):
    program = _corner("A", "お話でてこい", broadcast="R1,FM")
    return [(program, {"stream_url": f"https://example.com/{i}.m3u8",
                       "program_title": f"第{i}話",
                       "aa_contents_id": "x;2026-12-29T08:40:00+09:00_2026-12-29T08:55:00+09:00"})
            for i in range(count)]


def test_downloads_run_one_at_a_time_and_skip_cancelled(app, monkeypatch):
    started = []
    monkeypatch.setattr(threading.Thread, "start", lambda self: started.append(self._args))

    assert app._enqueue_ondemand_downloads(_jobs(3)) == 3
    assert app._enqueue_ondemand_downloads(_jobs(1)) == 0  # 取得中の回は加えない
    first, second, third = app._active_downloads
    assert len(started) == 1
    assert app._format_download_status_text(app._active_downloads[second]) == "順番待ち"

    app._stop_download_by_key(second)
    app._unregister_active_download(first)
    app._on_ondemand_queue_item_done()

    assert len(started) == 2
    assert started[1][3] == third
    assert started[1][4] == "NHK AM"
    assert started[1][5] == "第2話"


def test_stop_sets_the_event_and_reports_nothing(app, monkeypatch, tmp_path):
    notices = []
    monkeypatch.setattr(app, "_notify_via_tray", lambda *args: notices.append(args))
    monkeypatch.setattr("gui.downloads.messagebox.showwarning", lambda *args: notices.append(args))
    ActiveTasksMixin._register_active_download(app, "NHK FM|radiru|x", "NHK FM", "x", "番組")
    event = app._active_downloads["NHK FM|radiru|x"]["stop_event"]

    app._stop_download_by_key("NHK FM|radiru|x")
    app._on_nhk_radiru_download_complete(
        "NHK FM|radiru|x", "NHK FM", "番組", tmp_path / "none.m4a", None, None, stopped=True)

    assert event.is_set()
    assert notices == []


def test_search_ignores_width(app):
    program = _corner("A", "Ｎらじ", "特集")
    assert OndemandListMixin._ondemand_matches(app, program, "nらじ 特")
    assert not OndemandListMixin._ondemand_matches(app, program, "朗読")


def test_button_is_enabled_only_for_nhk_stations(app):
    for station, state in (("TBS", "disabled"), ("NHK FM（福岡）", "normal"), ("NHK-FM", "normal")):
        app.schedule_station_var.set(station)
        assert str(app.ondemand_list_button.cget("state")) == state
