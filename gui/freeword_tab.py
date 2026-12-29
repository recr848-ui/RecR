"""「フリーワード」タブ：キーワード一覧と登録ダイアログ"""

import tkinter as tk
from tkinter import ttk, messagebox

from gui import guide_text
from utils import nhk_live

from utils.radiko_manager import (
    WEEKDAY_LABELS, describe_freeword_conditions, freeword_exclusion_reason, parse_hhmm,
)


class FreewordTabMixin:
    def setup_freeword_tab(self, parent):
        """「キーワード」タブ（キーワードの一覧・追加・編集・削除）

        登録したキーワードは、番組表の取得・更新のたびに対象局の番組と自動的に
        照合され、一致した未来の番組が「予約」タブへ1回のみの予約として
        自動登録される。
        """
        control_frame = ttk.Frame(parent, padding=(16, 12, 16, 10))
        control_frame.pack(fill=tk.X)

        ttk.Button(
            control_frame, text="新規キーワード", style="Accent.TButton", command=self._open_freeword_dialog
        ).pack(side=tk.LEFT)
        for text, command in (
            ("編集", self._edit_selected_freeword),
            ("有効にする", lambda: self._set_selected_freewords_enabled(True)),
            ("無効にする", lambda: self._set_selected_freewords_enabled(False)),
        ):
            ttk.Button(control_frame, text=text, command=command).pack(side=tk.LEFT, padx=(8, 0))
        self.freeword_delete_button = ttk.Button(
            control_frame, text="削除", style="Danger.TButton", command=self._delete_selected_freeword
        )
        self.freeword_delete_button.pack(side=tk.RIGHT)
        # 番組表を取るたびに照合し、一致した番組を「予約」タブに自動で入れる
        ttk.Label(control_frame, text="一致した番組を自動で予約します", style="Sub.TLabel").pack(
            side=tk.RIGHT, padx=(0, 12)
        )

        list_frame = ttk.Frame(parent, padding=(16, 0, 16, 12))
        list_frame.pack(fill=tk.BOTH, expand=True)

        tree = self._create_list_treeview(list_frame, [
            ("enabled", "有効", 70),
            ("keyword", "キーワード", 320),
            ("conditions", "条件", 240),
            ("stations", "対象局", 480),
        ], self._edit_selected_freeword)
        self._bind_delete_button(tree, self.freeword_delete_button)

        self.freeword_tree = tree
        self._apply_list_theme()
        self._freeword_row_map = {}
        self._refresh_freeword_list()

    def _refresh_freeword_list(self):
        """フリーワードの一覧表示をマネージャー側の最新データで作り直す"""
        tree = self.freeword_tree
        view = self._capture_treeview_view(tree, self._freeword_row_map)
        tree.delete(*tree.get_children())
        self._freeword_row_map = {}

        for fw in self.manager.load_freewords():
            enabled = fw.get('enabled', True)
            item_id = tree.insert(
                "", tk.END,
                values=(
                    "オン" if enabled else "オフ",
                    fw.get('keyword', ''),
                    describe_freeword_conditions(fw) or "—",
                    "、".join(fw.get('stations', [])),
                ),
                tags=() if enabled else ("disabled",),
            )
            self._freeword_row_map[item_id] = fw.get('id')
        self._restore_treeview_view(tree, self._freeword_row_map, view)
        self._update_delete_button(tree, self.freeword_delete_button)

    def _get_selected_freewords(self):
        """フリーワード一覧で選択中の行に対応するデータを全て取得する（未選択なら空リスト）"""
        selection = self.freeword_tree.selection()
        if not selection:
            messagebox.showinfo("フリーワード", "キーワードを選択してください。")
            return []
        freewords = []
        for item_id in selection:
            freeword = self.manager.get_freeword(self._freeword_row_map.get(item_id))
            if freeword:
                freewords.append(freeword)
        return freewords

    def _edit_selected_freeword(self):
        freewords = self._get_selected_freewords()
        if not freewords:
            return
        if len(freewords) > 1:
            messagebox.showinfo("フリーワード", "編集は1件ずつ選択して行ってください。")
            return
        self._open_freeword_dialog(existing=freewords[0])

    def _delete_selected_freeword(self):
        freewords = self._get_selected_freewords()
        if not freewords:
            return
        if len(freewords) == 1:
            message = f"キーワード「{freewords[0].get('keyword')}」を削除しますか？\n" \
                      "（既に自動作成された予約は削除されません）"
        else:
            message = f"選択した{len(freewords)}件のキーワードを削除しますか？\n" \
                      "（既に自動作成された予約は削除されません）"
        if not messagebox.askyesno("キーワードの削除", message):
            return
        for freeword in freewords:
            self.manager.delete_freeword(freeword['id'])
        self._refresh_freeword_list()

    def _set_selected_freewords_enabled(self, enabled):
        """選択中のキーワードすべてを有効/無効に一括変更する"""
        freewords = self._get_selected_freewords()
        if not freewords:
            return
        for freeword in freewords:
            self.manager.update_freeword(freeword['id'], {'enabled': enabled})
        self._refresh_freeword_list()
        if enabled:
            self._rescan_freewords_against_cache(freewords)

    def _rescan_freewords_against_cache(self, freewords):
        """指定したフリーワードの対象局について、キャッシュ済み番組表と即座に
        照合し直す（次回の番組表取得を待たずに反映するため）。一致した番組があれば
        予約録音タブへ自動登録し、一覧を更新する。
        """
        stations = {s for fw in freewords for s in fw.get('stations', [])}
        created_total = []
        for station in stations:
            cached = self.manager.load_cached_schedule(station)
            if cached:
                created_total.extend(self.manager.scan_freewords_for_station(station, cached))
        if created_total:
            self._refresh_reservation_list()

    def _open_freeword_dialog(self, existing=None):
        """フリーワードの新規追加・編集ダイアログを開く"""
        heading = "キーワードの編集" if existing else "新規キーワード"
        dialog, frame, buttons = self._create_dialog(heading, heading)
        frame.columnconfigure(0, minsize=110)
        frame.columnconfigure(1, weight=1)

        data = existing or {}
        row = 0

        ttk.Label(frame, text="キーワード：").grid(row=row, column=0, sticky=tk.W, pady=4)
        keyword_var = tk.StringVar(value=data.get('keyword', ''))
        ttk.Entry(frame, textvariable=keyword_var, width=52).grid(
            row=row, column=1, sticky=tk.W, pady=4
        )
        row += 1

        ttk.Label(
            frame, text="番組名・概要・出演者のいずれかに部分一致した番組を自動予約します。",
            style="Sub.TLabel"
        ).grid(row=row, column=0, columnspan=2, sticky=tk.W, pady=(2, 0))
        row += 1

        self._add_dialog_section(frame, "対象局", row=row)
        row += 1
        stations_frame = ttk.Frame(frame)
        stations_frame.grid(row=row, column=0, columnspan=2, sticky=tk.EW)
        row += 1

        button_row = ttk.Frame(stations_frame)
        button_row.pack(fill=tk.X, anchor=tk.W)
        station_vars = {}
        ttk.Button(
            button_row, text="全選択",
            command=lambda: [v.set(True) for v in station_vars.values()]
        ).pack(side=tk.LEFT)
        ttk.Button(
            button_row, text="全解除",
            command=lambda: [v.set(False) for v in station_vars.values()]
        ).pack(side=tk.LEFT, padx=(8, 0))

        checkbox_grid = ttk.Frame(stations_frame)
        checkbox_grid.pack(fill=tk.X, pady=(8, 0))

        selected_stations = set(data.get('stations', []))
        columns = 5
        stations = self.manager.get_stations()
        # 無効にしたキーワードだけが使っているNHKの地域局も、保存で消えないように出す
        stations += [s for s in nhk_live.all_stations() if s in selected_stations and s not in stations]
        for i, station in enumerate(stations):
            # 新しいキーワードでは、追加したNHKの地域局は外しておく
            # （全国放送の番組が、地域の数だけ予約されないように）
            var = tk.BooleanVar(
                value=(station in selected_stations) if existing
                else station in self.manager.station_mapping
            )
            station_vars[station] = var
            ttk.Checkbutton(
                checkbox_grid, text=station, variable=var
            ).grid(row=i // columns, column=i % columns, sticky=tk.W, padx=(0, 24), pady=2)

        self._add_dialog_section(frame, "条件", row=row)
        row += 1
        conditions_frame = ttk.Frame(frame)
        conditions_frame.grid(row=row, column=0, columnspan=2, sticky=tk.EW)
        row += 1

        # 新しく登録するキーワードは再放送を除くのが既定。登録済みのキーワードは、
        # この項目が無い（＝以前の版で登録した）なら除かない（動作を変えない）
        exclude_rerun_var = tk.BooleanVar(value=data.get('exclude_rerun', False) if existing else True)
        ttk.Checkbutton(
            conditions_frame, text="再放送は録音しない", variable=exclude_rerun_var
        ).grid(row=0, column=0, columnspan=2, sticky=tk.W)
        ttk.Label(
            conditions_frame,
            text="番組名に（再）［再放送］(REPEAT)などが付く番組と、NHKの「選」「アンコール」"
                 "「アーカイブ」を除きます。\n番組名に印の無い再放送は、曜日・時間帯で除いてください。",
            style="Sub.TLabel", wraplength=720
        ).grid(row=1, column=0, columnspan=2, sticky=tk.W, pady=(2, 8))

        saved_weekdays = data.get('weekdays')
        weekday_on_var = tk.BooleanVar(value=saved_weekdays is not None)
        weekday_vars = [
            tk.BooleanVar(value=(d in saved_weekdays) if saved_weekdays is not None else d < 5)
            for d in range(7)
        ]
        weekday_row = ttk.Frame(conditions_frame)
        weekday_row.grid(row=2, column=1, sticky=tk.W)
        weekday_checks = [
            ttk.Checkbutton(weekday_row, text=WEEKDAY_LABELS[d], variable=weekday_vars[d])
            for d in range(7)
        ]
        for check in weekday_checks:
            check.pack(side=tk.LEFT, padx=(0, 4))
        ttk.Checkbutton(
            conditions_frame, text="曜日を指定", variable=weekday_on_var,
            command=lambda: update_condition_states()
        ).grid(row=2, column=0, sticky=tk.W, pady=2)

        time_on_var = tk.BooleanVar(value=bool(data.get('time_from') and data.get('time_to')))
        time_from_var = tk.StringVar(value=data.get('time_from') or "05:00")
        time_to_var = tk.StringVar(value=data.get('time_to') or "24:00")
        time_row = ttk.Frame(conditions_frame)
        time_row.grid(row=3, column=1, sticky=tk.W)
        time_from_entry = ttk.Entry(time_row, textvariable=time_from_var, width=6)
        time_from_entry.pack(side=tk.LEFT)
        ttk.Label(time_row, text="〜").pack(side=tk.LEFT, padx=3)
        time_to_entry = ttk.Entry(time_row, textvariable=time_to_var, width=6)
        time_to_entry.pack(side=tk.LEFT)
        ttk.Label(
            time_row, text="に始まる番組（22:00〜03:00 のように日付をまたいでも可）",
            style="Sub.TLabel"
        ).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Checkbutton(
            conditions_frame, text="時間帯を指定", variable=time_on_var,
            command=lambda: update_condition_states()
        ).grid(row=3, column=0, sticky=tk.W, pady=2)
        ttk.Label(
            conditions_frame,
            text="曜日は radiko の番組表と同じく朝5時で切り替えます（深夜1時の番組は前の日の曜日）。",
            style="Sub.TLabel", wraplength=720
        ).grid(row=4, column=0, columnspan=2, sticky=tk.W, pady=(4, 0))
        ttk.Label(conditions_frame, text="除外ワード：").grid(row=5, column=0, sticky=tk.W, pady=(8, 2))
        exclude_words_var = tk.StringVar(value=data.get('exclude_words', ''))
        ttk.Entry(conditions_frame, textvariable=exclude_words_var, width=52).grid(
            row=5, column=1, sticky=tk.W, pady=(8, 2)
        )
        ttk.Label(
            conditions_frame,
            text="番組名・概要・出演者のいずれかに含む番組を除きます。空白で区切ると、どれか1つでも含めば除きます。",
            style="Sub.TLabel", wraplength=720
        ).grid(row=6, column=0, columnspan=2, sticky=tk.W)
        ttk.Label(conditions_frame, text="マージン：").grid(row=7, column=0, sticky=tk.W, pady=(8, 2))
        margin_frame, read_margins = self._create_margin_selectors(conditions_frame, data)
        margin_frame.grid(row=7, column=1, sticky=tk.W, pady=(8, 2))
        conditions_frame.columnconfigure(0, minsize=110)

        def update_condition_states():
            weekday_state = "normal" if weekday_on_var.get() else "disabled"
            for check in weekday_checks:
                check.configure(state=weekday_state)
            time_state = "normal" if time_on_var.get() else "disabled"
            time_from_entry.configure(state=time_state)
            time_to_entry.configure(state=time_state)

        update_condition_states()

        def read_conditions():
            """ダイアログの条件を保存用の値にする。入力に誤りがあれば (None, エラー文)"""
            conditions = {'exclude_rerun': exclude_rerun_var.get(),
                          'exclude_words': exclude_words_var.get().strip(),
                          'weekdays': None, 'time_from': '', 'time_to': ''}
            if weekday_on_var.get():
                days = [d for d in range(7) if weekday_vars[d].get()]
                if not days:
                    return None, "曜日を1つ以上選択してください"
                conditions['weekdays'] = days
            if time_on_var.get():
                minutes = [parse_hhmm(time_from_var.get()), parse_hhmm(time_to_var.get())]
                if None in minutes:
                    return None, "時間帯は 05:00 のように「時:分」で入力してください（00:00〜24:00）"
                if minutes[0] % (24 * 60) == minutes[1] % (24 * 60):
                    return None, "時間帯の始まりと終わりが同じです"
                conditions['time_from'], conditions['time_to'] = (
                    f"{m // 60:02d}:{m % 60:02d}" for m in minutes
                )
            return conditions, None

        preview_frame = ttk.Frame(frame)
        preview_frame.grid(row=row, column=0, columnspan=2, sticky=tk.NSEW, pady=(14, 0))
        frame.rowconfigure(row, weight=1)
        row += 1

        preview_top = ttk.Frame(preview_frame)
        preview_top.pack(fill=tk.X)
        ttk.Button(
            preview_top, text="対象番組を確認", command=lambda: run_preview()
        ).pack(side=tk.LEFT)
        preview_status_var = tk.StringVar(value="キーワードと対象局を指定して「対象番組を確認」を押してください")
        ttk.Label(preview_top, textvariable=preview_status_var).pack(
            side=tk.LEFT, padx=(10, 0)
        )

        preview_columns = ("station", "date", "time", "title", "pfm", "note")
        preview_tree = ttk.Treeview(
            preview_frame, columns=preview_columns, show="headings", height=5,
            style="Compact.Treeview"
        )
        preview_tree.heading("station", text="局")
        preview_tree.heading("date", text="日付")
        preview_tree.heading("time", text="時刻")
        preview_tree.heading("title", text="番組名")
        preview_tree.heading("pfm", text="出演者")
        preview_tree.heading("note", text="除外")
        preview_tree.column("station", width=120, anchor=tk.W)
        preview_tree.column("date", width=80, anchor=tk.W)
        preview_tree.column("time", width=95, anchor=tk.W)
        preview_tree.column("title", width=300, anchor=tk.W)
        preview_tree.column("pfm", width=170, anchor=tk.W)
        preview_tree.column("note", width=90, anchor=tk.W)
        for column in preview_columns:
            preview_tree.heading(column, anchor=tk.W)
        preview_tree.tag_configure("excluded", foreground=self.colors["sub"])
        preview_scroll = ttk.Scrollbar(
            preview_frame, orient=tk.VERTICAL, command=preview_tree.yview
        )
        preview_tree.configure(yscrollcommand=preview_scroll.set)
        preview_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, pady=(8, 0))
        preview_scroll.pack(side=tk.LEFT, fill=tk.Y, pady=(8, 0))

        def run_preview():
            preview_tree.delete(*preview_tree.get_children())
            keyword = keyword_var.get().strip()
            stations = [s for s, v in station_vars.items() if v.get()]
            if not keyword or not stations:
                preview_status_var.set("キーワードと対象局を指定して「対象番組を確認」を押してください")
                return

            conditions, error = read_conditions()
            if error:
                preview_status_var.set(error)
                return

            matches = self.manager.search_cached_programs_by_keyword(keyword, stations)
            # 条件で除く番組も、理由を付けて灰色で下にまとめて出す（判定を確かめられるように）
            rows = [
                (station, program, freeword_exclusion_reason(conditions, station, program))
                for station, program in matches
            ]
            rows.sort(key=lambda r: r[2] is not None)
            for station, program, reason in rows:
                preview_tree.insert(
                    "", tk.END,
                    values=(
                        station,
                        program.get('date', ''),
                        f"{program.get('start', '')}-{program.get('end', '')}",
                        guide_text.clean(program.get('title', '')),
                        guide_text.clean(program.get('pfm', '')),
                        reason or '',
                    ),
                    tags=("excluded",) if reason else ()
                )
            excluded = sum(1 for r in rows if r[2])
            note = f"、条件で除外{excluded}件は灰色" if excluded else ""
            preview_status_var.set(
                f"{len(rows) - excluded}件ヒット{note}（今後放送予定のもののみ。番組表未取得の局は対象外）"
            )

        def on_save():
            keyword = keyword_var.get().strip()
            if not keyword:
                messagebox.showerror("エラー", "キーワードを入力してください", parent=dialog)
                return
            stations = [s for s, v in station_vars.items() if v.get()]
            if not stations:
                messagebox.showerror("エラー", "対象局を1つ以上選択してください", parent=dialog)
                return

            conditions, error = read_conditions()
            if error:
                messagebox.showerror("エラー", error, parent=dialog)
                return

            new_data = {'keyword': keyword, 'stations': stations, **conditions, **read_margins()}
            if existing:
                self.manager.update_freeword(existing['id'], new_data)
                freeword = self.manager.get_freeword(existing['id'])
            else:
                freeword = self.manager.add_freeword(new_data)
            self._refresh_freeword_list()
            dialog.destroy()
            if freeword.get('enabled', True):
                self._rescan_freewords_against_cache([freeword])

        self._add_dialog_buttons(buttons, "保存", on_save, dialog.destroy)
        self._show_dialog(dialog)
