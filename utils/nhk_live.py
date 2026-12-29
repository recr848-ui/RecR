"""らじる★らじるの地域別ライブ配信の局一覧・配信URL・番組表

radiko の NHK は、AM が接続元エリアの拠点局、FM はどのエリアでも東京だけなので、
それ以外の地域の放送はらじる★らじるの配信を使う。ここで使う設定ファイルと番組表APIは
らじる★らじる自身が使っているもので、外部向けに仕様が公開されたものではないため、
予告なく変わる可能性がある。

局名は radiko と同じ形式（「NHK FM（福岡）」）にそろえ、同じ局を同じ名前で扱えるようにする。
"""

import logging
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin
from xml.etree import ElementTree as ET

import requests

from utils.safe_url import is_https_url

logger = logging.getLogger(__name__)

CONFIG_URL = "https://www.nhk.or.jp/radio/config/config_web.xml"
PROGRAM_DAY_URL = "https://api.nhk.jp/r8/pg/date/{service}/{area_key}/{date}.json"

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Firefox/96.0",
}

# (地域名, 番組表APIの地域コード)。並びは局一覧に出す順
AREAS = (
    ("札幌", "010"),
    ("仙台", "040"),
    ("東京", "130"),
    ("名古屋", "230"),
    ("大阪", "270"),
    ("広島", "340"),
    ("松山", "380"),
    ("福岡", "400"),
)
# (局名に入れる呼び方, 番組表APIのサービス名, 設定ファイルの配信URLの要素名)
_SERVICES = (("AM", "r1", "r1hls"), ("FM", "r3", "fmhls"))

# 番組表APIで取れる範囲（今日から何日先まで）。これより先は 400 になる
PROGRAM_DAYS_AHEAD = 7

_STATION_ID_PREFIX = "radiru:"
_WEEKDAY_JA = "月火水木金土日"
_JST = timezone(timedelta(hours=9))


def station_name(area_name, service_label):
    return f"NHK {service_label}（{area_name}）"


def all_stations():
    """らじるで扱える全局を {局名: 局ID} で返す（通信しない）

    局IDは "radiru:地域コード:サービス名"。radiko の局IDとは is_station_id で区別する。
    """
    return {
        station_name(area_name, label): f"{_STATION_ID_PREFIX}{area_key}:{service}"
        for area_name, area_key in AREAS
        for label, service, _ in _SERVICES
    }


def is_station_id(station_id):
    return bool(station_id) and station_id.startswith(_STATION_ID_PREFIX)


def _split_station_id(station_id):
    """局IDを (地域コード, サービス名) に分ける"""
    area_key, service = station_id[len(_STATION_ID_PREFIX):].split(":")
    return area_key, service


def parse_stream_urls(xml_bytes):
    """設定ファイル（config_web.xml）から {局ID: ライブ配信のURL} を取り出す"""
    root = ET.fromstring(xml_bytes)
    urls = {}
    for data in root.findall("./stream_url/data"):
        area_key = (data.findtext("areakey") or "").strip()
        for _, service, element in _SERVICES:
            url = (data.findtext(element) or "").strip()
            if area_key and is_https_url(url):
                urls[f"{_STATION_ID_PREFIX}{area_key}:{service}"] = url
    return urls


# 最後に取得できた配信URL。設定ファイルを取れないときはこれを使う
_stream_urls = {}


def get_stream_url(station_id):
    """局のライブ配信（マスタープレイリスト）のURLを返す

    配信先は変わることがあるため毎回設定ファイルを読み直し、読めなければ前回の値を使う。

    Returns:
        str または None: 分からない場合は None
    """
    global _stream_urls
    try:
        response = requests.get(CONFIG_URL, headers=_HEADERS, timeout=10)
        response.raise_for_status()
        urls = parse_stream_urls(response.content)
        if urls:
            _stream_urls = urls
        else:
            logger.warning("らじるの設定ファイルに配信URLが見つかりません")
    except (requests.RequestException, ET.ParseError):
        logger.warning("らじるの設定ファイルを取得できませんでした", exc_info=True)
    return _stream_urls.get(station_id)


