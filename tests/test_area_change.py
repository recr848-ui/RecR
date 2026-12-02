"""接続元のエリアが変わったとき（PCの持ち出し・VPN・テザリング・オフライン起動）の追従

radikoのエリアは接続元IPで決まる。実際に別エリアのIPを用意するのは難しいため、
auth2が返すエリアと局一覧APIを偽装して確かめる。

実機（JP13のIPで、起動時のエリアをJP40と偽装）で確認したradikoの振る舞い:
エリア外の局は、ライブ・タイムフリーともplaylist.m3u8の取得が403 Forbiddenになる。
"""
import logging

import pytest

from utils.radiko_manager import RadikoManager

AREAS = {
    "JP13": ("東京都", {"TBSラジオ": "TBS", "文化放送": "QRR", "NHK-FM": "JOAK-FM"}),
    "JP40": ("福岡県", {"RKBラジオ": "RKB", "KBCラジオ": "KBC", "NHK-FM": "JOAK-FM"}),
}


class FakeRadiko:
    """接続元のエリアを切り替えられる、偽のauth2と局一覧API"""

    def __init__(self, area_id):
        self.area_id = area_id
        self.station_list_fetches = 0
        self.fail_station_list = False

    def authenticate(self, manager):
        return self.area_id, AREAS[self.area_id][0], f"token-{self.area_id}"

    def fetch_station_mapping(self, manager, area_id):
        self.station_list_fetches += 1
        if self.fail_station_list:
            raise ConnectionError("局一覧を取得できない")
        return dict(AREAS[area_id][1])


@pytest.fixture
def radiko(monkeypatch):
    fake = FakeRadiko("JP13")
    monkeypatch.setattr(RadikoManager, "_authenticate", lambda self: fake.authenticate(self))
    monkeypatch.setattr(
        RadikoManager, "_fetch_area_station_mapping",
        lambda self, area_id: fake.fetch_station_mapping(self, area_id),
    )
    return fake


@pytest.fixture
def tokyo_manager(manager, radiko):
    """東京で起動した状態の RadikoManager（変更通知の回数を changes に数える）"""
    manager.refresh_area()
    manager.changes = []
    manager.on_area_changed = lambda: manager.changes.append(manager.area_id)
    return manager


def test_offline_startup_switches_to_real_area_on_first_auth(manager, radiko):
    """オフラインで起動して関東の局一覧のままでも、最初の認証で本来のエリアに切り替わる"""
    radiko.area_id = "JP40"
    assert manager.area_id is None
    assert manager.get_stations() == list(RadikoManager._DEFAULT_STATION_MAPPING)

    assert manager._ensure_authenticated() == "token-JP40"

    assert manager.get_area_info() == ("JP40", "福岡県")
    assert sorted(manager.get_stations()) == sorted(AREAS["JP40"][1])


def test_same_area_does_not_refetch_station_list(tokyo_manager, radiko):
    fetches = radiko.station_list_fetches

    assert tokyo_manager.refresh_area() is False
    tokyo_manager._ensure_authenticated()

    assert radiko.station_list_fetches == fetches
    assert tokyo_manager.changes == []


def test_area_change_mid_session_replaces_station_list(tokyo_manager, radiko, caplog):
    radiko.area_id = "JP40"

    with caplog.at_level(logging.WARNING):
        assert tokyo_manager._ensure_authenticated() == "token-JP40"

    assert tokyo_manager.get_area_info() == ("JP40", "福岡県")
    assert tokyo_manager.is_station_in_area("RKBラジオ")
    assert not tokyo_manager.is_station_in_area("TBSラジオ")
    assert tokyo_manager.changes == ["JP40"]
    assert "東京都（JP13）→ 福岡県（JP40）" in caplog.text


def test_station_list_fetch_failure_keeps_old_area_and_retries_next_time(tokyo_manager, radiko):
    radiko.area_id = "JP40"
    radiko.fail_station_list = True

    assert tokyo_manager.refresh_area() is False
    assert tokyo_manager.area_id == "JP13"
    assert tokyo_manager.is_station_in_area("TBSラジオ")
    assert tokyo_manager.changes == []

    radiko.fail_station_list = False
    assert tokyo_manager.refresh_area() is True
    assert tokyo_manager.area_id == "JP40"


def test_callback_error_does_not_break_authentication(tokyo_manager, radiko):
    def broken():
        raise RuntimeError("GUI側の不具合")

    tokyo_manager.on_area_changed = broken
    radiko.area_id = "JP40"

    assert tokyo_manager._ensure_authenticated() == "token-JP40"
    assert tokyo_manager.area_id == "JP40"


@pytest.fixture
def moved_to_fukuoka(tokyo_manager, radiko, monkeypatch):
    """東京で起動した後、接続元が福岡に変わった状態。配信URLの取得は呼ばれたら記録する"""
    radiko.area_id = "JP40"
    tokyo_manager.playlist_requests = []
    for name in ("_get_live_playlist_url", "_get_timefree_playlist_url"):
        monkeypatch.setattr(
            tokyo_manager, name,
            lambda station_id, name=name: tokyo_manager.playlist_requests.append((name, station_id)),
        )
    return tokyo_manager


def test_live_recording_refuses_station_outside_new_area(moved_to_fukuoka, caplog):
    with caplog.at_level(logging.WARNING):
        assert moved_to_fukuoka.start_recording("TBSラジオ", 1) == (False, None)

    # 403になると分かっている配信URLには取りに行かない
    assert moved_to_fukuoka.playlist_requests == []
    assert "TBSラジオ は現在のエリア（福岡県）では聴けません" in caplog.text
    assert not moved_to_fukuoka.is_recording_active("TBSラジオ")


def test_timefree_download_refuses_station_outside_new_area(moved_to_fukuoka, caplog):
    with caplog.at_level(logging.WARNING):
        result = moved_to_fukuoka.start_timefree_download("TBSラジオ", "20261119100000", "20261119110000")

    assert result == (False, None)
    assert moved_to_fukuoka.playlist_requests == []
    assert "TBSラジオ は現在のエリア（福岡県）では聴けません" in caplog.text


def test_live_playback_refuses_station_outside_new_area(moved_to_fukuoka):
    assert moved_to_fukuoka.play_live("TBSラジオ") is False
    assert moved_to_fukuoka.playlist_requests == []
