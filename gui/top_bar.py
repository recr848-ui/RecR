"""画面の枠：上部バー（局・再生・録音・メーター・テーマ）、録音中の帯、タブ、ステータス行"""

import tkinter as tk
from tkinter import ttk

from gui import theme
from gui.theme import METER

# 録音メニューの「30分」などのボタン
DURATION_PRESETS = (30, 60, 90, 120)
DURATION_MIN, DURATION_MAX = 1, 360
FORMAT_CHOICES = (("aac", "AAC"), ("m4a", "M4A"), ("mp3", "MP3"))
BITRATE_CHOICES = ("48", "64", "128", "192", "256", "320")

# タブの並び（内部名, 見出し）。起動時は先頭の番組表を開く
TABS = (
    ("schedule", "番組表"),
    ("reservation", "予約"),
    ("freeword", "キーワード"),
    ("files", "録音ファイル"),
    ("notice", "お知らせ"),
)


class TopBarMixin:
    def setup_ui(self):
        """画面全体の枠を組み立てる"""
        settings = self.manager.load_settings()
        self.duration_var = tk.StringVar(value="60")
        self.format_var = tk.StringVar(value=settings.get('recording_format', 'aac'))
        self.bitrate_var = tk.StringVar(value=settings.get('mp3_bitrate', '192'))
        self.status_var = tk.StringVar(value="準備完了")
        self._playing_station = None
        self._manual_recording_station = None
        self._manual_recording_id = None
        self._recording_watch_job = None
        self._record_menu = None

        self.setup_top_bar(self.root)
        # 録音中・取得中の帯は、進行中のものがあるときだけタブ列の上に出す
        self.active_strip = ttk.Frame(self.root, style="Strip.TFrame", padding=(16, 6))
        self.active_recordings_frame = ttk.Frame(self.active_strip, style="Strip.TFrame")
        self.active_recordings_frame.pack(fill=tk.X)

        self._setup_status_row(self.root)
        self._setup_tabs(self.root)
        self.setup_menu()
        self.duration_var.trace_add("write", lambda *a: self._update_record_button())
        self._update_record_button()

    # ---- 上部バー ----

    def setup_top_bar(self, parent):
        """タブに関わらず常に出す上部バー"""
        top_bar = ttk.Frame(parent, style="Bar.TFrame", padding=(16, 10))
        top_bar.pack(side=tk.TOP, fill=tk.X)
        self.top_bar = top_bar
        self.top_bar_line = ttk.Separator(parent, orient=tk.HORIZONTAL)
        self.top_bar_line.pack(side=tk.TOP, fill=tk.X)

        ttk.Label(top_bar, text="RecR", style="Logo.TLabel").pack(side=tk.LEFT, padx=(0, 18))

        # 局は1か所で選ぶ。番組表はこの局を表示し、再生と録音もこの局で始める。
        # 再生中・録音中に変えても、音声と録音は始めたときの局のまま続く
        self.station_combo = ttk.Combobox(
            top_bar, textvariable=self.schedule_station_var,
            values=self.manager.get_stations(), state="readonly", width=16,
        )
        self.station_combo.pack(side=tk.LEFT, padx=(0, 12), ipady=3)
        self.station_combo.bind("<<ComboboxSelected>>", self.on_schedule_station_changed)

        self.play_button = ttk.Button(
            top_bar, text="▶ 再生", style="Accent.TButton", width=8, command=self._toggle_playback
        )
        self.play_button.pack(side=tk.LEFT, padx=(0, 10), ipady=3)

        self.record_button = ttk.Button(
            top_bar, style="Rec.TButton", width=11, command=self._toggle_recording
        )
        self.record_button.pack(side=tk.LEFT, ipady=3)
        self.record_menu_button = ttk.Button(
            top_bar, text="▼", style="Drop.TButton", width=2, command=self._toggle_record_menu
        )
        self.record_menu_button.pack(side=tk.LEFT, padx=(6, 0), ipady=3)

        # テーマ（モダン/レトロ）の切り替え。選んだほうが塗られる2つのボタン
        theme_switch = ttk.Frame(top_bar, style="Bar.TFrame")
        theme_switch.pack(side=tk.RIGHT)
        for value, label in theme.THEME_NAMES.items():
            ttk.Radiobutton(
                theme_switch, text=label, value=value, variable=self.theme_var,
                style="Segment.Toolbutton", command=self._on_theme_changed, width=6
            ).pack(side=tk.LEFT)

        # レベルメーター（VUメーター／スペクトラム。設定＞イコライザー表示で切り替え）
        self.EQ_WIDTH = 200
        self.EQ_HEIGHT = 40
        self.EQ_NUM_SEGMENTS = 10
        self.EQ_PEAK_HOLD_HEIGHT = 2
        self._eq_segment_gap = 1
        self._eq_band_gap = 3
        self._eq_off_color = METER['led_off']
        self.eq_bezel = tk.Frame(top_bar, background=METER['bezel'], padx=3, pady=3)
        self.eq_bezel.pack(side=tk.RIGHT, padx=(0, 24))
        self.eq_canvas = tk.Canvas(
            self.eq_bezel, width=self.EQ_WIDTH, height=self.EQ_HEIGHT,
            background=METER['led_bg'], highlightthickness=0
        )
        self.eq_canvas.pack()
        self._eq_update_job = None
        self._rebuild_eq_meter()

    def _apply_top_bar_theme(self):
        """テーマ切り替え時: tkの部品（メーターの枠）を上部バーの色に合わせ直す"""
        if hasattr(self, 'eq_bezel'):
            self._rebuild_eq_meter()
        if self._record_menu is not None:
            self._close_record_menu()

    def _toggle_playback(self):
        if self._playing_station is None:
            self.start_playback()
        else:
            self.stop_playback()

    def _toggle_recording(self):
        if self._manual_recording_station is None:
            self.start_recording()
        else:
            self.stop_recording()

    def _update_play_button(self):
        self.play_button.config(text="■ 停止" if self._playing_station else "▶ 再生")
        self._update_status_row()

    def _update_record_button(self):
        """録音ボタンの文字：録音中は「■ 停止」、それ以外は今の録音時間"""
        if self._manual_recording_station is not None:
            text = "■ 停止"
        else:
            minutes = self._parse_duration()
            text = f"● 録音 {minutes}分" if minutes else "● 録音"
        self.record_button.config(text=text)

    def _parse_duration(self):
        """録音時間の入力を分の数にする。1〜360の整数でなければNone"""
        try:
            minutes = int(self.duration_var.get().strip())
        except ValueError:
            return None
        return minutes if DURATION_MIN <= minutes <= DURATION_MAX else None

    # ---- 録音メニュー（録音ボタン横の「▾」） ----

    def _toggle_record_menu(self):
        if self._record_menu is not None:
            self._close_record_menu()
        else:
            self._open_record_menu()

    def _open_record_menu(self):
        c = self.colors
        menu = tk.Toplevel(self.root)
        # 位置を決めるまで隠しておく（先に出ると画面の左上に一瞬出たままになる）
        menu.withdraw()
        menu.overrideredirect(True)
        menu.configure(background=c['line'])
        menu.transient(self.root)
        self._record_menu = menu

        body = ttk.Frame(menu, style="Popup.TFrame", padding=16)
        body.pack(padx=1, pady=1)
        body.columnconfigure(1, weight=1)

        ttk.Label(body, text="録音時間", style="Popup.TLabel").grid(row=0, column=0, sticky=tk.W, padx=(0, 24))
        duration_row = ttk.Frame(body, style="Popup.TFrame")
        duration_row.grid(row=0, column=1, sticky=tk.W)
        entry = ttk.Entry(duration_row, textvariable=self.duration_var, width=7)
        entry.pack(side=tk.LEFT)
        ttk.Label(duration_row, text="分", style="Popup.TLabel").pack(side=tk.LEFT, padx=(6, 0))

        presets = ttk.Frame(body, style="Popup.TFrame")
        presets.grid(row=1, column=0, columnspan=2, sticky=tk.W, pady=(10, 0))
        for minutes in DURATION_PRESETS:
            ttk.Button(
                presets, text=f"{minutes}分", style="Chip.TButton", width=5,
                command=lambda m=minutes: self.duration_var.set(str(m))
            ).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Label(
            body, text=f"{DURATION_MIN}〜{DURATION_MAX}分を直接入力できます。", style="PopupSub.TLabel"
        ).grid(row=2, column=0, columnspan=2, sticky=tk.W, pady=(6, 0))

        ttk.Label(body, text="ファイル形式", style="Popup.TLabel").grid(row=3, column=0, sticky=tk.W, pady=(14, 0))
        formats = ttk.Frame(body, style="Popup.TFrame")
        formats.grid(row=3, column=1, sticky=tk.W, pady=(14, 0))
        for value, label in FORMAT_CHOICES:
            ttk.Radiobutton(
                formats, text=label, value=value, variable=self.format_var,
                style="Popup.TRadiobutton", command=self._on_format_changed
            ).pack(side=tk.LEFT, padx=(0, 12))

        ttk.Label(body, text="ビットレート", style="Popup.TLabel").grid(row=4, column=0, sticky=tk.W, pady=(12, 0))
        bitrate_row = ttk.Frame(body, style="Popup.TFrame")
        bitrate_row.grid(row=4, column=1, sticky=tk.W, pady=(12, 0))
        self.bitrate_combo = ttk.Combobox(
            bitrate_row, textvariable=self.bitrate_var, values=BITRATE_CHOICES, width=6
        )
        self.bitrate_combo.pack(side=tk.LEFT)
        self.bitrate_combo.bind("<<ComboboxSelected>>", self._on_bitrate_changed)
        ttk.Label(bitrate_row, text="kbps", style="Popup.TLabel").pack(side=tk.LEFT, padx=(6, 0))
        self._update_bitrate_state()

        ttk.Button(
            body, text="● 録音開始", style="Wide.Accent.TButton", command=self._start_recording_from_menu
        ).grid(row=5, column=0, columnspan=2, sticky=tk.EW, pady=(16, 0))

        theme.refresh_combobox_lists(menu, c)
        menu.update_idletasks()
        x = self.record_button.winfo_rootx()
        y = self.record_button.winfo_rooty() + self.record_button.winfo_height() + 4
        menu.geometry(f"+{x}+{y}")
        menu.deiconify()
        menu.lift()
        menu.bind("<Escape>", lambda e: self._close_record_menu())
        # メニューの外（メインウィンドウ）を押したら閉じる
        self._record_menu_click_bind = self.root.bind("<Button-1>", self._on_click_outside_record_menu, add="+")
        self._record_menu_move_bind = self.root.bind("<Configure>", self._on_root_moved_with_record_menu, add="+")
        entry.focus_set()

    def _on_click_outside_record_menu(self, event):
        if event.widget in (self.record_menu_button, self.record_button):
            return  # ボタン自身の処理に任せる
        self._close_record_menu()

    def _on_root_moved_with_record_menu(self, event):
        if event.widget is self.root:
            self._close_record_menu()

    def _close_record_menu(self):
        menu = self._record_menu
        if menu is None:
            return
        self._record_menu = None
        self.root.unbind("<Button-1>", self._record_menu_click_bind)
        self.root.unbind("<Configure>", self._record_menu_move_bind)
        self.bitrate_combo = None
        try:
            menu.destroy()
        except tk.TclError:
            pass

    def _start_recording_from_menu(self):
        self._close_record_menu()
        if self._manual_recording_station is None:
            self.start_recording()

    def _update_bitrate_state(self):
        """ビットレートはMP3のときだけ選べる"""
        combo = getattr(self, 'bitrate_combo', None)
        if combo is not None:
            combo.config(state="readonly" if self.format_var.get() == "mp3" else tk.DISABLED)

    # ---- タブ ----

    def _setup_tabs(self, parent):
        """見本どおり「文字＋下線」のタブ列を作り、中身はタブの隠れたNotebookで切り替える"""
        tab_bar = ttk.Frame(parent, style="TabBar.TFrame", padding=(16, 0, 16, 0))
        tab_bar.pack(side=tk.TOP, fill=tk.X)
        self.tab_bar = tab_bar
        ttk.Separator(parent, orient=tk.HORIZONTAL).pack(side=tk.TOP, fill=tk.X)

        notebook = ttk.Notebook(parent, style="Hidden.TNotebook")
        notebook.pack(fill=tk.BOTH, expand=True)
        self.notebook = notebook

        self._tab_frames = {}
        self._tab_widgets = {}
        self._tab_badges = {}
        for key, label in TABS:
            frame = ttk.Frame(notebook)
            notebook.add(frame, text=label)
            self._tab_frames[key] = frame

            cell = ttk.Frame(tab_bar, style="TabBar.TFrame")
            cell.pack(side=tk.LEFT)
            text = ttk.Label(cell, text=label, style="Tab.TLabel", cursor="hand2")
            text.pack(side=tk.TOP)
            line = ttk.Frame(cell, style="TabLine.TFrame", height=3)
            line.pack(side=tk.TOP, fill=tk.X, padx=4)
            # 更新があったことを示す小さな印（お知らせタブで使う）
            badge = ttk.Label(cell, text="●", style="TabBadge.TLabel")
            for widget in (cell, text, badge):
                widget.bind("<Button-1>", lambda e, k=key: self.select_tab(k))
            self._tab_widgets[key] = (text, line)
            self._tab_badges[key] = badge

        self.setup_schedule_tab(self._tab_frames["schedule"])
        self.setup_reservation_tab(self._tab_frames["reservation"])
        self.setup_freeword_tab(self._tab_frames["freeword"])
        self.setup_files_tab(self._tab_frames["files"])
        self._setup_notice_panel(self._tab_frames["notice"])
        self.select_tab("schedule")

    def select_tab(self, key):
        self.notebook.select(self._tab_frames[key])
        self._current_tab = key
        for name, (text, line) in self._tab_widgets.items():
            on = name == key
            text.configure(style="TabOn.TLabel" if on else "Tab.TLabel")
            line.configure(style="TabLineOn.TFrame" if on else "TabLine.TFrame")
        if key == "schedule" and hasattr(self, '_schedule_redraw_pending'):
            self._redraw_schedule_if_pending()
        if key == "notice" and hasattr(self, '_notice_hash'):
            self._mark_notice_seen()
        if hasattr(self, '_schedule_display_mode'):
            self._update_schedule_legend(self._schedule_display_mode)

    def _set_tab_badge(self, key, visible):
        badge = self._tab_badges.get(key)
        if badge is None:
            return
        if visible:
            badge.place(in_=self._tab_widgets[key][0], relx=1.0, x=-14, y=7)
        else:
            badge.place_forget()

    # ---- ステータス行 ----

    def _setup_status_row(self, parent):
        row = ttk.Frame(parent, style="Status.TFrame", padding=(16, 3))
        row.pack(side=tk.BOTTOM, fill=tk.X)
        ttk.Separator(parent, orient=tk.HORIZONTAL).pack(side=tk.BOTTOM, fill=tk.X)
        ttk.Label(row, textvariable=self.status_var, style="Status.TLabel").pack(side=tk.LEFT)
        self.playing_label = ttk.Label(row, text="", style="Status.TLabel")
        self.playing_label.pack(side=tk.LEFT, padx=(16, 0))
        # 過去7日の番組表を出しているときの色の説明
        self.legend_label = ttk.Label(row, text="", style="Status.TLabel")
        self.legend_label.pack(side=tk.LEFT, padx=(16, 0))
        self.output_dir_label = ttk.Label(row, text="", style="Status.TLabel")
        self.output_dir_label.pack(side=tk.RIGHT)
        self._update_status_row()

    def _update_status_row(self):
        if not hasattr(self, 'playing_label'):
            return
        playing = self._playing_station
        self.playing_label.config(text=f"再生中: {playing}" if playing else "")
        self.output_dir_label.config(text=f"保存先: {self.manager.output_dir}")
