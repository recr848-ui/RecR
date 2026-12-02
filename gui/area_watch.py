"""接続元エリアの変化への追従（局一覧・エリア表示の更新と定期的な判定し直し）"""

import logging
import threading

logger = logging.getLogger(__name__)


class AreaWatchMixin:
    # 接続元のエリアを判定し直す間隔（ミリ秒）。録音・再生のたびにも判定し直すが、
    # 何もしていない間にPCを持ち出した・VPNに切り替えた場合にも番組表や局一覧を
    # 追従させるため、定期的にも確かめる
    AREA_CHECK_INTERVAL_MS = 10 * 60 * 1000
    # 起動時にエリアを判定できなかった（オフラインで起動した）場合は、関東の局一覧の
    # ままになっているため、早めに判定し直す
    AREA_CHECK_RETRY_INTERVAL_MS = 60 * 1000

    def _setup_area_watch(self):
        # _update_area は録音スレッドなど任意のスレッドから呼ぶため、メインスレッドに回す
        self.manager.on_area_changed = lambda: self.root.after(0, self._on_area_changed)
        self._area_check_job = None
        self._area_check_in_progress = False
        self._schedule_area_check()

    def _schedule_area_check(self):
        area_id, _ = self.manager.get_area_info()
        interval = self.AREA_CHECK_INTERVAL_MS if area_id else self.AREA_CHECK_RETRY_INTERVAL_MS
        self._area_check_job = self.root.after(interval, self._check_area)

    def _check_area(self):
        """バックグラウンドで接続元のエリアを判定し直す（変わっていれば _on_area_changed が呼ばれる）"""
        if not self._area_check_in_progress:
            self._area_check_in_progress = True

            def worker():
                try:
                    self.manager.refresh_area()
                except Exception as e:
                    # オフライン等。次回の定期チェックで再度試みる
                    logger.debug(f"エリアの判定に失敗しました: {e}")
                finally:
                    self._area_check_in_progress = False

            threading.Thread(target=worker, name="area-check", daemon=True).start()
        self._schedule_area_check()

    def _area_label_text(self):
        area_id, area_name = self.manager.get_area_info()
        if area_id:
            return f"エリア: {area_name}（{area_id}）"
        return "エリア: 判定失敗（関東の局一覧を表示中）"

    def _start_failure_hint(self, station):
        """録音・再生・タイムフリーを開始できなかったときに添える、原因の見当"""
        if not self.manager.is_station_in_area(station):
            _, area_name = self.manager.get_area_info()
            return (
                f"{station} は現在のエリア（{area_name or '不明'}）では聴けません。\n"
                "PCの場所やネットワーク（VPN・テザリング等）が変わると、radikoのエリアも変わります。"
            )
        return "通信状況をご確認ください。"

    def _on_area_changed(self):
        """エリアが変わって局一覧が取り直された（メインスレッドで実行）

        局を選ぶ欄・メニュー・チェックボックスを新しい局一覧で作り直し、
        新しいエリアの局の番組表を取得する。
        """
        stations = self.manager.get_stations()
        if hasattr(self, 'area_label'):
            self.area_label.config(text=self._area_label_text())
        for combo_name in ('top_bar_station_combo', 'recording_station_combo', 'schedule_station_combo'):
            combo = getattr(self, combo_name, None)
            if combo is not None:
                combo.config(values=stations)
        if hasattr(self, 'default_station_menu'):
            self._build_default_station_menu()
        if hasattr(self, 'search_station_grid'):
            self._build_search_station_checkboxes()

        # 選んでいた局が新しいエリアに無ければ、新しいエリアの局に切り替える
        fallback = "NHK-FM" if "NHK-FM" in stations else (stations[0] if stations else "")
        for var in (self.playback_station_var, self.recording_station_var):
            if var.get() not in stations:
                var.set(fallback)
        if self.schedule_station_var.get() not in stations:
            self.schedule_station_var.set(fallback)
            self.load_schedule_for_current_station()

        # 新しいエリアの局は番組表のキャッシュが無いので取得する
        if not self._stale_refresh_in_progress and not self._full_refresh_in_progress:
            self._refresh_stale_stations()
