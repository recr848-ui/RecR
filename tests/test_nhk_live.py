"""らじる★らじるの地域別ライブ（局一覧・配信URL・番組表）のテスト"""

from datetime import date

import pytest
import requests

from utils import nhk_live

CONFIG_XML = """<?xml version="1.0" encoding="UTF-8"?>
<radiru_config>
  <stream_url>
    <data>
      <areajp>福岡</areajp><areakey>400</areakey>
      <r1hls><![CDATA[https://example.invalid/am.m3u8]]></r1hls>
      <r2hls><![CDATA[https://example.invalid/r2.m3u8]]></r2hls>
      <fmhls><![CDATA[file:///etc/passwd]]></fmhls>
    </data>
  </stream_url>
</radiru_config>
""".encode("utf-8")


def _event(start, end, **extra):
    return {"name": "番組", "startDate": start, "endDate": end, **extra}


class _Response:
    def __init__(self, status_code=200, payload=None, content=b""):
        self.status_code = status_code
        self.content = content
        self._payload = payload

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


def test_all_stations_are_named_like_radiko():
    stations = nhk_live.all_stations()

    assert len(stations) == 16
    assert stations["NHK FM（福岡）"] == "radiru:400:r3"
    assert stations["NHK AM（札幌）"] == "radiru:010:r1"
    assert all(nhk_live.is_station_id(station_id) for station_id in stations.values())
    assert not nhk_live.is_station_id("JOAK-FM")
    assert not nhk_live.is_station_id(None)


def test_parse_stream_urls_keeps_only_https():
    assert nhk_live.parse_stream_urls(CONFIG_XML) == {
        "radiru:400:r1": "https://example.invalid/am.m3u8",
    }


def test_get_stream_url_falls_back_to_last_value(monkeypatch):
    monkeypatch.setattr(nhk_live, "_stream_urls", {})
    monkeypatch.setattr(nhk_live.requests, "get", lambda *a, **k: _Response(content=CONFIG_XML))
    assert nhk_live.get_stream_url("radiru:400:r1") == "https://example.invalid/am.m3u8"

    def offline(*args, **kwargs):
        raise requests.ConnectionError()

    monkeypatch.setattr(nhk_live.requests, "get", offline)
    assert nhk_live.get_stream_url("radiru:400:r1") == "https://example.invalid/am.m3u8"
    assert nhk_live.get_stream_url("radiru:400:r3") is None


def test_parse_programs_converts_to_radiko_format():
    data = {"r3": {"publication": [
        _event(
            "2026-12-28T23:00:03+09:00", "2026-12-28T23:59:59+09:00",
            description="", detailedDescription={"epg200": "くわしい説明", "epg80": "短い説明"},
            misc={"actList": [{"name": "甲"}, {"name": "乙"}, {"name": "甲"}]},
            about={"partOfSeries": {"logo": {"medium": {"url": "https://example.invalid/a.png"}}}},
        ),
        _event("2026-12-29T01:00:00+09:00", "2026-12-29T02:00:00+09:00"),
        {"name": "時刻なし"},
    ]}}

    first, second = nhk_live.parse_programs(data, "r3", date(2026, 12, 28))

    assert first == {
        'date': "12/28(月)", 'date_iso': "2026-12-28", 'start': "23:00", 'end': "00:00",
        'title': "番組", 'desc': "くわしい説明", 'info': "", 'pfm': "甲、乙",
        'img': "https://example.invalid/a.png",
    }
    # 0〜4時台も、問い合わせた放送日のまま
    assert (second['date_iso'], second['start'], second['desc'], second['img']) == (
        "2026-12-28", "01:00", "", "")


@pytest.mark.parametrize("data", [{}, {"r1": {}}, {"r1": {"publication": None}}])
def test_parse_programs_empty(data):
    assert nhk_live.parse_programs(data, "r1", date(2026, 12, 28)) == []


def test_fetch_day_programs(monkeypatch):
    requested = []

    def get(url, **kwargs):
        requested.append(url)
        return _Response(payload={"r1": {"publication": [
            _event("2026-12-28T05:00:00+09:00", "2026-12-28T06:00:00+09:00")
        ]}})

    monkeypatch.setattr(nhk_live.requests, "get", get)
    programs = nhk_live.fetch_day_programs("radiru:400:r1", date(2026, 12, 28))

    assert [p['start'] for p in programs] == ["05:00"]
    assert requested == ["https://api.nhk.jp/r8/pg/date/r1/400/2026-12-28.json"]


def test_fetch_day_programs_out_of_range(monkeypatch):
    monkeypatch.setattr(nhk_live.requests, "get", lambda *a, **k: _Response(status_code=400))

    assert nhk_live.fetch_day_programs("radiru:400:r1", date(2027, 2, 1)) == []
