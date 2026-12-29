"""インポートする設定ファイルの検査

設定ファイルは他の人から受け取ったものや、手で書き換えたものかもしれない。中身を
確かめずに保存すると、壊れた予約が1件あるだけで予約の確認処理が毎回例外で止まり、
正常な予約まで録音されなくなる。そのため、使える項目だけを取り出してから保存する。
"""

import re
import uuid
from datetime import datetime
from pathlib import PureWindowsPath

from utils import nhk_live


def _is_text(value):
    return isinstance(value, str)


def _is_bool(value):
    return isinstance(value, bool)


def _is_int(low, high):
    # bool は int の一種なので除く
    return lambda v: isinstance(v, int) and not isinstance(v, bool) and low <= v <= high


def _is_one_of(*choices):
    return lambda v: isinstance(v, str) and v in choices


def _is_datetime(fmt):
    def check(value):
        if not isinstance(value, str):
            return False
        try:
            datetime.strptime(value, fmt)
        except ValueError:
            return False
        return True
    return check


def _optional(check):
    return lambda v: v is None or check(v)


_is_time = _is_datetime("%H:%M")
_is_date = _is_datetime("%Y-%m-%d")
_is_weekday = _is_int(0, 6)


def _is_name(value):
    return isinstance(value, str) and bool(value.strip())


def _is_naive_isoformat(value):
    """タイムゾーンなしのISO形式の日時（タイムゾーン付きは現在時刻との引き算で例外になる）"""
    try:
        return datetime.fromisoformat(value).tzinfo is None
    except (TypeError, ValueError):
        return False


def _is_folder(value):
    return isinstance(value, str) and "\0" not in value and PureWindowsPath(value).is_absolute()


def _is_nhk_station_list(value):
    return isinstance(value, list) and all(_is_text(v) and v in nhk_live.all_stations() for v in value)


def _is_bitrate(value):
    return not isinstance(value, bool) and str(value) in ("48", "64", "128", "192", "256", "320")


# 取り込む設定と、その値の条件。ここに無い項目は取り込まない。設定を増やしたらここにも足す
SETTING_CHECKS = {
    'default_station': _is_text,
    'eq_mode': _is_one_of('peak', 'spectrum'),
    'ui_theme': _is_text,
    'schedule_fetch_days': _is_int(1, 13),
    'schedule_stale_threshold_days': _is_int(0, 13),
    'full_schedule_refresh_time': _is_time,
    'last_full_schedule_refresh_date': _is_text,
    'last_radiru_index_fetch': _is_naive_isoformat,
    'recording_filename_pattern': _is_one_of(
        'station_datetime', 'datetime_title', 'date_title', 'title_datetime', 'title_date'
    ),
    'recording_format': _is_one_of('aac', 'mp3', 'm4a'),
    'mp3_bitrate': _is_bitrate,
    'recording_margin_seconds': _is_int(0, 120),  # Ver1.36以前の、前後共通の値
    'recording_margin_before_seconds': _is_int(0, 120),
    'recording_margin_after_seconds': _is_int(0, 120),
    'max_concurrent_timefree_downloads': _is_int(1, 10),
    'schedule_font_size': _is_one_of('small', 'medium', 'large'),
    'output_dir': _is_folder,
    'prevent_sleep': _is_bool,
    'auto_recover_missed': _is_bool,
    'launch_at_login': _is_bool,
    'tray_hint_shown': _is_bool,
    'notice_seen_hash': _optional(_is_text),
    'last_tab': _is_text,
    'window_zoomed': _is_bool,
    'window_geometry': _is_text,
    'cm_fp_enabled': _is_bool,
    'cm_fp_time': _is_time,
    'cm_fp_window_start': _is_int(0, 48),
    'cm_fp_window_end': _is_int(0, 48),
    'cm_fp_retention_days': _is_int(1, 3650),
    'cm_fp_keep_audio': _is_bool,
    'cm_fp_last_run_date': _is_text,
    'cm_fp_run_pending': _is_bool,
    'cm_chapter_auto': _is_bool,
    'nhk_live_stations': _is_nhk_station_list,
}


def _is_recovery_state(value):
    return (
        isinstance(value, dict)
        and isinstance(value.get('occurrence', ''), str)
        and _is_int(0, 1000)(value.get('attempts', 0))
    )


