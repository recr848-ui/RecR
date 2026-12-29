"""NHKの地域局（らじる★らじる）の局一覧への合流・セグメント取得・録音の振り分けのテスト"""

import threading
from datetime import datetime, timedelta, timezone

import pytest

from utils import aes_cbc, nhk_live

# NIST SP 800-38A の AES-128-CBC の1ブロック目に、PKCS7のパディングのブロックを足したもの
KEY = bytes.fromhex("2b7e151628aed2a6abf7158809cf4f3c")
IV = bytes(range(16))
PLAIN = bytes.fromhex("6bc1bee22e409f96e93d7e117393172a")
CIPHER = bytes.fromhex("7649abac8119b246cee98e9b12e9197d8964e0b149c10b7b682e6e39aaeb731c")

T0 = datetime(2026, 12, 28, 10, 0, 0, tzinfo=timezone.utc)

PLAYLIST = """#EXTM3U
#EXT-X-MEDIA-SEQUENCE:100
#EXT-X-KEY:METHOD=AES-128,URI="/key"
#EXT-X-PROGRAM-DATE-TIME:2026-12-28T10:00:00Z
#EXTINF:10.000,
a.aac
#EXTINF:10.000,
b.aac
#EXTINF:10.000,
c.aac
#EXTINF:10.000,
d.aac
"""


def test_aes_decrypt():
    assert aes_cbc.decrypt(KEY, IV, CIPHER) == PLAIN


@pytest.mark.parametrize("key, iv, data", [
    (KEY, IV, b""), (KEY, IV, CIPHER[:-1]), (KEY[:5], IV, CIPHER), (KEY, IV[:8], CIPHER),
    (bytes(16), IV, CIPHER),  # 鍵違い（パディングが壊れる）
])
def test_aes_decrypt_rejects_bad_input(key, iv, data):
    with pytest.raises(ValueError):
        aes_cbc.decrypt(key, iv, data)


def test_parse_media_playlist():
    segments = nhk_live.parse_media_playlist(PLAYLIST, "https://example.invalid/live/audio/media.m3u8")

    assert [s['start'] for s in segments] == [T0 + timedelta(seconds=10 * i) for i in range(4)]
    assert segments[0]['url'] == "https://example.invalid/live/audio/a.aac"
    assert segments[0]['key_url'] == "https://example.invalid/key"
    assert [s['iv'] for s in segments[:2]] == [(100).to_bytes(16, "big"), (101).to_bytes(16, "big")]


def test_strip_id3():
    tag = b"ID3\x04\x00\x00\x00\x00\x00\x05abcde"
    assert nhk_live.strip_id3(tag + tag + b"\xff\xf1data") == b"\xff\xf1data"
    assert nhk_live.strip_id3(b"\xff\xf1data") == b"\xff\xf1data"


class _Response:
    def __init__(self, url, text="", content=b"", status_code=200):
        self.url, self.text, self.content, self.status_code = url, text, content, status_code

    def raise_for_status(self):
        assert self.status_code < 400


class _Session:
    """暗号化していない配信を返す偽のセッション"""

    def __init__(self):
        self.headers = {}

    def get(self, url, **kwargs):
        if url.endswith("master.m3u8"):
            return _Response(url, text="#EXTM3U\nmedia.m3u8\n")
        if url.endswith("media.m3u8"):
            return _Response(url, text="\n".join(
                line for line in PLAYLIST.splitlines() if not line.startswith("#EXT-X-KEY")))
        return _Response(url, content=url.rsplit("/", 1)[1].encode())


@pytest.fixture
def fake_stream(monkeypatch):
    monkeypatch.setattr(nhk_live, "get_stream_url", lambda station_id: "https://example.invalid/master.m3u8")
    monkeypatch.setattr("utils.radiko_manager.nhk.requests.Session", _Session)


