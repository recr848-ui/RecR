"""NHKの地域局（らじる★らじる）を局一覧に追加する画面"""

import tkinter as tk
from tkinter import ttk

from utils import nhk_live


class NhkStationsMixin:
    def _open_nhk_stations_dialog(self, parent=None, on_change=None):
        """設定画面のボタン（またはメニュー）から開く: 局一覧に追加するNHKの地域局を選ぶ

        parent: 設定画面から開いたときの設定画面。新しい局の番組表は、進捗の画面と
        重ならないように、設定画面を閉じてから取得する
        on_change: 局一覧を変えたときに呼ぶ関数（引数なし）
        """
        dialog, body, buttons = self._create_dialog("NHKの地域局", "NHKの地域局", parent=parent)
        setting = self.manager.NHK_STATIONS_SETTING
        selected = set(self.manager.load_settings().get(setting) or [])
        from_radiko = set(self.manager.station_mapping)

        ttk.Label(
            body, justify=tk.LEFT,
            text="radikoで聴けない地域のNHKを、らじる★らじるの配信から局一覧に追加します。",
        ).grid(row=0, column=0, columnspan=3, sticky=tk.W, pady=(0, 10))

        station_vars = {}
        for row, (area_name, _) in enumerate(nhk_live.AREAS, start=1):
            ttk.Label(body, text=area_name).grid(row=row, column=0, sticky=tk.W, pady=2)
            for column, label in enumerate(("AM", "FM"), start=1):
                name = nhk_live.station_name(area_name, label)
                by_radiko = name in from_radiko
                var = tk.BooleanVar(value=by_radiko or name in selected)
                ttk.Checkbutton(
                    body, text=f"{label}（radiko）" if by_radiko else label, variable=var,
                    state=tk.DISABLED if by_radiko else tk.NORMAL,
                ).grid(row=row, column=column, sticky=tk.W, padx=(24, 0), pady=2)
                if not by_radiko:
                    station_vars[name] = var

        ttk.Label(
            body, style="Sub.TLabel", justify=tk.LEFT,
            text="（radiko）の局は、もともと局一覧にあります。\n"
                 "予約やキーワードで使っている局は、チェックを外しても一覧に残ります。\n"
                 "公式に公開された仕組みではないため、使えなくなることがあります。",
        ).grid(row=len(nhk_live.AREAS) + 1, column=0, columnspan=3, sticky=tk.W, pady=(10, 0))

        def on_save():
            # 今はradikoにある局の選択は変えずに残す（PCを移動したときのため）
            chosen = (selected & from_radiko) | {n for n, var in station_vars.items() if var.get()}
            dialog.destroy()
            if chosen == selected:
                return
            self.manager.save_settings(
                {setting: [n for n in nhk_live.all_stations() if n in chosen]}
            )
            self._reload_station_lists(fetch=parent is None)
            if parent is not None:
                def fetch_after_close(event):
                    if event.widget is parent:
                        self.root.after(0, self._fetch_missing_schedules)
                parent.bind("<Destroy>", fetch_after_close, add="+")
            if on_change is not None:
                on_change()

        self._add_dialog_buttons(buttons, "保存", on_save, dialog.destroy)
        self._show_dialog(dialog)
        return dialog
