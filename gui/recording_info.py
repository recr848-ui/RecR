"""録音ファイル一覧に出す「放送日時・局・番組名」を、録音時に書き込んだタグとファイル名から読み取る

放送日時はファイル名の日時を優先し、無ければタグの日付、それも無ければ更新日時を出す。
番組名はタグから読み、無いファイルはファイル名を出す（一覧の表示だけに使う）。
"""

import logging
import re
import struct
from datetime import datetime

logger = logging.getLogger(__name__)

# 録音ファイル名に入る日時（{date}_{time_full} または {date}_{time_short}）
_FILENAME_DATETIME = re.compile(r"(?<!\d)(\d{8})_(\d{6}|\d{4})(?!\d)")
_FILENAME_DATE = re.compile(r"(?<!\d)(\d{8})(?!\d)")


def _datetime_from_filename(stem):
    match = _FILENAME_DATETIME.search(stem)
    if match:
        date, time = match.groups()
        try:
            return datetime.strptime(date + time[:4], "%Y%m%d%H%M"), True
        except ValueError:
            pass
    match = _FILENAME_DATE.search(stem)
    if match:
        try:
            return datetime.strptime(match.group(1), "%Y%m%d"), False
        except ValueError:
            pass
    return None, False


def _read_mp4_subtitle(path):
    """m4a の moov/udta/Xtra に書いた "WM/SubTitle"（番組名）を読む"""
    from mutagen.mp4 import Atoms

    with open(path, "rb") as f:
        atoms = Atoms(f)
        try:
            udta = atoms.path(b"moov", b"udta")[-1]
        except KeyError:
            return None
        xtra = next((c for c in udta.children or [] if c.name == b"Xtra"), None)
        if xtra is None:
            return None
        f.seek(xtra.offset + 8)
        data = f.read(xtra.length - 8)
    pos = 0
    while pos + 8 <= len(data):
        entry_size, name_len = struct.unpack(">II", data[pos:pos + 8])
        name = data[pos + 8:pos + 8 + name_len]
        if name == b"WM/SubTitle":
            value_start = pos + 8 + name_len + 4
            value_size, _ = struct.unpack(">IH", data[value_start:value_start + 6])
            raw = data[value_start + 6:value_start + value_size]
            return raw.decode("utf-16-le").rstrip("\x00") or None
        if entry_size <= 0:
            break
        pos += entry_size
    return None


def _read_tags(path):
    """(局名, 番組名, 放送日 "YYYY-MM-DD") をタグから読む。無いものは None"""
    suffix = path.suffix.lower()
    if suffix == ".m4a":
        from mutagen.mp4 import MP4

        tags = MP4(path).tags or {}
        station = (tags.get("\xa9alb") or [None])[0]
        date = (tags.get("\xa9day") or [None])[0]
        return station, _read_mp4_subtitle(path), date
    if suffix in (".mp3", ".aac"):
        from mutagen.id3 import ID3, ID3NoHeaderError

        try:
            tags = ID3(path)
        except ID3NoHeaderError:
            return None, None, None

        def text(frame_id):
            frame = tags.get(frame_id)
            return str(frame.text[0]) if frame and frame.text else None

        return text("TALB"), text("TIT3"), text("TDRC")
    return None, None, None


def read_recording_info(path, stat=None):
    """一覧の1行分: {'datetime', 'has_time', 'station', 'title', 'tagged'}"""
    stat = stat or path.stat()
    try:
        station, title, date = _read_tags(path)
    except Exception:
        logger.debug(f"タグを読めませんでした: {path.name}", exc_info=True)
        station = title = date = None

    when, has_time = _datetime_from_filename(path.stem)
    if when is None and date:
        try:
            when, has_time = datetime.strptime(str(date)[:10], "%Y-%m-%d"), False
        except ValueError:
            when = None
    tagged = bool(station or title)
    if when is None:
        # ファイル名にもタグにも日時が無いときだけ、更新日時を出す
        when, has_time = datetime.fromtimestamp(stat.st_mtime), True
    return {
        'datetime': when,
        'has_time': has_time,
        'station': station or "",
        'title': title or (path.stem if tagged else path.name),
        'tagged': tagged,
    }
