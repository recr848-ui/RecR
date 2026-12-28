"""上部バーからの手動録音とライブ再生"""

import tkinter as tk
from tkinter import ttk, messagebox


class RecordTabMixin:
    def _on_format_changed(self, event=None):
        """ファイル形式の変更時: MP3のときだけビットレートを選べるようにし、設定を保存する"""
        self._update_bitrate_state()
        self.manager.save_settings({'recording_format': self.format_var.get()})

    def _on_bitrate_changed(self, event=None):
        """MP3ビットレート変更時: 設定を保存する"""
        self.manager.save_settings({'mp3_bitrate': self.bitrate_var.get()})

    def _on_manual_recording_complete(self, station, had_data, output_path, error):
        """手動録音（録音タブ・番組表からの「今すぐ録音」）終了時（メインスレッドから呼ばれる）:
        データを1バイトも取得できなかった場合に警告する
        """
        if hasattr(self, 'files_tree'):
            self._refresh_files_list()
        if had_data:
            self._request_cm_chapters(output_path)
        if not had_data:
            detail = f"\n（{error}）" if error else ""
            message = (
                f"{station} の録音でデータを取得できませんでした（ファイルが空です）。\n"
                f"通信状況をご確認ください。{detail}"
            )
            if self._tray_icon is not None:
                self._notify_via_tray("録音", message)
            else:
                messagebox.showwarning("録音", message)
        elif error:
            message = (
                f"{station} の録音は途中で通信エラーが発生し、中断されました。\n"
                f"それまでの内容は保存されています。\n"
                f"保存先: {output_path}\n（{error}）"
            )
            if self._tray_icon is not None:
                self._notify_via_tray("録音", message)
            else:
                messagebox.showwarning("録音", message)
        elif self._tray_icon is not None:
            self._notify_via_tray("録音", f"{station} の録音が完了しました。")

    def _watch_background_recording(self, recording_id):
        """録音 recording_id（予約録音・「今すぐ録音」）が終了したら、
        右上の録音中パネルと予約一覧を更新する

        録音タブのStart/Stopボタンなど、単一の局しか保持できない手動録音用のUIは
        一切操作しない。録音ごとに独立して監視するため、複数の録音が同時に進行していても
        互いを上書きしたり、片方の終了を見逃したりしない。録音が完了しても確認ダイアログは出さない。
        """
        if self.manager.is_recording_active(recording_id=recording_id):
            self.root.after(2000, lambda: self._watch_background_recording(recording_id))
        else:
            self._unregister_active_recording(recording_id)
            self._refresh_reservation_list()

    def start_recording(self):
        """上部バーで選んでいる局の録音を開始（予約録音とは、同じ局でも同時に進行できる）"""
        station = self.schedule_station_var.get()
        duration = self._parse_duration()
        if duration is None:
            messagebox.showerror("エラー", "録音時間は1〜360分の数字で入力してください")
            return
        self._begin_manual_recording(station, duration)

    def _begin_manual_recording(self, station, duration_minutes):
        """指定局の手動録音を実際に開始し、上部バーの録音ボタンを「停止」にする"""
        if self._is_manually_recording(station):
            messagebox.showerror("エラー", f"{station} は既に録音中です")
            return

        file_format = self.format_var.get()
        try:
            mp3_bitrate = int(self.bitrate_var.get())
        except ValueError:
            mp3_bitrate = 192

        program = self._find_now_airing_program(station)
        title = (program.get('title') if program else None) or None

        self._set_app_busy(True)
        try:
            success, output_path = self.manager.start_recording(
                station, duration_minutes, file_format=file_format, mp3_bitrate=mp3_bitrate,
                title=title, filename_pattern=self.filename_pattern_var.get(),
                metadata=self._build_recording_metadata(station, program=program, fallback_title=title),
                on_complete=lambda had_data, path, error, st=station: self.root.after(
                    0, self._on_manual_recording_complete, st, had_data, path, error
                )
            )
        finally:
            self._set_app_busy(False)

        if success:
            self._manual_recording_station = station
            self._manual_recording_id = output_path
            self.status_var.set(f"{station} を {duration_minutes} 分間録音中... ({output_path})")
            self._update_record_button()
            self._schedule_recording_watch()
            self._register_active_recording(output_path, station, station, duration_minutes)
        else:
            messagebox.showerror(
                "録音エラー",
                f"{station} の録音を開始できませんでした。\n{self._start_failure_hint(station)}"
            )

    def stop_recording(self):
        """上部バーから開始した手動録音を停止（完了の確認ダイアログは出さない）"""
        recording_id = self._manual_recording_id
        if recording_id is None:
            return
        self.manager.stop_recording(recording_id=recording_id)
        self._unregister_active_recording(recording_id)
        self._manual_recording_station = None
        self._manual_recording_id = None
        self.status_var.set("準備完了")
        self._update_record_button()
        if self._recording_watch_job:
            self.root.after_cancel(self._recording_watch_job)
            self._recording_watch_job = None

    def start_playback(self):
        """上部バーで選んでいる局のライブ配信を再生（再生中に局を変えても、停止するまでこの局のまま）"""
        station = self.schedule_station_var.get()
        self._set_app_busy(True)
        try:
            success = self.manager.play_live(station)
        finally:
            self._set_app_busy(False)

        if success:
            self._playing_station = station
            self._update_play_button()
            self._schedule_eq_update()
        else:
            messagebox.showerror(
                "再生エラー",
                f"{station} の再生を開始できませんでした。\n{self._start_failure_hint(station)}"
            )

    def stop_playback(self):
        """ライブ配信の再生を停止"""
        self.manager.stop_playback()
        self._playing_station = None
        self._update_play_button()
        if self._eq_update_job:
            self.root.after_cancel(self._eq_update_job)
            self._eq_update_job = None
        self._reset_eq()

    def _schedule_recording_watch(self):
        """手動録音のバックグラウンドスレッドが（時間経過等で）自然終了していないか監視する"""
        if self._manual_recording_id is not None and self.manager.is_recording_active(
            recording_id=self._manual_recording_id
        ):
            self._recording_watch_job = self.root.after(500, self._schedule_recording_watch)
        else:
            self._recording_watch_job = None
            if self._manual_recording_id is not None:
                self.stop_recording()