@pytest.mark.parametrize("start, end, expected", [
    (0, 40, [b"a.aac", b"b.aac", b"c.aac", b"d.aac"]),
    (15, 25, [b"b.aac", b"c.aac"]),
    (10, 20, [b"b.aac"]),
])
def test_iter_nhk_live_segments_uses_stream_time(manager, fake_stream, start, end, expected):
    segments = manager._iter_nhk_live_segments(
        "radiru:400:r3", threading.Event(),
        start_at=T0 + timedelta(seconds=start), end_at=T0 + timedelta(seconds=end),
    )
    assert list(segments) == expected


def test_iter_nhk_live_segments_raises_when_stream_stops(manager, fake_stream, monkeypatch):
    monkeypatch.setattr(manager, "NHK_LIVE_STALL_SECONDS", -1)
    segments = manager._iter_nhk_live_segments(
        "radiru:400:r3", threading.Event(), start_at=T0, end_at=T0 + timedelta(hours=1))

    with pytest.raises(RuntimeError):
        list(segments)


def test_stations_include_nhk_only_when_wanted(manager):
    manager.station_mapping = {"NHK AM（福岡）": "JOLK", "NHK FM（東京）": "JOAK-FM"}
    assert manager.get_stations() == ["NHK AM（福岡）", "NHK FM（東京）"]

    manager.save_settings({manager.NHK_STATIONS_SETTING: ["NHK FM（福岡）", "NHK AM（福岡）", "不明な局"]})
    manager.add_reservation({'station': "NHK AM（大阪）", 'start': "10:00", 'end': "11:00", 'enabled': True})
    manager.add_freeword({'keyword': "x", 'stations': ["NHK FM（札幌）"], 'enabled': True})

    # radiko にある局は重ねない
    assert manager.get_stations() == [
        "NHK AM（福岡）", "NHK FM（東京）", "NHK FM（札幌）", "NHK AM（大阪）", "NHK FM（福岡）"]


def test_nhk_station_prefers_radiko_and_falls_back(manager):
    manager.station_mapping = {"NHK AM（福岡）": "JOLK"}
    assert manager.get_station_id("NHK AM（福岡）") == "JOLK"

    manager.station_mapping = {"NHK AM（東京）": "JOAK"}  # 東京へ移動した
    assert manager.get_station_id("NHK AM（福岡）") == "radiru:400:r1"
    assert manager.is_station_in_area("NHK AM（福岡）")
    assert not manager.is_station_in_area("RKBラジオ")


def test_start_recording_nhk_uses_stream_time_without_radiko_auth(manager, monkeypatch):
    calls = {}
    done = threading.Event()

    def segments(station_id, stop_event, start_at, end_at=None):
        calls.update(station_id=station_id, start_at=start_at, end_at=end_at)
        return iter([])

    monkeypatch.setattr(manager, "_iter_nhk_live_segments", segments)
    monkeypatch.setattr(manager, "_ensure_authenticated", lambda: pytest.fail("radikoの認証は不要"))
    scheduled = datetime.now() - timedelta(seconds=30)

    started, _ = manager.start_recording(
        "NHK FM（福岡）", 10, start_at=scheduled, on_complete=lambda *args: done.set())

    assert started and done.wait(5)
    assert calls['station_id'] == "radiru:400:r3"
    assert calls['start_at'] == scheduled.astimezone(timezone.utc)
    remaining = (calls['end_at'] - datetime.now(timezone.utc)).total_seconds()
    assert 590 < remaining <= 600


def test_schedule_for_nhk_station_stops_at_available_days(manager, monkeypatch):
    requested = []

    def fetch(station_id, target_date, cancel_event=None):
        requested.append((station_id, target_date.date()))
        return []

    monkeypatch.setattr(nhk_live, "fetch_day_programs", fetch)
    manager.get_program_schedule("NHK FM（福岡）", days=10)

    assert {station_id for station_id, _ in requested} == {"radiru:400:r3"}
    assert max(day for _, day in requested) == datetime.now().date() + timedelta(days=7)
