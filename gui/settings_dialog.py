"""設定画面: メニューに分かれていた設定を1つの画面にまとめる

変更は「保存」を押したときに、変えた項目だけ反映する（「キャンセル」なら何も変えない）。
各項目の反映は、これまでメニューから呼んでいた処理（_on_format_changed など）をそのまま使う。
"""

import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from pathlib import Path

from utils import autostart

# 録音ファイル名の形式（設定の値 → 画面の名前、例）
FILENAME_PATTERNS = {
    'station_datetime': ("局名_日付_時刻", "NHK-FM_20260903_143000"),
    'datetime_title': ("日付_時刻_番組名", "20260903_1430_ミュージックライン"),
    'date_title': ("日付_番組名", "20260903_ミュージックライン"),
    'title_datetime': ("番組名_日付_時刻", "ミュージックライン_20260903_1430"),
    'title_date': ("番組名_日付", "ミュージックライン_20260903"),
}
MARGIN_LABELS = {0: "なし", 15: "15秒", 30: "30秒", 45: "45秒", 60: "60秒", 90: "90秒", 120: "120秒"}
EQ_MODES = (("peak", "VUメーター"), ("spectrum", "スペクトラム"))
FORMATS = (("aac", "AAC"), ("m4a", "M4A"), ("mp3", "MP3"))

# 数字で入れる項目: (画面の名前, 最小, 最大)
FETCH_DAYS_RANGE = ("取得日数", 1, 13)
STALE_THRESHOLD_RANGE = ("自動更新しきい値", 0, 13)
TIMEFREE_DOWNLOADS_RANGE = ("タイムフリー同時DL", 1, 10)


def parse_int_in_range(text, label, minimum, maximum):
    """入力欄の文字を整数にする。範囲外・数字でなければ (None, エラー文)"""
    try:
        value = int(str(text).strip())
    except ValueError:
        return None, f"「{label}」には整数を入力してください。"
    if not minimum <= value <= maximum:
        return None, f"「{label}」は{minimum}〜{maximum}の範囲で入力してください。"
    return value, None


def margin_label(seconds):
    """マージンの秒数の画面での表し方（選択肢に無い値も、そのまま表示できるようにする）"""
    return MARGIN_LABELS.get(seconds, f"{seconds}秒")


