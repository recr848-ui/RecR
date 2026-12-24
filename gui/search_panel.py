"""番組表タブの番組検索（番組表の場所に出す検索画面）"""

import tkinter as tk
from tkinter import ttk
from datetime import datetime

from gui import guide_text
from utils import reservation_logic
from utils.radiko_manager import keyword_matches


class SearchPanelMixin:
    def open_search(self, keyword=None):
        """番組表の場所に検索画面を出す。keywordがあればその言葉ですぐ検索する"""
        if not self._search_panel_visible:
            self._search_panel_visible = True
            self._grid_container.pack_forget()
            self.search_panel.pack(fill=tk.BOTH, expand=True)
        if keyword is not None:
            self.search_var.set(keyword)
            self.perform_search()
        self.search_entry.focus_set()

    def close_search(self):
        """検索画面を閉じて番組表に戻る"""
        if not self._search_panel_visible:
            return
        self._search_panel_visible = False
        self.search_panel.pack_forget()
        # 右上の検索欄は空に戻し、薄い字の「番組を検索」を出す
        self._search_placeholder_shown = False
        self.guide_search_var.set("")
        if self.root.focus_get() is not self.guide_search_entry:
            self._show_search_placeholder()
        self._grid_container.pack(fill=tk.BOTH, expand=True, padx=(16, 4), pady=(0, 4))

    def toggle_search_panel(self):
        if self._search_panel_visible:
            self.close_search()
        else:
            self.open_search()

    def setup_search_panel(self, parent):
        """検索画面（キーワード・対象局・検索結果）をセットアップ"""
        keyword_frame = ttk.Frame(parent)
        keyword_frame.pack(fill=tk.X)

        ttk.Label(keyword_frame, text="キーワード:").pack(side=tk.LEFT)
        self.search_var = tk.StringVar()
        search_entry = ttk.Entry(keyword_frame, textvariable=self.search_var, width=36)
        search_entry.pack(side=tk.LEFT, padx=(8, 10), ipady=2)
        search_entry.bind("<Return>", lambda e: self.perform_search())
        self.search_entry = search_entry

        ttk.Button(
            keyword_frame, text="検索", style="Accent.TButton", width=8, command=self.perform_search
        ).pack(side=tk.LEFT)
        ttk.Button(
            keyword_frame, text="× 検索を閉じる", command=self.close_search
        ).pack(side=tk.RIGHT)

        # 対象局
        ttk.Label(parent, text="対象局", style="Heading.TLabel").pack(anchor=tk.W, pady=(14, 2))
        ttk.Separator(parent, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=(0, 8))
        button_row = ttk.Frame(parent)
        button_row.pack(fill=tk.X, anchor=tk.W)
        ttk.Button(
            button_row, text="全選択", command=lambda: self._set_all_search_stations(True)
        ).pack(side=tk.LEFT)
        ttk.Button(
            button_row, text="全解除", command=lambda: self._set_all_search_stations(False)
        ).pack(side=tk.LEFT, padx=8)

        self.search_station_grid = ttk.Frame(parent)
        self.search_station_grid.pack(fill=tk.X, pady=(8, 0))
        self.search_station_vars = {}
        self._build_search_station_checkboxes()

        # 検索結果
        ttk.Label(parent, text="検索結果", style="Heading.TLabel").pack(anchor=tk.W, pady=(14, 2))
        ttk.Separator(parent, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=(0, 8))
        results_frame = ttk.Frame(parent)
        results_frame.pack(fill=tk.BOTH, expand=True)

        columns = ("station", "date", "time", "title", "pfm")
        self.search_results_tree = ttk.Treeview(
            results_frame, columns=columns, show="headings", height=6
        )
        for column, text, width in (
            ("station", "局", 140), ("date", "日付", 90), ("time", "時刻", 110),
            ("title", "番組名", 420), ("pfm", "出演者", 240),
        ):
            self.search_results_tree.heading(column, text=text, anchor=tk.W)
            self.search_results_tree.column(column, width=width, anchor=tk.W)

        results_scroll = ttk.Scrollbar(
            results_frame, orient=tk.VERTICAL, command=self.search_results_tree.yview
        )
        self.search_results_tree.configure(yscrollcommand=results_scroll.set)
        self.search_results_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        results_scroll.pack(side=tk.LEFT, fill=tk.Y)

        self.search_results_tree.bind("<<TreeviewSelect>>", self._on_search_result_select)
        self._search_result_map = {}

    def _build_search_station_checkboxes(self):
        """対象局のチェックボックスを今の局一覧で作り直す（エリアが変わったときにも呼ぶ）

        前からある局はチェック状態を引き継ぎ、新しく加わった局はチェックありにする
        """
        previous = {station: var.get() for station, var in self.search_station_vars.items()}
        for child in self.search_station_grid.winfo_children():
            child.destroy()
        self.search_station_vars = {}
        columns = 5
        for i, station in enumerate(self.manager.get_stations()):
            var = tk.BooleanVar(value=previous.get(station, True))
            self.search_station_vars[station] = var
            ttk.Checkbutton(
                self.search_station_grid, text=station, variable=var
            ).grid(row=i // columns, column=i % columns, sticky=tk.W, padx=(0, 12), pady=3)
        for column in range(columns):
            self.search_station_grid.columnconfigure(column, weight=1, uniform="station")

    def _set_all_search_stations(self, checked):
        for var in self.search_station_vars.values():
            var.set(checked)

    def perform_search(self):
        """キーワード・対象局チェックボックスに従って番組を検索し、結果一覧を更新する"""
        keyword = self.search_var.get().strip().lower()
        self.search_results_tree.delete(*self.search_results_tree.get_children())
        self._search_result_map = {}

        if not keyword:
            return

        today_iso = reservation_logic.broadcast_date(datetime.now()).isoformat()
        selected_stations = [
            station for station, var in self.search_station_vars.items() if var.get()
        ]

        for station in selected_stations:
            cached = self.manager.load_cached_schedule(station) or []
            for program in cached:
                if program.get('date_iso') and program['date_iso'] < today_iso:
                    continue
                haystack = " ".join([
                    program.get('title') or '',
                    program.get('desc') or '',
                    program.get('pfm') or ''
                ]).lower()
                if not keyword_matches(keyword, haystack):
                    continue

                item_id = self.search_results_tree.insert(
                    "", tk.END,
                    values=(
                        station,
                        program.get('date', ''),
                        f"{program['start']}-{program['end']}",
                        guide_text.clean(program.get('title')),
                        guide_text.clean(program.get('pfm'))
                    )
                )
                self._search_result_map[item_id] = (station, program)

    def _on_search_result_select(self, event=None):
        selection = self.search_results_tree.selection()
        if not selection:
            return
        station, program = self._search_result_map[selection[0]]
        self._jump_to_program(station, program)
