"""録音中の帯：進行中の録音・タイムフリーダウンロードの表示と停止"""

import tkinter as tk
from tkinter import ttk, messagebox
from datetime import datetime, timedelta

from utils import reservation_logic


class ActiveTasksMixin:
    def _register_active_recording(self, station, title, duration_minutes):
        """右上パネルに表示する「現在録音中」の情報を登録する"""
        start_dt = datetime.now()
        self._active_recordings[station] = {
            'title': title,
            'start_dt': start_dt,
            'end_dt': start_dt + timedelta(minutes=duration_minutes),
        }
        self._refresh_active_recordings_panel()
        self._update_tray_icon_state()

    def _unregister_active_recording(self, station):
        """録音の終了に伴い、右上パネルからその局の表示を取り除く"""
        if self._active_recordings.pop(station, None) is not None:
            self._refresh_active_recordings_panel()
            self._update_tray_icon_state()

    def _register_active_download(self, key, station, ft, title):
        """右上パネルに表示する「タイムフリー取得中」の情報を登録する"""
        self._active_downloads[key] = {
            'key': key, 'station': station, 'ft': ft, 'title': title, 'done': 0, 'total': None,
            'start_dt': datetime.now(),
        }
        self._refresh_active_recordings_panel()

    def _update_active_download_progress(self, key, done, total):
        """タイムフリー取得の進捗更新（メインスレッドから呼ばれる）

        パネル全体を再構築せず、該当行のラベルだけを直接書き換える
        （セグメント数が多い番組では頻繁に呼ばれるため）。
        """
        entry = self._active_downloads.get(key)
        if entry is None:
            return
        entry['done'] = done
        entry['total'] = total
        widgets = self._download_progress_labels.get(key)
        if widgets is not None:
            label, bar = widgets
            label.config(text=self._format_download_status_text(entry))
            bar.config(value=self._download_percent(entry))

    def _unregister_active_download(self, key):
        """タイムフリー取得の終了に伴い、右上パネルからその表示を取り除く"""
        if self._active_downloads.pop(key, None) is not None:
            self._download_progress_labels.pop(key, None)
            self._refresh_active_recordings_panel()

    def _download_percent(self, entry):
        done, total = entry['done'], entry['total']
        return int(done * 100 / total) if total else 0

    def _format_download_progress_text(self, entry):
        """帯に出す「局「番組」42%（残り約1分）」の部分（「⬇ 取得中」の見出しは別のラベル）"""
        label = "（NHK聴き逃し）" if "|radiru|" in entry.get('key', '') else ""
        base = f"{entry['station']}「{entry['title']}」{label}"
        done, total = entry['done'], entry['total']
        if not total:
            return base

        percent = self._download_percent(entry)
        remaining_text = ""
        if done > 0:
            elapsed = (datetime.now() - entry['start_dt']).total_seconds()
            if elapsed > 0:
                remaining_seconds = (total - done) * (elapsed / done)
                remaining_text = f"（残り約{self._format_duration(remaining_seconds)}）"
        return f"{base}{percent}%{remaining_text}"

    def _format_download_status_text(self, entry):
        """帯の「進み具合」の列に出す「42%（残り約1分）」"""
        if not entry['total']:
            return "準備中"
        text = self._format_download_progress_text(entry)
        return text[text.rindex("」") + 1:].replace("（NHK聴き逃し）", "")

    @staticmethod
    def _shorten_strip_title(title, limit=36):
        """帯の番組名は長いと他の項目が見えなくなるので、limit文字で切って「…」を付ける"""
        title = title or ""
        return title if len(title) <= limit else title[:limit - 1] + "…"

    def _format_duration(self, seconds):
        """秒数を「1時間2分」「5分」「30秒」のような大まかな日本語表記にする"""
        return reservation_logic.format_duration(seconds)

    # 帯に出す件数。これより多いときは「ほか○件」にまとめ、押すと全部を出す
    STRIP_VISIBLE_ITEMS = 2

    def _toggle_strip_expanded(self):
        self._strip_expanded = not getattr(self, '_strip_expanded', False)
        self._refresh_active_recordings_panel()

    def _refresh_active_recordings_panel(self):
        """録音中・取得中の帯を、今の状態から作り直す。進行中のものが無ければ帯を隠す

        1件を1行にし、見出し・局・番組名・時刻（取得は進み具合）・停止ボタンを列にそろえる
        （何件あっても、何をしているかを縦に読めるように）。
        どの項目にも停止ボタンを付け、手動録音・予約録音・取得のどれもここから止められる。
        """
        frame = self.active_recordings_frame
        for widget in frame.winfo_children():
            widget.destroy()
        self._download_progress_labels = {}

        items = []
        for station in sorted(self._active_recordings):
            info = self._active_recordings[station]
            when = f"{info['start_dt'].strftime('%H:%M')}–{info['end_dt'].strftime('%H:%M')}"
            items.append(("● 録音中", "StripRec.TLabel", station, info['title'], when, None,
                          lambda s=station: self._stop_recording_by_station(s)))
        for key in sorted(self._active_downloads):
            entry = self._active_downloads[key]
            station = entry['station']
            if "|radiru|" in entry.get('key', ''):
                station += "（聴き逃し）"
            items.append(("⬇ 取得中", "StripInfo.TLabel", station, entry['title'],
                          self._format_download_status_text(entry), entry,
                          lambda k=key: self._stop_download_by_key(k)))

        hidden = len(items) - self.STRIP_VISIBLE_ITEMS
        if hidden <= 0:
            self._strip_expanded = False
        expanded = getattr(self, '_strip_expanded', False)
        shown = items if hidden <= 0 or expanded else items[:self.STRIP_VISIBLE_ITEMS]

        frame.columnconfigure(2, weight=1)
        for row, (heading, heading_style, station, title, when, entry, on_stop) in enumerate(shown):
            pady = (0, 2) if row < len(shown) - 1 else 0
            ttk.Label(frame, text=heading, style=heading_style).grid(row=row, column=0, sticky=tk.W, pady=pady)
            ttk.Label(frame, text=station, style="StripInfo.TLabel").grid(
                row=row, column=1, sticky=tk.W, padx=(12, 0), pady=pady)
            ttk.Label(frame, text=self._shorten_strip_title(title), style="Strip.TLabel").grid(
                row=row, column=2, sticky=tk.W, padx=(12, 0), pady=pady)
            label = ttk.Label(frame, text=when, style="Strip.TLabel")
            label.grid(row=row, column=3, sticky=tk.W, padx=(12, 0), pady=pady)
            if entry is not None:
                bar = ttk.Progressbar(
                    frame, style="Strip.Horizontal.TProgressbar", length=120, maximum=100,
                    value=self._download_percent(entry)
                )
                bar.grid(row=row, column=4, padx=(12, 0), pady=pady)
                self._download_progress_labels[entry['key']] = (label, bar)
            ttk.Button(frame, text="■ 停止", style="Strip.TButton", command=on_stop).grid(
                row=row, column=5, padx=(12, 0), pady=pady)
        if hidden > 0:
            # 最後の行の右端に置き、まとめている間は帯の高さを増やさない
            ttk.Button(
                frame, text="閉じる ▲" if expanded else f"ほか{hidden}件 ▼",
                style="Strip.TButton", command=self._toggle_strip_expanded
            ).grid(row=len(shown) - 1, column=6, padx=(12, 0), sticky=tk.E)

        strip = getattr(self, 'active_strip', None)
        if strip is None:
            return
        if items and not strip.winfo_manager():
            strip.pack(side=tk.TOP, fill=tk.X, after=self.top_bar_line)
        elif not items and strip.winfo_manager():
            strip.pack_forget()

    def _stop_download_by_key(self, key):
        """指定のタイムフリー取得（「局名|ft」キー）を停止する

        それまでにダウンロード済みの内容はファイルに残る。停止処理はネットワーク
        スレッドの終了待ち（最大5秒）を伴うため、_set_app_busy でその間操作を止める。
        """
        entry = self._active_downloads.get(key)
        if entry is None:
            return
        self._set_app_busy(True)
        try:
            self.manager.stop_download(entry['station'], entry['ft'])
        finally:
            self._set_app_busy(False)
        self._unregister_active_download(key)

    def _stop_recording_by_station(self, station):
        """指定局の録音を停止する（手動録音・予約録音のどちらでも使える共通処理）

        上部バーの録音ボタンで始めた録音なら、ボタンの表示も戻すため stop_recording() を経由させる。
        それ以外（予約録音などバックグラウンドの録音）はマネージャーを直接止める。
        """
        if not station:
            return
        if station == self._manual_recording_station:
            self.stop_recording()
        else:
            self.manager.stop_recording(station)
            self._unregister_active_recording(station)
            self._refresh_reservation_list()

    def _stop_selected_reservation_recording(self):
        """予約一覧で選択中の予約のうち、現在録音中のものを停止する"""
        reservations = self._get_selected_reservations()
        if not reservations:
            return
        stations = {
            r.get('station') for r in reservations
            if self.manager.is_recording_active(r.get('station'), reservation_id=r.get('id'))
        }
        if not stations:
            messagebox.showinfo("予約録音", "選択した予約の中に、現在録音中のものはありません。")
            return
        for station in stations:
            self._stop_recording_by_station(station)
