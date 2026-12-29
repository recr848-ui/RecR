"""メニューバーと各種設定（テーマ・保存先・番組表取得など）の変更"""

import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from pathlib import Path
import json
import logging
import os
import webbrowser

from gui import theme
from utils.settings_import import clean_import, is_network_path

logger = logging.getLogger(__name__)


class SettingsMenuMixin:
    def _on_filename_pattern_changed(self):
        """録音ファイル名の形式切り替え時: 設定を保存する"""
        self.manager.save_settings({'recording_filename_pattern': self.filename_pattern_var.get()})

    def setup_menu(self):
        """ウィンドウ上部のメニューバーをセットアップ"""
        menubar = tk.Menu(self.root)

        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="終了", command=self.quit_app)
        menubar.add_cascade(label="ファイル", menu=file_menu)

        schedule_menu = tk.Menu(menubar, tearoff=0)
        schedule_menu.add_command(label="番組表を一括更新", command=self._bulk_refresh_schedules)
        menubar.add_cascade(label="番組表", menu=schedule_menu)

        # 設定はすべて設定画面にまとめた（イコライザー表示も。テーマは上部バー）
        settings_menu = tk.Menu(menubar, tearoff=0)
        settings_menu.add_command(label="設定...", command=self._open_settings_dialog)
        settings_menu.add_command(label="CMフィンガープリント取得...", command=self._open_cm_fp_dialog)
        settings_menu.add_command(label="NHKの地域局...", command=self._open_nhk_stations_dialog)
        menubar.add_cascade(label="設定", menu=settings_menu)

        help_menu = tk.Menu(menubar, tearoff=0)
        help_menu.add_command(label="ヘルプ", command=lambda: webbrowser.open(self.HELP_URL))
        help_menu.add_command(label="バージョン情報", command=self._show_version)
        menubar.add_cascade(label="ヘルプ", menu=help_menu)

        self.root.config(menu=menubar)

        # tk.Menuはttkテーマの管理外のため、テーマ切り替え時に自前で配色し直せるよう
        # 全メニューを保持しておく（_apply_menu_theme参照）
        self._menus = [menubar, file_menu, schedule_menu, settings_menu, help_menu]
        self._apply_menu_theme()

    def _show_version(self):
        """メニュー「ヘルプ」→「バージョン情報」: 版数を表示する"""
        messagebox.showinfo("バージョン情報", f"RecR Ver{self.APP_VERSION}")

    def _on_theme_changed(self):
        """テーマ（モダン/レトロ）切り替え時: スタイルを反映し、ttk以外の部品も塗り直す"""
        name = theme.normalize_name(self.theme_var.get())
        self.theme_var.set(name)
        # 旧版の 'theme'（light/dark）は残し、別の項目に保存する。旧版に戻しても起動できるように
        self.manager.save_settings({'ui_theme': name})
        self._apply_theme()
        self.display_schedule(self._current_programs, mode=self.schedule_mode_var.get())

    def _apply_theme(self):
        """今のテーマを、ttkスタイルと、テーマの管理外の部品（メニュー・キャンバス・テキスト）に反映する"""
        self.colors = theme.apply(self.root, self.theme_var.get())
        theme.refresh_combobox_lists(self.root, self.colors)
        if hasattr(self, 'schedule_canvas'):
            self._apply_canvas_theme()
        self._apply_menu_theme()
        self._apply_notice_theme()
        if hasattr(self, 'top_bar'):
            self._apply_top_bar_theme()
        self._apply_list_theme()

    def _apply_canvas_theme(self):
        """ttkテーマの管理外であるtk.Canvasの背景色を、現在のテーマに合わせて更新する"""
        colors = self._get_schedule_colors()
        self.schedule_canvas.configure(background=colors['bg'])
        self.day_header_frame.configure(background=colors['bg'])

    def _get_menu_colors(self):
        """現在のテーマに応じたメニューの配色を返す

        tk.Menu（ネイティブメニュー）はttkテーマの管理外なので、テーマ切り替え時に
        自前で配色し直す必要がある。selectcolor はチェックボタン/ラジオボタン項目の
        印そのものの色で、背景と同化しないよう必ず指定する。
        """
        return theme.menu_colors(self.colors)

    def _apply_menu_theme(self):
        """setup_menuで作成した全てのtk.Menuに、現在のテーマの配色を反映し直す"""
        colors = self._get_menu_colors()
        for menu in getattr(self, '_menus', []):
            menu.configure(**colors)

    def _apply_schedule_font_size(self):
        """番組表の文字サイズ設定（小/中/大）を、フォントオブジェクトと
        グリッドの縦方向の拡大率（PIXELS_PER_MINUTE）に反映する。

        再描画は行わないので、呼び出し側で必要に応じてdisplay_scheduleを呼ぶこと。
        タイトル・概要・時刻目盛・日付ヘッダーの文字サイズは「小」を基準に同じ
        ポイント数だけ引き上げ、縦の拡大率はタイトルの文字サイズに比例させることで、
        文字を大きくしても番組枠からはみ出しにくくしている。
        """
        delta = self.SCHEDULE_FONT_SIZE_DELTA.get(self.schedule_font_size_var.get(), 0)
        self._schedule_font_size_key = delta
        title_size = self.SCHEDULE_BASE_TITLE_SIZE + delta
        self.schedule_title_font.configure(size=title_size)
        self.schedule_title_link_font.configure(size=title_size)
        self.schedule_desc_font.configure(size=self.SCHEDULE_BASE_DESC_SIZE + delta)
        self._schedule_hour_label_size = self.SCHEDULE_BASE_HOUR_LABEL_SIZE + delta
        self._schedule_date_header_size = self.SCHEDULE_BASE_DATE_HEADER_SIZE + delta
        self.PIXELS_PER_MINUTE = (
            self.SCHEDULE_BASE_PIXELS_PER_MINUTE * title_size / self.SCHEDULE_BASE_TITLE_SIZE
        )

    def _on_schedule_font_size_changed(self):
        """番組表の文字サイズ設定切り替え時: 設定を保存し、フォント・グリッドを再構築する"""
        self.manager.save_settings({'schedule_font_size': self.schedule_font_size_var.get()})
        if hasattr(self, 'schedule_font_label_var'):
            self.schedule_font_label_var.set(self.FONT_SIZE_LABELS[self.schedule_font_size_var.get()])
        self._apply_schedule_font_size()
        self.display_schedule(self._current_programs, mode=self.schedule_mode_var.get())

    def _get_schedule_colors(self):
        """現在のテーマに応じた番組表グリッドの配色を返す"""
        c = self.colors
        return {
            'bg': c['bg'],
            'hour_line': c['line'],
            'day_line': c['line'],
            'time_label': c['sub'],
            'future_fill': c['panel'],
            'future_outline': c['line'],
            'past_fill': c['past_fill'],
            'past_outline': c['past_outline'],
            # タイムフリーモードで、当日中のまだ放送されていない番組用
            'unavailable_fill': c['unaired_fill'],
            'unavailable_outline': c['unaired_outline'],
            'reserved_outline': c['accent'],
            # NHK番組のタイムフリー表示時、NHK聴き逃しインデックスに
            # 登録済み（ダウンロードできる見込みが高い）かどうかの区別用
            'radiru_available_outline': c['radiru_outline'],
            'radiru_unavailable_outline': c['past_outline'],
            'title': c['fg'],
            'title_link': c['link'],
            'desc': c['sub'],
            'highlight': c['rec'],
            'tooltip_bg': c['panel'],
            'tooltip_border': c['accent'],
            'tooltip_time': c['accent'],
            'reserved_fill': c['sel'],
            'today': c['accent'],
            'now_line': c['rec'],
            'radiru_mark_fill': c['radiru_mark_fill'],
        }

    def _open_output_folder(self):
        """録音ファイルの保存先フォルダをエクスプローラーで開く"""
        output_dir = self.manager.output_dir
        output_dir.mkdir(parents=True, exist_ok=True)
        os.startfile(str(output_dir))

    def _export_settings(self, parent=None):
        """現在の設定・予約一覧・フリーワード一覧をユーザー指定のJSONファイルに書き出す"""
        parent = parent or self.root
        dest = filedialog.asksaveasfilename(
            parent=parent,
            title="設定のエクスポート先を選択",
            defaultextension=".json",
            filetypes=[("JSONファイル", "*.json")],
            initialfile="RecR_settings.json",
        )
        if not dest:
            return
        data = {
            "settings": self.manager.load_settings(),
            "reservations": self.manager.load_reservations(),
            "freeword_keywords": self.manager.load_freewords(),
        }
        try:
            with open(dest, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except OSError as e:
            messagebox.showerror("設定のエクスポート", f"書き出しに失敗しました:\n{e}", parent=parent)
            return
        messagebox.showinfo(
            "設定のエクスポート",
            f"設定・予約一覧・フリーワード一覧を書き出しました:\n{dest}", parent=parent
        )

    def _import_settings(self, parent=None):
        """ユーザー指定のJSONファイルから設定・予約一覧・フリーワード一覧を読み込む

        エクスポート機能で書き出した新形式（settings/reservations/freeword_keywords
        をまとめたdict）と、設定のみのフラットな旧形式の両方を受け付ける。
        中身は検査し、使えない項目は除いて取り込む（utils/settings_import.py）。
        録音保存先など一部の設定は起動時にのみ反映されるため、インポート後は
        アプリの再起動を促す。

        Returns:
            bool: 取り込んだら True
        """
        parent = parent or self.root
        src = filedialog.askopenfilename(
            parent=parent,
            title="インポートする設定ファイルを選択",
            filetypes=[("JSONファイル", "*.json")],
        )
        if not src:
            return False
        try:
            with open(src, "r", encoding="utf-8") as f:
                imported = json.load(f)
        except (ValueError, RecursionError, OSError) as e:
            messagebox.showerror("設定のインポート", f"読み込みに失敗しました:\n{e}", parent=parent)
            return False
        try:
            cleaned = clean_import(imported)
        except ValueError as e:
            messagebox.showerror("設定のインポート", str(e), parent=parent)
            return False
        settings = cleaned['settings']
        reservations = cleaned['reservations']
        freewords = cleaned['freewords']
        skipped_note = ""
        if cleaned['skipped']:
            logger.warning(f"設定のインポート: 使えない項目を除きました: {'、'.join(cleaned['skipped'])}")
            skipped_note = (
                "\n\n次の項目は内容が正しくないため取り込みません:\n" + "\n".join(cleaned['skipped'])
            )

        if not messagebox.askyesno(
            "設定のインポート",
            "現在の設定・予約一覧・フリーワード一覧を選択したファイルの内容で上書きします。\n"
            f"変更を完全に反映するにはアプリの再起動が必要です。続行しますか？{skipped_note}",
            parent=parent
        ):
            return False
        # 保存先は次の起動時に自動で開く。知らないサーバーにWindowsの認証情報を送らないよう確かめる
        output_dir = settings.get('output_dir')
        if (
            output_dir and is_network_path(output_dir)
            and output_dir != str(self.manager.output_dir)
            and not messagebox.askyesno(
                "設定のインポート",
                f"録音保存先がネットワーク上の場所になっています:\n{output_dir}\n\n"
                "知っている場所ですか？「いいえ」を選ぶと、録音保存先だけは今のままにします。",
                icon=messagebox.WARNING, default=messagebox.NO, parent=parent
            )
        ):
            del settings['output_dir']
        self.manager.save_settings(settings)
        if reservations is not None:
            self.manager.replace_reservations(reservations)
        if freewords is not None:
            self.manager.replace_freewords(freewords)
        messagebox.showinfo(
            "設定のインポート",
            "インポートしました。\n変更を反映するにはRecRを再起動してください。", parent=parent
        )
        return True

    def _change_output_dir(self):
        """録音ファイルタブの「保存先を変更」: 録音保存先を選び直し、すぐ切り替える"""
        chosen = filedialog.askdirectory(
            initialdir=str(self.manager.output_dir),
            title="録音保存先フォルダを選択"
        )
        if not chosen:
            return
        if self._apply_output_dir(Path(chosen)):
            messagebox.showinfo("録音保存先", f"録音保存先を変更しました:\n{chosen}")

    def _apply_output_dir(self, folder, parent=None):
        """録音保存先を folder に切り替えて保存する。使えないフォルダなら知らせて False"""
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            messagebox.showerror(
                "録音保存先", f"このフォルダは使えません:\n{folder}\n{e}", parent=parent or self.root
            )
            return False
        self.manager.output_dir = folder
        self.manager.save_settings({'output_dir': str(folder)})
        self._update_status_row()
        if hasattr(self, 'files_tree'):
            self._refresh_files_list()
        return True

    def _restore_output_dir(self, settings):
        """起動時、前回までに選んだ録音保存先に戻す

        外付けドライブがつながっていない等で使えなければ、既定のフォルダに録音して
        知らせる。次に使えるようになったら戻れるよう、設定は書き換えない。
        """
        saved = settings.get('output_dir')
        if not saved:
            return
        folder = Path(saved)
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            logger.warning(
                f"録音保存先 {folder} を使えないため、{self.manager.output_dir} に録音します: {e}"
            )
            self._notify_output_dir_unavailable(folder)
            return
        self.manager.output_dir = folder

    def _notify_output_dir_unavailable(self, folder):
        self.root.after(
            1000, messagebox.showwarning, "録音保存先",
            f"録音保存先のフォルダを使えません:\n{folder}\n\n"
            f"今回は次のフォルダに録音します:\n{self.manager.output_dir}\n\n"
            "外付けドライブなどの場合は、つないでからRecRを起動し直すと元の保存先に戻ります。"
        )

    def _on_default_station_changed(self):
        """起動時のデフォルト局が変更された時: 設定を保存する"""
        self.manager.save_settings({'default_station': self.default_station_var.get()})

    def _on_recording_margin_changed(self):
        """予約録音の前後マージン変更時: 設定を保存する

        番組表の時刻と実際の配信のわずかなズレで、予約録音の冒頭・末尾が
        欠けてしまうのを防ぐため、開始前・終了後にこの秒数だけ余分に録音する。
        """
        before = self.recording_margin_before_var.get()
        after = self.recording_margin_after_var.get()
        self.manager.recording_margin_before_seconds = before
        self.manager.recording_margin_after_seconds = after
        self.manager.save_settings({
            'recording_margin_before_seconds': before,
            'recording_margin_after_seconds': after,
        })
