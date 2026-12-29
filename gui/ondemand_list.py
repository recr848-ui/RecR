"""NHK聴き逃し（らじる★らじる）の配信中の番組を一覧から選んで保存する画面

番組表に出ない回（番組の一部だけのコーナー、地域局のない県の番組など）も取得できる。
"""

import logging
import threading
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk

logger = logging.getLogger(__name__)

_UNCHECKED = "☐"
_CHECKED = "☑"
_WEEKDAY_JA = "月火水木金土日"


class OndemandListMixin:
    def _open_ondemand_list_dialog(self):
        """聴き逃し一覧を開く。開いている間も、ほかの操作はできる"""
        existing = getattr(self, '_ondemand_dialog', None)
        if existing is not None and existing.winfo_exists():
            self._raise_dialog(existing)
            return existing

        dialog, body, buttons = self._create_dialog("NHK聴き逃し一覧", "NHK聴き逃し一覧", modal=False)
        self._ondemand_dialog = dialog
        programs = []
        shown_programs = {}
        shown_episodes = {}
        episode_cache = {}
        checked = set()

        search_row = ttk.Frame(body)
        search_row.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(search_row, text="番組名で検索").pack(side=tk.LEFT)
        search_var = tk.StringVar()
        ttk.Entry(search_row, textvariable=search_var, width=28).pack(side=tk.LEFT, padx=(8, 16))
        service_var = tk.StringVar(value="")
        for value, label in (("", "すべて"), ("R1", "AM"), ("FM", "FM")):
            ttk.Radiobutton(search_row, text=label, value=value, variable=service_var,
                            command=lambda: show_programs()).pack(side=tk.LEFT, padx=(0, 8))

        lists = ttk.Frame(body)
        lists.pack(fill=tk.BOTH, expand=True)

        def make_tree(columns, selectmode):
            frame = ttk.Frame(lists)
            tree = ttk.Treeview(frame, columns=[c[0] for c in columns], show="headings",
                                height=16, selectmode=selectmode)
            for column, text, width in columns:
                tree.heading(column, text=text, anchor=tk.W)
                tree.column(column, width=width, anchor=tk.W)
            scroll = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=tree.yview)
            tree.configure(yscrollcommand=scroll.set)
            tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            scroll.pack(side=tk.LEFT, fill=tk.Y)
            return frame, tree

        program_frame, program_tree = make_tree(
            (("title", "番組", 290), ("service", "放送波", 70)), "browse")
        program_frame.pack(side=tk.LEFT, fill=tk.Y)
        episode_frame, episode_tree = make_tree(
            (("check", "選択", 50), ("date", "放送日時", 140), ("title", "内容", 340),
             ("closed", "配信終了", 90)), "browse")
        episode_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(12, 0))

        status_var = tk.StringVar(value="番組の一覧を読み込んでいます…")
        ttk.Label(body, textvariable=status_var, style="Sub.TLabel").pack(anchor=tk.W, pady=(8, 0))

        def show_programs():
            keyword = search_var.get().strip()
            service = service_var.get()
            program_tree.delete(*program_tree.get_children())
            shown_programs.clear()
            for program in programs:
                if service and service not in program['radio_broadcast'].split(","):
                    continue
                if not self._ondemand_matches(program, keyword):
                    continue
                item = program_tree.insert("", tk.END, values=(
                    self._ondemand_program_label(program),
                    program['radio_broadcast'].replace("R1", "AM").replace(",", "・"),
                ))
                shown_programs[item] = program
            episode_tree.delete(*episode_tree.get_children())
            shown_episodes.clear()
            if programs:
                status_var.set(f"{len(shown_programs)}番組")

        def show_episodes(program, episodes):
            episode_tree.delete(*episode_tree.get_children())
            shown_episodes.clear()
            for episode in episodes:
                url = episode.get('stream_url')
                if not url:
                    continue
                start = self.radiru_manager.episode_start(episode)
                when = (f"{start.month}/{start.day}({_WEEKDAY_JA[start.weekday()]}) {start:%H:%M}"
                        if start else episode.get('onair_date', ""))
                closed = episode.get('closed_at', "").split("(")[0].split("年")[-1]
                item = episode_tree.insert("", tk.END, values=(
                    _CHECKED if url in checked else _UNCHECKED, when,
                    episode.get('program_title') or program['title'], closed,
                ))
                shown_episodes[item] = (program, episode)
            status_var.set(f"{self._ondemand_program_label(program)}: {len(shown_episodes)}回")

        def selected_program():
            selection = program_tree.selection()
            return shown_programs.get(selection[0]) if selection else None

        def on_program_select(event=None):
            program = selected_program()
            if program is None:
                return
            key = (program['series_site_id'], program['corner_site_id'])
            if key in episode_cache:
                show_episodes(program, episode_cache[key])
                return
            episode_tree.delete(*episode_tree.get_children())
            shown_episodes.clear()
            status_var.set("配信中の回を読み込んでいます…")

            def on_loaded(episodes):
                if episodes is not None:
                    episode_cache[key] = episodes
                # 読み込みを待つ間に別の番組を選んでいたら、表示しない
                if not dialog.winfo_exists() or selected_program() is not program:
                    return
                if episodes is None:
                    status_var.set("読み込めませんでした。通信状況を確認して、選び直してください。")
                else:
                    show_episodes(program, episodes)

            self._ondemand_fetch(
                lambda: self.radiru_manager.fetch_series_episodes(*key), on_loaded)

        def on_episode_click(event):
            item = episode_tree.identify_row(event.y)
            if item:
                toggle(item)

        def toggle(item):
            url = shown_episodes[item][1]['stream_url']
            checked.symmetric_difference_update({url})
            episode_tree.set(item, "check", _CHECKED if url in checked else _UNCHECKED)
            update_button()

        def on_space(event):
            for item in episode_tree.selection():
                toggle(item)

        def update_button():
            download_button.configure(state=tk.NORMAL if checked else tk.DISABLED)

        def on_download():
            # チェックした回は、表示していない番組の分もまとめて保存する
            jobs = []
            for program in programs:
                key = (program['series_site_id'], program['corner_site_id'])
                jobs += [(program, ep) for ep in episode_cache.get(key, [])
                         if ep.get('stream_url') in checked]
            if not jobs or not messagebox.askyesno(
                    "NHK聴き逃し", f"{len(jobs)}件をダウンロードしますか？", parent=dialog):
                return
            added = self._enqueue_ondemand_downloads(jobs)
            checked.clear()
            for item in shown_episodes:
                episode_tree.set(item, "check", _UNCHECKED)
            update_button()
            status_var.set(f"{added}件の取得を始めました。進み具合はメイン画面に出ます。")

        download_button = self._add_dialog_buttons(
            buttons, "選んだ回をダウンロード", on_download, dialog.destroy, cancel_text="閉じる")
        update_button()

        program_tree.bind("<<TreeviewSelect>>", on_program_select)
        episode_tree.bind("<ButtonRelease-1>", on_episode_click)
        episode_tree.bind("<space>", on_space)
        search_var.trace_add("write", lambda *args: show_programs())

        def on_programs_loaded(loaded):
            if not dialog.winfo_exists():
                return
            if not loaded:
                status_var.set("番組の一覧を読み込めませんでした。通信状況を確認して、開き直してください。")
                return
            programs.extend(loaded)
            show_programs()

        self._show_dialog(dialog, scrim=False)
        self._ondemand_fetch(self.radiru_manager.list_programs, on_programs_loaded)
        return dialog

    def _ondemand_fetch(self, fetch, on_done):
        """fetch() を別スレッドで実行し、結果（失敗は None）を on_done に渡す"""
        def worker():
            try:
                result = fetch()
            except Exception:
                logger.exception("NHK聴き逃しの一覧を取得できませんでした")
                result = None
            self.root.after(0, on_done, result)

        threading.Thread(target=worker, daemon=True).start()

    @staticmethod
    def _ondemand_program_label(program):
        corner = program.get('corner_name')
        return f"{program['title']}　{corner}" if corner else program['title']

    def _ondemand_matches(self, program, keyword):
        """全角・半角や大文字・小文字の違いを区別せずに、番組名を検索する"""
        normalize = self.radiru_manager.normalize_title
        return normalize(keyword) in normalize(self._ondemand_program_label(program))

    # ---- 取得（1件ずつ順番に） ----

    def _enqueue_ondemand_downloads(self, jobs):
        """(番組, 回) の一覧を取得待ちに加え、順番に保存する。加えた件数を返す"""
        added = 0
        for program, episode in jobs:
            # 両波の番組は AM として扱う
            station = "NHK AM" if "R1" in program['radio_broadcast'] else "NHK FM"
            start = self.radiru_manager.episode_start(episode)
            ft = start.strftime("%Y%m%d%H%M%S") if start else ""
            title = episode.get('program_title') or self._ondemand_program_label(program)
            # 同じ時刻に始まるコーナーがあるので、配信URLで区別する
            key = f"{station}|radiru|{ft}|{episode['stream_url']}"
            if key in self._active_downloads:
                continue
            self._register_active_download(key, station, ft, title)
            self._ondemand_queue.append((key, station, title, start, program, episode))
            self._active_downloads[key]['waiting'] = True
            added += 1
        self._start_next_ondemand_download()
        self._refresh_active_recordings_panel()
        return added

    def _start_next_ondemand_download(self):
        """取得中のものがなければ、次の1件を始める（停止された分は飛ばす）"""
        if self._ondemand_running:
            return
        while self._ondemand_queue:
            key, station, title, start, program, episode = self._ondemand_queue.pop(0)
            if key not in self._active_downloads:
                continue
            start = start or datetime.now()
            filename = self.manager.build_recording_filename(
                self.filename_pattern_var.get(), station, title, start, "m4a")
            output_path = self.manager.unique_output_path(self.manager.output_dir / filename)
            metadata = {'album': station, 'title': title, 'date': start.strftime("%Y-%m-%d")}
            if episode.get('program_sub_title'):
                metadata['comment'] = episode['program_sub_title']
            if program.get('thumbnail_url'):
                metadata['image_url'] = program['thumbnail_url']

            self._ondemand_running = True
            self._active_downloads[key].update(start_dt=datetime.now(), waiting=False)
            self._refresh_active_recordings_panel()
            threading.Thread(
                target=self._ondemand_queue_worker,
                args=(episode['stream_url'], output_path, metadata, key, station, title),
                daemon=True,
            ).start()
            return

    def _ondemand_queue_worker(self, *args):
        try:
            self._nhk_radiru_download_worker(*args, None)
        finally:
            self.root.after(0, self._on_ondemand_queue_item_done)

    def _on_ondemand_queue_item_done(self):
        self._ondemand_running = False
        self._start_next_ondemand_download()