class SettingsDialogMixin:
    def _create_margin_selectors(self, parent, data):
        """予約・キーワードの登録画面の「前 [　] 後 [　]」。(部品, 読み取る関数) を返す

        「設定に合わせる」を選んだ側は None（その時々の設定画面の値を使う）。
        """
        frame = ttk.Frame(parent)
        selectors = {}
        for key, label, default in (
            ('margin_before', "前", self.manager.recording_margin_before_seconds),
            ('margin_after', "後", self.manager.recording_margin_after_seconds),
        ):
            choices = {f"設定に合わせる（{margin_label(default)}）": None}
            choices.update({name: seconds for seconds, name in MARGIN_LABELS.items()})
            current = data.get(key)
            if current is not None:
                choices[margin_label(current)] = current
            var = tk.StringVar(value=next(name for name, v in choices.items() if v == current))
            ttk.Label(frame, text=label).pack(side=tk.LEFT, padx=(16 if selectors else 0, 6))
            ttk.Combobox(
                frame, textvariable=var, values=list(choices), state="readonly", width=20
            ).pack(side=tk.LEFT)
            selectors[key] = (var, choices)

        def read():
            return {key: choices[var.get()] for key, (var, choices) in selectors.items()}

        return frame, read

    def _open_settings_dialog(self):
        """メニュー「設定」→「設定...」: 設定画面を開く"""
        dialog, body, buttons = self._create_dialog("設定", "設定")
        self._settings_dialog = dialog
        left = ttk.Frame(body)
        left.grid(row=0, column=0, sticky=tk.NSEW, padx=(0, 32))
        right = ttk.Frame(body)
        right.grid(row=0, column=1, sticky=tk.NSEW)
        for column in (left, right):
            column.columnconfigure(0, minsize=150)

        rows = {left: 0, right: 0}

        def section(column, text):
            self._add_dialog_section(column, text, row=rows[column],
                                     pady=(0 if rows[column] == 0 else 14, 6))
            rows[column] += 1

        def field(column, label, widget, note=None):
            ttk.Label(column, text=label).grid(row=rows[column], column=0, sticky=tk.W, pady=4)
            widget.grid(row=rows[column], column=1, sticky=tk.W, pady=4)
            rows[column] += 1
            if note is not None:
                note_label = ttk.Label(column, text=note, style="Sub.TLabel")
                note_label.grid(row=rows[column], column=0, columnspan=2, sticky=tk.W, pady=(0, 4))
                rows[column] += 1
                return note_label
            return None

        def full_row(column, widget):
            widget.grid(row=rows[column], column=0, columnspan=2, sticky=tk.W, pady=3)
            rows[column] += 1

        def number_entry(column, value, unit):
            frame = ttk.Frame(column)
            var = tk.StringVar(value=str(value))
            ttk.Entry(frame, textvariable=var, width=6).pack(side=tk.LEFT)
            ttk.Label(frame, text=unit).pack(side=tk.LEFT, padx=(6, 0))
            return frame, var

        # ---- 録音 ----
        section(left, "録音")
        format_var = tk.StringVar(value=self.format_var.get())
        format_frame = ttk.Frame(left)
        for value, label in FORMATS:
            ttk.Radiobutton(
                format_frame, text=label, variable=format_var, value=value,
                command=lambda: update_bitrate_state()
            ).pack(side=tk.LEFT, padx=(0, 12))
        field(left, "録音品質", format_frame)

        bitrate_labels = {str(b): f"{b}kbps" for b in self.manager.MP3_BITRATE_CHOICES}
        bitrate_var = tk.StringVar(value=bitrate_labels.get(self.bitrate_var.get(), ""))
        bitrate_combo = ttk.Combobox(
            left, textvariable=bitrate_var, values=list(bitrate_labels.values()),
            state="readonly", width=12
        )
        field(left, "MP3ビットレート", bitrate_combo, note="AAC・M4Aは再エンコードなし（M4Aはタグ対応）。")

        def update_bitrate_state():
            bitrate_combo.configure(state="readonly" if format_var.get() == "mp3" else "disabled")
        update_bitrate_state()

        pattern_names = {key: name for key, (name, _) in FILENAME_PATTERNS.items()}
        pattern_var = tk.StringVar(
            value=pattern_names.get(self.filename_pattern_var.get(), pattern_names['station_datetime'])
        )
        pattern_combo = ttk.Combobox(
            left, textvariable=pattern_var, values=list(pattern_names.values()),
            state="readonly", width=22
        )
        example_label = field(left, "ファイル名の形式", pattern_combo, note="")

        def pattern_key():
            return next(k for k, name in pattern_names.items() if name == pattern_var.get())

        def update_example(*_):
            example_label.configure(text=f"例: {FILENAME_PATTERNS[pattern_key()][1]}")
        pattern_combo.bind("<<ComboboxSelected>>", update_example)
        update_example()

        output_dir_var = tk.StringVar(value=str(self.manager.output_dir))
        output_frame = ttk.Frame(left)
        ttk.Entry(output_frame, textvariable=output_dir_var, width=26, state="readonly").pack(side=tk.LEFT)

        def choose_output_dir():
            chosen = filedialog.askdirectory(
                parent=dialog, initialdir=output_dir_var.get(), title="録音保存先フォルダを選択"
            )
            if chosen:
                output_dir_var.set(str(Path(chosen)))
        ttk.Button(output_frame, text="変更", command=choose_output_dir).pack(side=tk.LEFT, padx=(8, 0))
        field(left, "録音保存先", output_frame)

        # ---- 予約 ----
        section(left, "予約")
        margin_vars = {}
        for key, label, variable in (
            ('margin_before', "録音前のマージン", self.recording_margin_before_var),
            ('margin_after', "録音後のマージン", self.recording_margin_after_var),
        ):
            margin_vars[key] = tk.StringVar(value=margin_label(variable.get()))
            field(left, label, ttk.Combobox(
                left, textvariable=margin_vars[key], values=list(MARGIN_LABELS.values()),
                state="readonly", width=12
            ))
        prevent_sleep_var = tk.BooleanVar(value=self.prevent_sleep_var.get())
        full_row(left, ttk.Checkbutton(
            left, text="予約待機中・録音中は自動スリープを抑止する", variable=prevent_sleep_var
        ))
        auto_recover_var = tk.BooleanVar(value=self.auto_recover_missed_var.get())
        full_row(left, ttk.Checkbutton(
            left, text="取り逃した予約をタイムフリー・聴き逃しで自動取得する", variable=auto_recover_var
        ))

        # ---- 番組表 ----
        section(right, "番組表")
        frame, fetch_days_var = number_entry(right, self.SCHEDULE_FETCH_DAYS, "日（1〜13）")
        field(right, "取得日数", frame)
        frame, stale_var = number_entry(right, self.SCHEDULE_STALE_THRESHOLD_DAYS, "日（0〜13）")
        field(right, "自動更新しきい値", frame, note="起動時、残り日数がこの日数以下の局を更新します。")
        time_frame, refresh_hour_var, refresh_minute_var = self._create_time_selectors(
            right, initial=self.FULL_SCHEDULE_REFRESH_TIME
        )
        field(right, "全局自動更新の時刻", time_frame,
              note="毎日この時刻を過ぎたら、全局の番組表を1回取得し直します。")

        # ---- その他 ----
        section(right, "その他")
        stations = self.manager.get_stations()
        default_station_var = tk.StringVar(value=self.default_station_var.get())
        default_station_combo = ttk.Combobox(
            right, textvariable=default_station_var, values=stations, state="readonly", width=22
        )
        field(right, "起動時の局", default_station_combo)
        field(right, "NHKの地域局", ttk.Button(
            right, text="局を選ぶ…", command=lambda: self._open_nhk_stations_dialog(
                parent=dialog,
                on_change=lambda: default_station_combo.configure(values=self.manager.get_stations()),
            )
        ))
        frame, downloads_var = number_entry(
            right, self.manager.max_concurrent_timefree_downloads, "件（1〜10）"
        )
        field(right, "タイムフリー同時DL", frame)
        eq_var = tk.StringVar(value=self.eq_mode_var.get())
        eq_frame = ttk.Frame(right)
        for value, label in EQ_MODES:
            ttk.Radiobutton(eq_frame, text=label, variable=eq_var, value=value).pack(side=tk.LEFT, padx=(0, 12))
        field(right, "イコライザー表示", eq_frame)
        field(right, "CMカット", ttk.Button(
            right, text="CMフィンガープリント…", command=lambda: self._open_cm_fp_dialog(parent=dialog)
        ))
        launch_at_login_var = tk.BooleanVar(value=self.launch_at_login_var.get())
        full_row(right, ttk.Checkbutton(
            right, text="Windowsのログイン時に起動する（タスクトレイに入れておく）",
            variable=launch_at_login_var,
            state=tk.NORMAL if autostart.is_supported() else tk.DISABLED,
        ))

        def on_save():
            numbers = {}
            for key, var, (label, low, high) in (
                ('fetch_days', fetch_days_var, FETCH_DAYS_RANGE),
                ('stale', stale_var, STALE_THRESHOLD_RANGE),
                ('downloads', downloads_var, TIMEFREE_DOWNLOADS_RANGE),
            ):
                value, error = parse_int_in_range(var.get(), label, low, high)
                if error:
                    messagebox.showerror("設定", error, parent=dialog)
                    return
                numbers[key] = value

            folder = Path(output_dir_var.get())
            if folder != Path(self.manager.output_dir):
                if not self._apply_output_dir(folder, parent=dialog):
                    return

            self._apply_setting_changes({
                'format': format_var.get(),
                'bitrate': next((b for b, name in bitrate_labels.items() if name == bitrate_var.get()),
                                self.bitrate_var.get()),
                'filename_pattern': pattern_key(),
                **{key: next((s for s, name in MARGIN_LABELS.items() if name == var.get()),
                             getattr(self, f'recording_{key}_var').get())
                   for key, var in margin_vars.items()},
                'prevent_sleep': prevent_sleep_var.get(),
                'auto_recover': auto_recover_var.get(),
                'fetch_days': numbers['fetch_days'],
                'stale': numbers['stale'],
                'refresh_time': self._get_time_value(refresh_hour_var, refresh_minute_var),
                'default_station': default_station_var.get(),
                'downloads': numbers['downloads'],
                'eq_mode': eq_var.get(),
                'launch_at_login': launch_at_login_var.get(),
            })
            dialog.destroy()

        def on_import():
            if self._import_settings(parent=dialog):
                # 取り込んだ内容を、開いたままの画面の古い値で上書きしないよう閉じる
                dialog.destroy()

        ttk.Button(buttons, text="設定をエクスポート",
                   command=lambda: self._export_settings(parent=dialog)).pack(side=tk.LEFT)
        ttk.Button(buttons, text="設定をインポート", command=on_import).pack(side=tk.LEFT, padx=(8, 0))
        self._add_dialog_buttons(buttons, "保存", on_save, dialog.destroy)
        self._show_dialog(dialog)
        return dialog

    def _apply_setting_changes(self, values):
        """設定画面の値のうち、今と違うものだけを反映して保存する"""
        by_variable = (
            ('format', self.format_var, self._on_format_changed),
            ('bitrate', self.bitrate_var, self._on_bitrate_changed),
            ('filename_pattern', self.filename_pattern_var, self._on_filename_pattern_changed),
            ('margin_before', self.recording_margin_before_var, self._on_recording_margin_changed),
            ('margin_after', self.recording_margin_after_var, self._on_recording_margin_changed),
            ('prevent_sleep', self.prevent_sleep_var, self._on_prevent_sleep_changed),
            ('auto_recover', self.auto_recover_missed_var, self._on_auto_recover_missed_changed),
            ('default_station', self.default_station_var, self._on_default_station_changed),
            ('eq_mode', self.eq_mode_var, self._on_eq_mode_changed),
            ('launch_at_login', self.launch_at_login_var, self._on_launch_at_login_changed),
        )
        for key, var, handler in by_variable:
            if key in values and var.get() != values[key]:
                var.set(values[key])
                handler()

        saved = {}
        if 'fetch_days' in values and values['fetch_days'] != self.SCHEDULE_FETCH_DAYS:
            self.SCHEDULE_FETCH_DAYS = values['fetch_days']
            saved['schedule_fetch_days'] = values['fetch_days']
        if 'stale' in values and values['stale'] != self.SCHEDULE_STALE_THRESHOLD_DAYS:
            self.SCHEDULE_STALE_THRESHOLD_DAYS = values['stale']
            saved['schedule_stale_threshold_days'] = values['stale']
        if 'refresh_time' in values and values['refresh_time'] != self.FULL_SCHEDULE_REFRESH_TIME:
            self.FULL_SCHEDULE_REFRESH_TIME = values['refresh_time']
            saved['full_schedule_refresh_time'] = values['refresh_time']
        if ('downloads' in values
                and values['downloads'] != self.manager.max_concurrent_timefree_downloads):
            self.manager.max_concurrent_timefree_downloads = values['downloads']
            saved['max_concurrent_timefree_downloads'] = values['downloads']
        if saved:
            self.manager.save_settings(saved)