# 予約・フリーワードの、省略できる項目の条件（必須の項目は _is_reservation / _is_freeword で見る）
_RESERVATION_OPTIONAL = {
    'title': _is_text,
    'enabled': _is_bool,
    'repeat': _is_one_of('once', 'weekly'),
    'weekday': _is_weekday,
    'date_iso': _is_date,
    'last_run_date': _optional(_is_text),
    'last_result': _optional(_is_text),
    'source': _optional(_is_text),
    'keyword_id': _optional(_is_text),
    'timefree_downloaded': _is_bool,
    'auto_recovery': _optional(_is_recovery_state),
    'margin_before': _optional(_is_int(0, 120)),
    'margin_after': _optional(_is_int(0, 120)),
}
_FREEWORD_OPTIONAL = {
    'enabled': _is_bool,
    'exclude_rerun': _is_bool,
    'exclude_words': _is_text,
    'weekdays': _optional(lambda v: isinstance(v, list) and all(_is_weekday(d) for d in v)),
    'time_from': _optional(_is_text),
    'time_to': _optional(_is_text),
    'margin_before': _optional(_is_int(0, 120)),
    'margin_after': _optional(_is_int(0, 120)),
}


def _optional_fields_ok(item, checks):
    return all(check(item[key]) for key, check in checks.items() if key in item)


def _is_reservation(item):
    if not (
        isinstance(item, dict)
        and _is_name(item.get('station'))
        and _is_time(item.get('start')) and _is_time(item.get('end'))
        and _optional_fields_ok(item, _RESERVATION_OPTIONAL)
    ):
        return False
    return 'weekday' in item if item.get('repeat') == 'weekly' else 'date_iso' in item


def _is_freeword(item):
    stations = item.get('stations') if isinstance(item, dict) else None
    return (
        isinstance(stations, list) and all(_is_text(s) for s in stations)
        and _is_name(item.get('keyword'))
        and _optional_fields_ok(item, _FREEWORD_OPTIONAL)
    )


def _clean_items(items, check):
    """使える項目だけの一覧にする。idが無い・重複しているものには新しいidを付ける"""
    cleaned = []
    seen = set()
    for item in items:
        if not check(item):
            continue
        item = dict(item)
        if not _is_name(item.get('id')) or item['id'] in seen:
            item['id'] = uuid.uuid4().hex
        seen.add(item['id'])
        cleaned.append(item)
    return cleaned


def clean_import(imported):
    """インポートするJSONの中身を検査し、使える項目だけを返す

    エクスポート機能で書き出した形式（settings/reservations/freeword_keywords をまとめた
    dict）と、設定だけのフラットな旧形式の両方を受け付ける。

    Returns:
        dict: 'settings'（dict）, 'reservations'・'freewords'（list。ファイルに無ければ None）,
            'skipped'（使えないため除いた項目の説明のリスト）

    Raises:
        ValueError: 設定ファイルの形になっていない
    """
    if not isinstance(imported, dict):
        raise ValueError("設定ファイルの形式が不正です。")
    is_bundled = any(key in imported for key in ("settings", "reservations", "freeword_keywords"))
    raw_settings = imported.get("settings", {}) if is_bundled else imported
    raw_reservations = imported.get("reservations") if is_bundled else None
    raw_freewords = imported.get("freeword_keywords") if is_bundled else None
    if (
        not isinstance(raw_settings, dict)
        or not isinstance(raw_reservations, (list, type(None)))
        or not isinstance(raw_freewords, (list, type(None)))
    ):
        raise ValueError("設定ファイルの形式が不正です。")

    skipped = []
    settings = {}
    for key, check in SETTING_CHECKS.items():
        if key not in raw_settings:
            continue
        if check(raw_settings[key]):
            settings[key] = raw_settings[key]
        else:
            skipped.append(f"設定「{key}」")
    if 'mp3_bitrate' in settings:
        settings['mp3_bitrate'] = str(settings['mp3_bitrate'])

    # 前後共通の値だけのファイル（Ver1.36以前）は、取り込み先の今の値より優先して前後の両方にする
    if 'recording_margin_seconds' in settings:
        for key in ('recording_margin_before_seconds', 'recording_margin_after_seconds'):
            settings.setdefault(key, settings['recording_margin_seconds'])

    result = {'settings': settings, 'reservations': None, 'freewords': None, 'skipped': skipped}
    for name, label, raw, check in (
        ('reservations', "予約", raw_reservations, _is_reservation),
        ('freewords', "フリーワード", raw_freewords, _is_freeword),
    ):
        if raw is None:
            continue
        result[name] = _clean_items(raw, check)
        if len(result[name]) < len(raw):
            skipped.append(f"{label} {len(raw) - len(result[name])}件")
    return result


def is_network_path(path):
    """ネットワーク上の場所（\\\\サーバー\\共有）か

    開くだけで相手のサーバーにWindowsの認証情報が送られることがある。
    \\\\?\\ や \\\\.\\ で始まる特殊な書き方も、同じ扱いにする。
    """
    return re.match(r"[\\/]{2}", str(path)) is not None
