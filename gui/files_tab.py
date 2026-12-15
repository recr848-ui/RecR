"""「録音ファイル」タブ：録音ファイルの一覧・再生・削除"""

import tkinter as tk
from tkinter import ttk, messagebox
from datetime import datetime
import os

from gui import guide_text, recording_info


class FilesTabMixin:
    AUDIO_FILE_EXTENSIONS = {".aac", ".m4a", ".mp3", ".wav"}

    def setup_files_tab(self, parent):
        """「録音ファイル」タブ（保存先フォルダの録音の一覧・再生・削除）"""
        control_frame = ttk.Frame(parent, padding=(16, 12, 16, 10))
        control_frame.pack(fill=tk.X)

        ttk.Button(
            control_frame, text="再生", style="Accent.TButton", command=self._play_selected_file
        ).pack(side=tk.LEFT)
        for text, command in (
            ("フォルダを開く", self._open_output_folder),
            ("保存先を変更", self._change_output_dir),
            ("CMチャプターを付ける", self._add_cm_chapters_to_files),
            ("更新", self._refresh_files_list),
        ):
            ttk.Button(control_frame, text=text, command=command).pack(side=tk.LEFT, padx=(8, 0))
        self.files_delete_button = ttk.Button(
            control_frame, text="削除", style="Danger.TButton", command=self._delete_selected_files
        )
        self.files_delete_button.pack(side=tk.RIGHT)
        self.files_count_label = ttk.Label(control_frame, style="Sub.TLabel")
        self.files_count_label.pack(side=tk.RIGHT, padx=(0, 12))

        # 保存先は画面下のステータス行に出す。ここでは保存先が無いときの案内だけに使う
        self.files_dir_label = ttk.Label(parent, style="Sub.TLabel", padding=(16, 0))

        list_frame = ttk.Frame(parent, padding=(16, 0, 16, 12))
        list_frame.pack(fill=tk.BOTH, expand=True)

        tree = self._create_list_treeview(list_frame, [
            ("datetime", "放送日時", 160),
            ("station", "局", 150),
            ("title", "番組名", 520),
            ("size", "サイズ", 90),
        ], self._play_selected_file)
        self._bind_delete_button(tree, self.files_delete_button)

        self.files_tree = tree
        self._files_row_map = {}
        # サイズ列は「KB」「MB」の表示が混じるため、バイト数で並べ替える。
        # 放送日時の列も表示文字列ではなく日時で比べる
        self._files_row_sizes = {}
        self._files_row_datetimes = {}
        self._recording_info_cache = {}
        tree._sort_keys = {
            "size": lambda item: self._files_row_sizes.get(item, 0),
            "datetime": lambda item: self._files_row_datetimes.get(item, datetime.min),
        }
        self._refresh_files_list()

    def _recording_info(self, path, stat):
        """タグの読み取りは重いので、同じファイル（更新日時・サイズが同じ）は使い回す"""
        key = (path, stat.st_mtime, stat.st_size)
        info = self._recording_info_cache.get(key)
        if info is None:
            info = recording_info.read_recording_info(path, stat)
            self._recording_info_cache[key] = info
        return info

    def _refresh_files_list(self):
        """保存先フォルダ内の音声ファイル一覧を作り直す（音声ファイルのみ表示）"""
        tree = self.files_tree
        view = self._capture_treeview_view(tree, self._files_row_map)
        tree.delete(*tree.get_children())
        self._files_row_map = {}
        self._files_row_sizes = {}
        self._files_row_datetimes = {}

        output_dir = self.manager.output_dir
        self.files_dir_label.configure(text=f"保存先: {output_dir}")
        if not output_dir.exists():
            self.files_count_label.configure(text="保存先のフォルダがありません")
            self._update_delete_button(tree, self.files_delete_button)
            return

        files = [
            f for f in output_dir.iterdir()
            if f.is_file() and f.suffix.lower() in self.AUDIO_FILE_EXTENSIONS
            # 「.」で始まるのはCMチャプター付けの途中の一時ファイル
            and not f.name.startswith(".")
        ]
        files.sort(key=lambda f: f.stat().st_mtime, reverse=True)

        for f in files:
            stat = f.stat()
            info = self._recording_info(f, stat)
            when = info['datetime']
            weekday = self.WEEKDAY_LABELS[when.weekday()]
            when_text = when.strftime(f"%m/%d({weekday}) %H:%M" if info['has_time'] else f"%m/%d({weekday})")
            size_kb = stat.st_size / 1024
            size_text = f"{size_kb / 1024:.1f} MB" if size_kb >= 1024 else f"{size_kb:.0f} KB"
            item_id = tree.insert("", tk.END, values=(
                when_text, guide_text.clean(info['station']), guide_text.clean(info['title']), size_text
            ))
            self._files_row_map[item_id] = f
            self._files_row_sizes[item_id] = stat.st_size
            self._files_row_datetimes[item_id] = when
        self._restore_treeview_view(tree, self._files_row_map, view)
        self.files_count_label.configure(text=f"{len(files)}件の録音")
        self._update_delete_button(tree, self.files_delete_button)

    def _get_selected_files(self):
        """ファイル一覧で選択中の行に対応するパスを全て取得する（未選択なら空リスト）"""
        selection = self.files_tree.selection()
        if not selection:
            messagebox.showinfo("録音ファイル", "ファイルを選択してください。")
            return []
        return [self._files_row_map[item_id] for item_id in selection if item_id in self._files_row_map]

    def _play_selected_file(self):
        """選択中のファイルをOSの既定アプリで再生する（1件ずつ）"""
        files = self._get_selected_files()
        if not files:
            return
        if len(files) > 1:
            messagebox.showinfo("録音ファイル", "再生は1件ずつ選択して行ってください。")
            return
        if not files[0].exists():
            messagebox.showerror("録音ファイル", "ファイルが見つかりません。")
            self._refresh_files_list()
            return
        os.startfile(str(files[0]))

    # 更新されてからこの秒数が経っていないファイルは、録音中かもしれないので対象にしない
    CM_CHAPTER_MIN_IDLE_SECONDS = 60

    def _add_cm_chapters_to_files(self):
        """選択中のファイル（未選択なら保存先フォルダの m4a すべて）にCMチャプターを付ける"""
        selection = self.files_tree.selection()
        if selection:
            files = [self._files_row_map[i] for i in selection if i in self._files_row_map]
        else:
            files = list(self._files_row_map.values())
        now = datetime.now().timestamp()
        targets = [
            f for f in files
            if f.suffix.lower() == ".m4a" and f.exists()
            and now - f.stat().st_mtime >= self.CM_CHAPTER_MIN_IDLE_SECONDS
        ]
        if not targets:
            messagebox.showinfo(
                "CMチャプター", "CMチャプターを付けられるのは m4a のファイルだけです（録音中のものは除きます）。"
            )
            return
        scope = f"選択した{len(targets)}件" if selection else f"保存先フォルダの m4a ファイル{len(targets)}件すべて"
        if not messagebox.askyesno(
            "CMチャプター",
            f"{scope}にCMチャプターを付けますか？\n\n"
            "音声はそのままで、チャプターの情報だけを書き込みます（元のファイルを置き換えます）。\n"
            "CMの判定には、その局の前後の日の指紋（「設定」→「CMフィンガープリント取得」で集めたもの）を使います。\n"
            "1件あたり数十秒かかり、1件ずつ順に処理します。進み具合は「CMフィンガープリント取得」の画面で確認できます。"
        ):
            return
        for f in targets:
            self.cm_chapterer.request(f, "手動")

    def _delete_selected_files(self):
        """選択中のファイルを削除する"""
        files = self._get_selected_files()
        if not files:
            return
        if len(files) == 1:
            message = f"「{files[0].name}」を削除しますか？\n（この操作は取り消せません）"
        else:
            message = f"選択した{len(files)}件のファイルを削除しますか？\n（この操作は取り消せません）"
        if not messagebox.askyesno("ファイルの削除", message):
            return
        for f in files:
            try:
                f.unlink()
            except OSError as e:
                messagebox.showerror("ファイルの削除", f"「{f.name}」を削除できませんでした。\n{e}")
        self._refresh_files_list()