def parse_media_playlist(text, base_url):
    """ライブ配信のメディアプレイリストを、セグメントごとの辞書のリストにする

    配信の時刻（#EXT-X-PROGRAM-DATE-TIME）は一覧の先頭にしか付かないため、
    以降はセグメントの長さを足して求める。

    Returns:
        list: [{'url', 'key_url'（暗号化なしなら None）, 'iv', 'start'（UTCのdatetime）,
                'duration'（秒）}, ...]。時刻が分からないセグメントは含めない
    """
    sequence = 0
    key_url = iv = start = duration = None
    segments = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("#EXT-X-MEDIA-SEQUENCE:"):
            sequence = int(line.split(":", 1)[1])
        elif line.startswith("#EXT-X-KEY:"):
            uri = re.search(r'URI="([^"]+)"', line)
            key_url = urljoin(base_url, uri.group(1)) if uri else None
            explicit_iv = re.search(r"IV=0[xX]([0-9a-fA-F]{32})", line)
            iv = bytes.fromhex(explicit_iv.group(1)) if explicit_iv else None
        elif line.startswith("#EXT-X-PROGRAM-DATE-TIME:"):
            value = line.split(":", 1)[1].replace("Z", "+00:00")
            start = datetime.fromisoformat(value).astimezone(timezone.utc)
        elif line.startswith("#EXTINF:"):
            duration = float(line.split(":", 1)[1].split(",")[0])
        elif line and not line.startswith("#"):
            if start is not None and duration is not None:
                segments.append({
                    'url': urljoin(base_url, line),
                    'key_url': key_url,
                    # IVの指定が無ければ、セグメントの連番をIVにする（HLSの規定）
                    'iv': iv or sequence.to_bytes(16, "big"),
                    'start': start,
                    'duration': duration,
                })
                start += timedelta(seconds=duration)
            sequence += 1
            duration = None
    return segments


def strip_id3(data):
    """セグメント先頭のID3タグ（配信の時刻情報）を取り除き、AAC(ADTS)だけにする"""
    offset = 0
    while data[offset:offset + 3] == b"ID3" and len(data) >= offset + 10:
        size = data[offset + 6:offset + 10]
        offset += 10 + ((size[0] << 21) | (size[1] << 14) | (size[2] << 7) | size[3])
    return data[offset:]


def _to_minute(value):
    """番組表APIの日時を、分に丸めた日本時間の datetime（タイムゾーンなし）にする

    開始・終了には「05:00:03」のような数秒の端数が付くことがある。
    """
    dt = datetime.fromisoformat(value)
    if dt.tzinfo:
        dt = dt.astimezone(_JST).replace(tzinfo=None)
    return (dt + timedelta(seconds=30)).replace(second=0, microsecond=0)


def _program_image(event):
    logo = ((event.get("about") or {}).get("partOfSeries") or {}).get("logo") or {}
    for size in ("medium", "main"):
        url = (logo.get(size) or {}).get("url")
        if url:
            return url
    return ""


def parse_programs(data, service, target_date):
    """番組表APIの応答を、radiko の番組表と同じ形式の辞書のリストにする

    target_date は問い合わせた放送日（朝5時区切り）。0〜4時台の番組の date_iso も
    この日になる（radiko と同じ扱い）。
    """
    date_label = f"{target_date.month}/{target_date.day}({_WEEKDAY_JA[target_date.weekday()]})"
    date_iso = target_date.strftime("%Y-%m-%d")
    programs = []
    for event in (data.get(service) or {}).get("publication") or []:
        try:
            start = _to_minute(event["startDate"])
            end = _to_minute(event["endDate"])
        except (KeyError, TypeError, ValueError):
            continue
        detail = event.get("detailedDescription") or {}
        performers = [
            act["name"] for act in (event.get("misc") or {}).get("actList") or []
            if act.get("name")
        ]
        programs.append({
            'date': date_label,
            'date_iso': date_iso,
            'start': start.strftime("%H:%M"),
            'end': end.strftime("%H:%M"),
            'title': event.get("name") or "不明な番組",
            'desc': event.get("description") or detail.get("epg200") or detail.get("epg80") or "",
            'info': "",
            'pfm': "、".join(dict.fromkeys(performers)),
            'img': _program_image(event),
        })
    return programs


def fetch_day_programs(station_id, target_date, cancel_event=None):
    """指定局・指定放送日（date または datetime）の番組表を取得する

    Returns:
        list: 取得できなかった場合・提供範囲外の日の場合は空リスト
    """
    if cancel_event is not None and cancel_event.is_set():
        return []

    area_key, service = _split_station_id(station_id)
    url = PROGRAM_DAY_URL.format(
        service=service, area_key=area_key, date=target_date.strftime("%Y-%m-%d")
    )
    try:
        for attempt in range(2):
            try:
                response = requests.get(url, headers=_HEADERS, timeout=10)
                break
            except requests.RequestException:
                if attempt == 1:
                    raise
        if response.status_code != 200:
            logger.warning(f"NHKの番組表を取得できませんでした（status={response.status_code}）: {url}")
            return []
        return parse_programs(response.json(), service, target_date)
    except Exception:
        logger.exception(f"Error fetching NHK schedule: {url}")
        return []
