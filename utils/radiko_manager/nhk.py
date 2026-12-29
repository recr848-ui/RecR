"""NHKの地域放送（らじる★らじるのライブ配信）の局の扱いとセグメント取得

radiko の局一覧（station_mapping）にあるNHK局は radiko を使い、無いNHK局だけを
らじる★らじるから取得する。局名は radiko と同じ形式なので、PCを移動して radiko で
聴けなくなった局は、同じ名前のまま自動でらじる★らじるに切り替わる。
"""

import logging
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin

import requests

from utils import aes_cbc, nhk_live

logger = logging.getLogger(__name__)


class NhkLiveMixin:
    # 局一覧に追加する らじる★らじる の局名の一覧を保存する設定のキー
    NHK_STATIONS_SETTING = 'nhk_live_stations'
    # ライブ配信の一覧（セグメントは約10秒）を読み直す間隔（秒）
    NHK_LIVE_POLL_SECONDS = 5
    # この秒数のあいだ新しい音声を取得できなければ、中断とみなす
    NHK_LIVE_STALL_SECONDS = 120
    # ライブ再生を始める位置（現在より何秒前の音声からか）。配信は十数秒遅れて届くため、
    # その分より前から始めて、再生開始前にためる音声を確保する
    NHK_PLAYBACK_BACK_SECONDS = 40

    def get_station_id(self, station):
        """局の局ID（radiko に無いNHK局は らじる★らじる の局ID）。知らない局は None"""
        return self.station_mapping.get(station) or nhk_live.all_stations().get(station)

    def _extra_nhk_stations(self):
        """radiko の局一覧に無いが、局一覧に出すNHK局

        設定で追加した局に加え、有効な予約・フリーワードが使っている局も含める
        （PCを移動して radiko で聴けなくなっても、番組表の更新と自動予約を続けるため）。
        """
        wanted = set(self.load_settings().get(self.NHK_STATIONS_SETTING) or [])
        wanted.update(
            res.get('station') for res in self.load_reservations() if res.get('enabled', True)
        )
        for freeword in self.load_freewords():
            if freeword.get('enabled', True):
                wanted.update(freeword.get('stations') or [])
        return [
            name for name in nhk_live.all_stations()
            if name in wanted and name not in self.station_mapping
        ]

    def _iter_nhk_live_segments(self, station_id, stop_event, start_at, end_at=None):
        """らじる★らじるのライブ配信の start_at 以降の音声(AAC)を順に生成する

        配信は実際の放送より遅れて届くため、録音の範囲は時計ではなく配信に付いている
        時刻で決める。end_at（None なら止めるまで）に達する音声を返したら終わる。
        時刻はどちらもタイムゾーン付きの datetime。

        Raises:
            RuntimeError: 配信を取得できなくなり、end_at まで取れなかった
        """
        master_url = nhk_live.get_stream_url(station_id)
        if not master_url:
            raise RuntimeError("らじる★らじるの配信URLが分かりません")

        session = requests.Session()
        session.headers.update(nhk_live._HEADERS)
        keys = {}

        def open_media():
            """メディアプレイリストのURL（停止要求があった場合は None）"""
            res = self._get_with_retry(session.get, master_url, stop_event, timeout=10)
            if res is None:
                return None
            res.raise_for_status()
            child = next(
                line.strip() for line in res.text.splitlines()
                if line.strip() and not line.startswith("#")
            )
            return urljoin(res.url, child)

        media_url = open_media()
        if media_url is None:
            return

        cursor = start_at  # ここまでの音声は取得済み
        received = False
        renewed = False
        last_progress = time.monotonic()
        # 配信の時刻を足し合わせる誤差を、同じセグメントとみなす幅
        tolerance = timedelta(seconds=1)

        while not stop_event.is_set():
            res = self._get_with_retry(session.get, media_url, stop_event, timeout=10)
            if res is None:
                return
            if 400 <= res.status_code < 500 and not renewed:
                logger.warning(f"らじるのライブ配信: {res.status_code}になったため、接続し直します")
                media_url = open_media()
                if media_url is None:
                    return
                renewed = True
                continue
            res.raise_for_status()
            renewed = False

            for segment in nhk_live.parse_media_playlist(res.text, res.url):
                segment_end = segment['start'] + timedelta(seconds=segment['duration'])
                if segment_end <= cursor + tolerance:
                    continue
                if end_at is not None and segment['start'] >= end_at:
                    return
                if stop_event.is_set():
                    return
                if received and segment['start'] > cursor + tolerance:
                    logger.warning(
                        "らじるのライブ配信: 通信断等により約"
                        f"{(segment['start'] - cursor).total_seconds():.0f}秒分の音声が欠落しました"
                    )
                data = self._fetch_nhk_segment(session, segment, keys, stop_event)
                if stop_event.is_set() and data is None:
                    return
                cursor = segment_end
                if data is not None:
                    received = True
                    last_progress = time.monotonic()
                    yield data
                if end_at is not None and cursor >= end_at:
                    return

            stalled = time.monotonic() - last_progress > self.NHK_LIVE_STALL_SECONDS
            overdue = (end_at is not None and datetime.now(timezone.utc)
                       > end_at + timedelta(seconds=self.NHK_LIVE_STALL_SECONDS))
            if stalled or overdue:
                raise RuntimeError("らじる★らじるの配信が途中で止まりました")
            stop_event.wait(self.NHK_LIVE_POLL_SECONDS)

    def _fetch_nhk_segment(self, session, segment, keys, stop_event):
        """セグメントを取得して復号し、AAC(ADTS)を返す（取得できなければ None）"""
        res = self._get_with_retry(session.get, segment['url'], stop_event, timeout=10)
        if res is None:
            return None
        if res.status_code != 200:
            logger.warning(f"らじるのセグメント取得失敗: status={res.status_code} url={segment['url']}")
            return None

        key_url = segment['key_url']
        if key_url is None:
            return nhk_live.strip_id3(res.content)

        # 鍵はURLが同じまま中身が変わることがあるため、復号できなければ取り直す
        for attempt in range(2):
            if key_url not in keys or attempt:
                key_res = self._get_with_retry(session.get, key_url, stop_event, timeout=10)
                if key_res is None:
                    return None
                key_res.raise_for_status()
                keys[key_url] = key_res.content
            try:
                data = nhk_live.strip_id3(aes_cbc.decrypt(keys[key_url], segment['iv'], res.content))
            except ValueError:
                data = b""
            # 鍵が違っても偶然パディングが合うことがあるので、AACの先頭かも確かめる
            if len(data) > 1 and data[0] == 0xFF and data[1] & 0xF0 == 0xF0:
                return data
        raise RuntimeError("らじる★らじるの音声を復号できませんでした")
