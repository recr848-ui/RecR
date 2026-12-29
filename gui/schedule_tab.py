"""「番組表」タブ：番組表グリッドの描画と操作"""

import tkinter as tk
from tkinter import ttk, messagebox
from tkinter import font as tkfont
from datetime import datetime, timedelta
import io
import logging
import re
import threading
import time
import webbrowser

from gui import guide_text
from utils import reservation_logic

from PIL import Image, ImageTk

logger = logging.getLogger(__name__)


# 概要・詳細情報に含まれるURLを検出する正規表現
_URL_PATTERN = re.compile(r'https?://[^\s"\'<>]+')


class ScheduleTabMixin:
    def _update_ondemand_list_button(self):
        is_nhk = self._is_nhk_station(self.schedule_station_var.get())
        self.ondemand_list_button.configure(state=tk.NORMAL if is_nhk else tk.DISABLED)

    def setup_schedule_tab(self, parent):
        """「番組表」タブのUIをセットアップ（縦軸=時刻のラテ欄風グリッドで表示）"""
        # 操作行：番組表を更新／今週／次の週／過去7日 … エリア・文字・検索欄
        control_frame = ttk.Frame(parent, padding=(16, 10, 16, 6))
        control_frame.pack(fill=tk.X)
        self._schedule_control_frame = control_frame

        ttk.Button(control_frame, text="番組表を更新", command=self.load_schedule).pack(side=tk.LEFT)
        # 表示する週・モード。「今週」「次の週」は番組表、「過去7日」はタイムフリー
        self._schedule_week_offset = 0
        self.schedule_view_var = tk.StringVar(value='week0')
        for value, label in (('week0', "今週"), ('week1', "次の週"), ('timefree', "過去7日（タイムフリー）")):
            ttk.Radiobutton(
                control_frame, text=label, value=value, variable=self.schedule_view_var,
                style="Toggle.Toolbutton", command=self._on_schedule_view_changed
            ).pack(side=tk.LEFT, padx=(8, 0))

        # NHKの局を選んでいるときだけ押せる
        self.ondemand_list_button = ttk.Button(
            control_frame, text="NHK聴き逃し一覧", command=self._open_ondemand_list_dialog
        )
        self.ondemand_list_button.pack(side=tk.LEFT, padx=(16, 0))
        self.schedule_station_var.trace_add("write", lambda *args: self._update_ondemand_list_button())
        self._update_ondemand_list_button()

        self.guide_search_var = tk.StringVar()
        self.guide_search_entry = ttk.Entry(control_frame, textvariable=self.guide_search_var, width=24)
        self.guide_search_entry.pack(side=tk.RIGHT, ipady=2)
        self.guide_search_entry.bind("<Return>", lambda e: self._on_guide_search_enter())
        self._setup_search_placeholder()

        self.schedule_font_label_var = tk.StringVar(value=self.FONT_SIZE_LABELS[self.schedule_font_size_var.get()])
        font_combo = ttk.Combobox(
            control_frame, textvariable=self.schedule_font_label_var, state="readonly", width=4,
            values=list(self.FONT_SIZE_LABELS.values())
        )
        font_combo.pack(side=tk.RIGHT, padx=(6, 12))
        font_combo.bind("<<ComboboxSelected>>", self._on_font_label_selected)
        self.schedule_font_combo = font_combo
        ttk.Label(control_frame, text="文字", style="Sub.TLabel").pack(side=tk.RIGHT)
        self.area_label = ttk.Label(control_frame, text=self._area_label_text(), style="Sub.TLabel")
        self.area_label.pack(side=tk.RIGHT, padx=(0, 12))

        # 検索画面（右上の検索欄で Enter を押すと、番組表の場所に出す）
        self.search_panel = ttk.Frame(parent, padding=(16, 4, 16, 12))
        self._search_panel_visible = False
        self.setup_search_panel(self.search_panel)

        # グリッド表示エリア: 上に日付ラベル（固定）、下に時刻グリッド（縦スクロール）
        grid_container = ttk.Frame(parent)
        grid_container.pack(fill=tk.BOTH, expand=True, padx=(16, 4), pady=(0, 4))
        self._grid_container = grid_container

        self.day_header_frame = tk.Frame(
            grid_container, height=self.DAY_HEADER_HEIGHT,
            background=self._get_schedule_colors()['bg']
        )
        self.day_header_frame.pack(side=tk.TOP, fill=tk.X)
        self.day_header_frame.pack_propagate(False)

        canvas_frame = ttk.Frame(grid_container)
        canvas_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        self.schedule_canvas = tk.Canvas(
            canvas_frame, background=self._get_schedule_colors()['bg'],
            highlightthickness=0, borderwidth=0
        )
        v_scroll = ttk.Scrollbar(
            canvas_frame, orient=tk.VERTICAL, command=self.schedule_canvas.yview
        )
        self.schedule_canvas.configure(yscrollcommand=v_scroll.set)
        self.schedule_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        v_scroll.pack(side=tk.LEFT, fill=tk.Y)

        # 7日分の列はウィンドウ幅いっぱいに広げるので、幅が変わったら描き直す
        self._schedule_drawn_width = None
        self._schedule_resize_job = None
        self.schedule_canvas.bind("<Configure>", self._on_schedule_canvas_resized, add="+")
        self.schedule_canvas.bind(
            "<MouseWheel>",
            lambda e: self.schedule_canvas.yview_scroll(int(-e.delta / 120), "units")
        )

        # 番組枠のイベントは、アイテムごとではなく共有タグに対して一度だけ
        # バインドする。アイテムごとにtag_bindすると、毎分の再描画のたびに
        # Tclコマンドが登録され続け（canvas.delete では解放されない）、
        # 長時間起動でMemoryErrorになるため
        self._schedule_item_programs = {}
        self._schedule_item_urls = {}
        self._schedule_display_mode = 'upcoming'
        self.schedule_canvas.tag_bind(self.SCHEDULE_PROGRAM_TAG, "<Enter>", self._on_schedule_item_enter)
        self.schedule_canvas.tag_bind(
            self.SCHEDULE_PROGRAM_TAG, "<Leave>", lambda e: self._hide_tooltip()
        )
        self.schedule_canvas.tag_bind(
            self.SCHEDULE_PROGRAM_TAG, "<Double-Button-1>", self._on_schedule_item_double_click
        )
        self.schedule_canvas.tag_bind(
            self.SCHEDULE_LINK_TAG, "<Button-1>", self._on_schedule_link_click
        )
        self.schedule_canvas.tag_bind(
            self.SCHEDULE_LINK_TAG, "<Enter>",
            lambda e: self.schedule_canvas.config(cursor="hand2"), add="+"
        )
        self.schedule_canvas.tag_bind(
            self.SCHEDULE_LINK_TAG, "<Leave>",
            lambda e: self.schedule_canvas.config(cursor=""), add="+"
        )

        self._tooltip = None
        # 出しているツールチップの (x_root, y_root, 番組)。画像が後から届いたときの出し直し用
        self._tooltip_shown = None
        # 裏で取得中の番組画像のURL（同じ画像を何度も取りに行かないため）
        self._image_loading = set()
        # 番組表が見えない間に飛ばした毎分の描き直しを、見えたときに1回だけ行うための印
        self._schedule_redraw_pending = False
        self.root.bind("<Map>", self._on_root_mapped_redraw_schedule, add="+")
        self.schedule_title_font = tkfont.Font(family=self.colors["font"], size=self.SCHEDULE_BASE_TITLE_SIZE)
        self.schedule_title_link_font = tkfont.Font(
            family=self.colors["font"], size=self.SCHEDULE_BASE_TITLE_SIZE, underline=1
        )
        self.schedule_desc_font = tkfont.Font(family=self.colors["font"], size=self.SCHEDULE_BASE_DESC_SIZE)
        self._apply_schedule_font_size()
        self._image_cache = {}
        self._wrap_cache = {}
        self._program_canvas_items = {}
        self._schedule_grid_height = 0
        self._highlight_reset_job = None
        # NHK聴き逃しの回ごとの配信確認: 描画し直すたびに増やし、古い描画への
        # 確認結果を捨てるための世代番号と、番組ごとのエピソード一覧のキャッシュ
        self._radiru_check_generation = 0
        self._radiru_episode_cache = {}

    def _jump_to_program(self, station, program):
        """検索結果を選んだとき: 検索を閉じ、その局・その週の番組表に切り替えて番組を強調表示"""
        if self._search_panel_visible:
            self.close_search()
        week = 0
        date_iso = program.get('date_iso')
        if date_iso:
            today = reservation_logic.broadcast_date(datetime.now())
            days_ahead = (datetime.strptime(date_iso, "%Y-%m-%d").date() - today).days
            week = 1 if days_ahead >= self.SCHEDULE_DAYS_PER_VIEW else 0
        self.schedule_view_var.set(f'week{week}')
        self._schedule_week_offset = week
        self.schedule_mode_var.set('upcoming')
        if self.schedule_station_var.get() != station:
            self.schedule_station_var.set(station)
        self.load_schedule_for_current_station()
        self.root.after(50, lambda: self._highlight_program(program))

    def _highlight_program(self, program):
        """該当番組の枠までスクロールし、一時的に赤枠で強調表示する"""
        key = (program.get('date_iso'), program.get('start'), program.get('title'))
        rect = self._program_canvas_items.get(key)
        if not rect:
            return

        bbox = self.schedule_canvas.bbox(rect)
        if bbox and self._schedule_grid_height:
            y1 = bbox[1]
            canvas_height = self.schedule_canvas.winfo_height()
            target_frac = max(0.0, (y1 - canvas_height / 3) / self._schedule_grid_height)
            self.schedule_canvas.yview_moveto(target_frac)

        if self._highlight_reset_job:
            self.root.after_cancel(self._highlight_reset_job)
            self._highlight_reset_job = None

        original_outline = self.schedule_canvas.itemcget(rect, 'outline')
        original_width = self.schedule_canvas.itemcget(rect, 'width')
        self.schedule_canvas.itemconfig(rect, outline=self._get_schedule_colors()["highlight"], width=4)
        self._highlight_reset_job = self.root.after(
            self.HIGHLIGHT_DURATION_MS,
            lambda: self.schedule_canvas.itemconfig(
                rect, outline=original_outline, width=original_width
            )
        )

    def _scroll_schedule_to_now(self):
        """番組表（当日以降表示）を開いた直後、現在時刻が上寄りに見える位置まで
        自動スクロールする。過去の時間帯まで毎回手動でスクロールしなくて済むように。

        yview_moveto は表示領域全体に対する割合で指定するため、ウィンドウの
        描画がまだ完了していない起動直後でも（winfo_height()が未確定でも）
        正しく動く。
        """
        if not self._schedule_grid_height:
            return
        now_minutes = self._minutes_from_day_start(datetime.now().strftime("%H:%M"))
        y_now = now_minutes * self.PIXELS_PER_MINUTE
        margin = 20
        target_frac = max(0.0, (y_now - margin) / self._schedule_grid_height)
        self.schedule_canvas.yview_moveto(target_frac)

    def on_schedule_station_changed(self, event=None):
        """上部バーで局を変えたとき: 番組表をその局のものに更新"""
        if self.schedule_mode_var.get() == 'timefree':
            self.load_timefree_schedule_for_current_station()
        else:
            self.load_schedule_for_current_station()

    def on_schedule_mode_changed(self):
        """「番組表」/「過去7日間」の表示モード切り替え時"""
        if self.schedule_mode_var.get() == 'timefree':
            self.load_timefree_schedule_for_current_station()
        else:
            self.load_schedule_for_current_station()

    def load_schedule_for_current_station(self):
        """選択中のステーションの番組表を表示する。
        キャッシュがあればそれを表示、なければ取得しないと表示しようがないので
        確認なしでそのまま取得する
        """
        station = self.schedule_station_var.get()
        cached = self.manager.load_cached_schedule(station)
        if cached:
            self.display_schedule(cached)
            self._scroll_schedule_to_now()
            return
        if self._stale_refresh_in_progress:
            # 起動時の自動更新がキャッシュの無い局（＝この局も含む）を取得中。ここで同じ局を
            # 同期取得すると二重取得になるうえ、その間メインスレッドが止まる。
            # 自動更新の完了時（_on_stale_refresh_done）にあらためて表示される
            return

        self._set_app_busy(True)
        try:
            programs, _ = self.fetch_and_cache_schedule(station)
        finally:
            self._set_app_busy(False)
        self.display_schedule(programs)
        self._scroll_schedule_to_now()

    def _has_programs_in_timefree_window(self, programs):
        """programsの中に、タイムフリー対象期間（当日を含む過去7日間）に入っている
        番組が1件でもあるか判定する。

        タイムフリーのキャッシュは日付が固定なので、キャッシュ自体は存在していても、
        7日以上前に取得したまま更新していないと、対象期間が丸ごと過ぎ去ってしまい
        display_scheduleの日付フィルタで全件除外されて空グリッドになる
        （実際に、9日前に取得したキャッシュを持つ局でこれが発生した）。
        そのため「キャッシュがあるか」だけでなく「今の対象期間内のデータが
        残っているか」まで見て、再取得を促すかどうかを判断する
        """
        today = reservation_logic.broadcast_date(datetime.now())
        today_iso = today.isoformat()
        cutoff_iso = (today - timedelta(days=7)).isoformat()
        return any(
            p.get('date_iso') and cutoff_iso <= p['date_iso'] <= today_iso
            for p in programs
        )

    def load_timefree_schedule_for_current_station(self):
        """選択中のステーションのタイムフリー対象期間（過去7日間）の番組表を表示する。
        キャッシュがあればそれを表示、なければ取得しないと表示しようがないので
        確認なしでそのまま取得する

        通常の番組表キャッシュ（局名のみをキーにする）と衝突しないよう、
        "{局名}::timefree" というキーで別名空間に保存・取得
        する。
        """
        station = self.schedule_station_var.get()
        cache_key = f"{station}::timefree"
        cached = self.manager.load_cached_schedule(cache_key)
        if cached and self._has_programs_in_timefree_window(cached):
            self.display_schedule(cached, mode='timefree')
            return

        self._set_app_busy(True)
        try:
            programs = self.manager.get_timefree_schedule(station)
            self.manager.save_schedule_cache(cache_key, programs)
        finally:
            self._set_app_busy(False)
        self.display_schedule(programs, mode='timefree')

    def load_schedule(self):
        """「番組表を更新」ボタン: 選択中の局の番組表を取得してキャッシュ更新し表示"""
        station = self.schedule_station_var.get()
        if self.schedule_mode_var.get() == 'timefree':
            self.schedule_view_var.set('week0')
            self._schedule_week_offset = 0
        self.schedule_mode_var.set('upcoming')
        self._set_app_busy(True)
        try:
            programs, success = self.fetch_and_cache_schedule(station)
        finally:
            self._set_app_busy(False)
        self.display_schedule(programs)
        self._scroll_schedule_to_now()
        if not success:
            messagebox.showwarning(
                "番組表の取得",
                f"{station} の番組表の取得に失敗したため、サンプルデータを表示しています。"
            )

    def _minutes_from_day_start(self, hhmm, is_end=False):
        """"HH:MM" を、その放送日の基準時刻 5:00 からの経過分に変換

        radikoの放送日は 5:00 始まり・翌 5:00 終わりのため、0-4時台は
        24時以降（例: 00:15 は 24:15 相当）として扱う。
        """
        try:
            hour, minute = map(int, hhmm.split(":"))
        except (ValueError, AttributeError):
            return 0
        if is_end and hour == 5 and minute == 0:
            return 24 * 60
        return ((hour - 5) % 24) * 60 + minute

    def _wrap_lines(self, text, tk_font, max_width, max_lines):
        """textを幅max_width・最大max_lines行に折り返す。
        収まりきらない場合は最終行の末尾を「…」に置き換える。

        結果は(フォント, 文字サイズ設定, 幅, 最大行数, テキスト)単位でキャッシュする。
        同じ局を再表示したりテーマ・タブを切り替えたりする際、番組の並びは
        変わらないのに毎回全番組分を測り直すと描画が遅くなるため。
        """
        if not text or max_lines <= 0:
            return []

        cache_key = (id(tk_font), self._schedule_font_size_key, max_width, max_lines, text)
        cached = self._wrap_cache.get(cache_key)
        if cached is not None:
            return cached

        lines = self._wrap_lines_uncached(text, tk_font, max_width, max_lines)
        # 番組表は日々入れ替わるため、長期間起動しっぱなしだと際限なく増える。
        # 上限に達したら丸ごと捨てる（直後の再描画1回分だけ測り直しになる）
        if len(self._wrap_cache) >= self.WRAP_CACHE_MAX_ENTRIES:
            self._wrap_cache.clear()
        self._wrap_cache[cache_key] = lines
        return lines

    def _wrap_lines_uncached(self, text, tk_font, max_width, max_lines):
        lines = []
        remaining = text
        for _ in range(max_lines):
            if not remaining:
                break
            if tk_font.measure(remaining) <= max_width:
                n = len(remaining)
            else:
                # 何文字までなら幅に収まるかを二分探索で求める。measure()は
                # Tclへの往復が発生し重いため、1文字ずつ測る線形探索だと
                # 番組数が多い時に番組表の描画が目に見えて遅くなる
                lo, hi = 1, len(remaining)
                while lo < hi:
                    mid = (lo + hi + 1) // 2
                    if tk_font.measure(remaining[:mid]) <= max_width:
                        lo = mid
                    else:
                        hi = mid - 1
                n = max(lo, 1)
            lines.append(remaining[:n])
            remaining = remaining[n:]

        if remaining:
            ellipsis = "…"
            last = lines[-1] if lines else ""
            if last and tk_font.measure(last + ellipsis) > max_width:
                lo, hi = 0, len(last)
                while lo < hi:
                    mid = (lo + hi + 1) // 2
                    if tk_font.measure(last[:mid] + ellipsis) <= max_width:
                        lo = mid
                    else:
                        hi = mid - 1
                last = last[:lo]
            lines[-1] = (last + ellipsis) if last else ellipsis

        return lines

    def _extract_url(self, program):
        """概要（desc）・詳細情報（info）から番組ホームページなどのURLを1件抜き出す"""
        for field in ('desc', 'info'):
            text = program.get(field) or ''
            match = _URL_PATTERN.search(text)
            if match:
                return match.group(0).rstrip('.,)、。」』')
        return None

    # 番組表に並べる日数（今週・次の週・過去7日とも7列）
    SCHEDULE_DAYS_PER_VIEW = 7
    # 列の最小幅。ウィンドウが狭いときはこれより狭くしない
    SCHEDULE_MIN_COLUMN_WIDTH = 110
    # 番組の枠の角の丸み
    SCHEDULE_CORNER_RADIUS = 6
    WEEKDAY_LABELS = "月火水木金土日"

    def _schedule_view_dates(self, mode, today):
        """今の表示で並べる7日分の日付（左が古い日）。today は今日の放送日"""
        if mode == 'timefree':
            first = today - timedelta(days=self.SCHEDULE_DAYS_PER_VIEW - 1)
        else:
            first = today + timedelta(days=self.SCHEDULE_DAYS_PER_VIEW * self._schedule_week_offset)
        return [first + timedelta(days=i) for i in range(self.SCHEDULE_DAYS_PER_VIEW)]

    def _date_label(self, day):
        return f"{day.month}/{day.day}({self.WEEKDAY_LABELS[day.weekday()]})"

    def _schedule_column_width(self):
        width = self.schedule_canvas.winfo_width()
        usable = width - self.TIME_LABEL_WIDTH - 2
        return max(self.SCHEDULE_MIN_COLUMN_WIDTH, usable // self.SCHEDULE_DAYS_PER_VIEW)

    def _on_schedule_canvas_resized(self, event):
        """ウィンドウ幅が変わったら、少し待ってから列幅を合わせて描き直す"""
        if event.width == self._schedule_drawn_width:
            return
        if self._schedule_resize_job:
            self.root.after_cancel(self._schedule_resize_job)
        self._schedule_resize_job = self.root.after(120, self._redraw_schedule_for_width)

    def _redraw_schedule_for_width(self):
        self._schedule_resize_job = None
        if self.schedule_canvas.winfo_width() != self._schedule_drawn_width:
            self.display_schedule(self._current_programs, mode=self.schedule_mode_var.get())

    def _schedule_is_visible(self):
        """番組表が画面に出ているか（番組表タブを選んでいて、ウィンドウが隠れていない）"""
        if getattr(self, '_current_tab', 'schedule') != 'schedule':
            return False
        try:
            return self.root.state() not in ('withdrawn', 'iconic')
        except tk.TclError:
            return False

    def _redraw_schedule_if_pending(self):
        """見えない間に飛ばした毎分の描き直しがあれば、いま1回だけ行う"""
        if not self._schedule_redraw_pending or not self._schedule_is_visible():
            return
        try:
            self.display_schedule(self._current_programs, mode=self.schedule_mode_var.get())
        except Exception:
            logger.exception("番組表の再描画でエラーが発生しました")

    def _on_root_mapped_redraw_schedule(self, event):
        # ルートへのバインドは中の部品の<Map>でも呼ばれるので、ウィンドウ自体のときだけ扱う
        if event.widget is self.root:
            self._redraw_schedule_if_pending()

    def _round_rect(self, x1, y1, x2, y2, **kwargs):
        """角の丸い四角（番組の枠）。outline や width は普通の四角と同じように変えられる"""
        r = min(self.SCHEDULE_CORNER_RADIUS, (x2 - x1) / 2, (y2 - y1) / 2)
        points = [
            x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
            x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
        ]
        return self.schedule_canvas.create_polygon(points, smooth=True, splinesteps=6, **kwargs)

    def display_schedule(self, programs, mode='upcoming'):
        """番組表データを、縦軸=時刻のグリッド（ラテ欄風）で7日分表示する

        Args:
            mode (str): 'upcoming'（今週・次の週。_schedule_week_offset で選ぶ）または
                'timefree'（今日を含む過去7日。ダブルクリックでタイムフリー取得）
        """
        self._current_programs = programs
        self._schedule_redraw_pending = False
        colors = self._get_schedule_colors()
        canvas = self.schedule_canvas
        canvas.delete("all")
        for widget in self.day_header_frame.winfo_children():
            widget.destroy()
        self._program_canvas_items = {}
        self._schedule_item_programs = {}
        self._schedule_item_urls = {}
        self._radiru_marks = {}
        self._schedule_display_mode = mode
        # 前回の描画に対する聴き逃しの配信確認が残っていても、結果を反映させない
        self._radiru_check_generation += 1
        self._update_schedule_legend(mode)

        # 番組表の「今日」は朝5時に切り替わる。0〜4時台は前の日の列を残し、放送中や
        # これから始まる深夜番組をそのまま見られるようにする
        now = datetime.now()
        today = reservation_logic.broadcast_date(now)
        today_iso = today.isoformat()
        if mode == 'timefree':
            # 過去7日間モード: 今日を含む過去分のみ
            cutoff_iso = (today - timedelta(days=7)).isoformat()
            programs = [
                p for p in programs
                if p.get('date_iso') and cutoff_iso <= p['date_iso'] <= today_iso
            ]
        else:
            # 当日より前の日は表示しない（キャッシュが古い場合に過去の日付が残るのを防ぐ）
            programs = [
                p for p in programs
                if p.get('date_iso') is None or p['date_iso'] >= today_iso
            ]

        view_dates = self._schedule_view_dates(mode, today)
        by_date = {day.isoformat(): [] for day in view_dates}
        for program in programs:
            if program.get('date_iso') in by_date:
                by_date[program['date_iso']].append(program)

        col_width = self._schedule_column_width()
        self._schedule_drawn_width = canvas.winfo_width()
        num_cols = len(view_dates)
        grid_height = int(24 * 60 * self.PIXELS_PER_MINUTE)
        grid_width = self.TIME_LABEL_WIDTH + num_cols * col_width
        canvas.configure(scrollregion=(0, 0, grid_width, grid_height))
        self._schedule_grid_height = grid_height

        # 時刻軸（1時間ごとの目盛り、5:00始まり）
        for hour_offset in range(25):
            y = int(hour_offset * 60 * self.PIXELS_PER_MINUTE)
            label_hour = (5 + hour_offset) % 24
            canvas.create_line(self.TIME_LABEL_WIDTH, y, grid_width, y, fill=colors['hour_line'])
            canvas.create_text(
                4, y + 2, text=f"{label_hour:02d}:00",
                anchor=tk.NW, font=(self.colors["font"], self._schedule_hour_label_size),
                fill=colors['time_label']
            )

        # 日付ヘッダー側に時刻ラベル分の幅を合わせるスペーサー
        spacer = tk.Frame(self.day_header_frame, width=self.TIME_LABEL_WIDTH, background=colors['bg'])
        spacer.pack(side=tk.LEFT, fill=tk.Y)
        spacer.pack_propagate(False)

        if not programs:
            # 番組が1件もない状態（未取得・取得を見送った・キャッシュが空、など）を
            # 目盛りだけの空グリッドのまま放置すると、壊れているように見えてしまうため
            # 案内メッセージを出す。スクロールしなくても必ず見える位置（先頭付近）に置く
            message = (
                "この局のタイムフリー番組表がありません。\n局を選び直すか表示モードを切り替えると取得を確認します"
                if mode == 'timefree' else
                "番組表がありません。「番組表を更新」または局を選び直すと取得を確認します"
            )
        elif not any(by_date.values()):
            message = "この週の番組表はまだありません（取得した日数より先の週です）"
        else:
            message = None
        if message:
            canvas.create_text(
                self.TIME_LABEL_WIDTH + 20, 80,
                text=message, anchor=tk.NW, justify=tk.LEFT,
                font=(self.colors["font"], 10), fill=colors['desc']
            )

        now_minutes = self._minutes_from_day_start(now.strftime("%H:%M"))

        station = self.schedule_station_var.get()
        # NHK局のタイムフリー表示中のみ、番組ごとにNHK聴き逃しインデックスとの
        # 突き合わせを行う（radikoは他局と同じくタイムフリーで取得できるため
        # 対象外）。インデックスは番組の数だけ読み直さないよう、ここで1回だけ
        # 読み込んでおく
        show_radiru_availability = mode == 'timefree' and self._is_nhk_station(station)
        radiru_index = self.radiru_manager.load_index() if show_radiru_availability else None
        radiru_broadcast_code = self._nhk_radio_broadcast_code(station) if show_radiru_availability else None
        station_reservations = [
            res for res in self.manager.load_reservations()
            if res.get('enabled', True) and res.get('station') == station
        ]
        # 番組名がインデックスに載っている枠（rect, インデックスのエントリ, 放送枠）。
        # 描画後にバックグラウンドで回ごとの配信有無を確かめる
        radiru_checks = []
        inset = 3

        for col, day in enumerate(view_dates):
            day_iso = day.isoformat()
            day_programs = by_date[day_iso]
            col_left = self.TIME_LABEL_WIDTH + col * col_width
            is_today_col = day_iso == today_iso

            header_cell = tk.Frame(self.day_header_frame, width=col_width, background=colors['bg'])
            header_cell.pack(side=tk.LEFT, fill=tk.Y)
            header_cell.pack_propagate(False)
            date_label = day_programs[0]['date'] if day_programs and day_programs[0].get('date') else self._date_label(day)
            ttk.Label(
                header_cell, text=date_label, anchor=tk.CENTER,
                font=(self.colors["font"], self._schedule_date_header_size, "bold"),
                foreground=colors['today'] if is_today_col else colors['title'],
                background=colors['bg'],
            ).pack(expand=True, fill=tk.BOTH)
            # 今日の列は見出しの下に線を引いて目立たせる
            tk.Frame(
                header_cell, height=3, background=colors['today'] if is_today_col else colors['bg']
            ).pack(side=tk.BOTTOM, fill=tk.X, padx=inset)

            for program in day_programs:
                start_minutes = self._minutes_from_day_start(program['start'])
                end_minutes = self._minutes_from_day_start(program['end'], is_end=True)
                y1 = start_minutes * self.PIXELS_PER_MINUTE + 1
                y2 = end_minutes * self.PIXELS_PER_MINUTE - 1
                if y2 <= y1:
                    y2 = y1 + 2

                x1 = col_left + inset
                x2 = col_left + col_width - inset

                # タイムフリーモードでも、当日分は放送前の番組が含まれ得る。
                # 放送前の番組はまだradiko側にタイムフリー音声が存在せず、
                # 取得しようとすると失敗するのではなく現在ライブ中の別番組の
                # 内容が誤って取得されることを実機で確認したため、区別して
                # 見た目を変え、ダウンロードもできないようにする
                not_yet_aired = False
                if mode == 'timefree':
                    start_dt, _ = self._program_air_window(program)
                    not_yet_aired = start_dt is not None and now < start_dt

                # 放送が終わったかは、ダブルクリック時の判定（_open_reservation_dialog_from_program）と
                # 同じく実際の放送日時で比べる
                is_past = mode == 'timefree'
                if not is_past and is_today_col:
                    _, end_dt = self._program_air_window(program)
                    is_past = end_dt is not None and end_dt <= now
                if not_yet_aired:
                    fill_color = colors['unavailable_fill']
                    outline_color = colors['unavailable_outline']
                elif is_past:
                    fill_color = colors['past_fill']
                    outline_color = colors['past_outline']
                else:
                    fill_color = colors['future_fill']
                    outline_color = colors['future_outline']

                # 現在予約が入っている番組は枠を目立たせて一目で分かるようにする
                # （タイムフリー表示中や、放送が終わった番組には付けない）
                is_reserved = mode != 'timefree' and not is_past and any(
                    self._program_matches_reservation(station, program, res)
                    for res in station_reservations
                )
                outline_width = 2 if is_reserved else 1
                if is_reserved:
                    outline_color = colors['reserved_outline']
                    fill_color = colors['reserved_fill']

                # NHK局のタイムフリー表示: NHK聴き逃しインデックスに番組名が
                # 登録済みなら「ダウンロードできる見込みが高い」として緑の枠と「聴」の印を付ける。
                # 番組名が載っていても、再放送の枠（聴き逃しは本放送のみ）や
                # 配信期限切れの回は取得できないため、描画後にバックグラウンドで
                # 番組ごとのエピソード一覧を取得して回ごとに確かめ直す
                # （_start_radiru_episode_check）
                series_entry = None
                if show_radiru_availability and not not_yet_aired:
                    air_start, air_end = self._program_air_window(program)
                    series_entry = self.radiru_manager.find_series_for_program(
                        radiru_broadcast_code, program.get('title') or '', program.get('corner_name'),
                        index=radiru_index, air_date=air_start,
                    )
                    available = series_entry is not None
                    outline_color = (
                        colors['radiru_available_outline'] if available
                        else colors['radiru_unavailable_outline']
                    )
                    outline_width = 2 if available else 1

                rect = self._round_rect(
                    x1, y1, x2, y2, fill=fill_color, outline=outline_color, width=outline_width
                )
                items = [rect]

                if series_entry is not None and air_start is not None:
                    radiru_checks.append((rect, series_entry, air_start, air_end))

                lookup_key = (program.get('date_iso'), program.get('start'), program.get('title'))
                self._program_canvas_items[lookup_key] = rect

                program_url = self._extract_url(program)
                title_font = self.schedule_title_link_font if program_url else self.schedule_title_font
                title_fill = colors['title_link'] if program_url else colors['title']

                box_width = x2 - x1 - 10
                box_height = y2 - y1 - 4
                title_line_height = title_font.metrics("linespace")
                title_max_lines = max(1, int(box_height // title_line_height))
                title = guide_text.clean(program.get('title'))
                # 「聴」の印を描く場所は、全角1文字分の空白で空けておく
                mark = "● " if is_reserved else ("　 " if series_entry is not None else "")
                title_text = f"{program['start']} {mark}{title}"
                title_lines = self._wrap_lines(
                    title_text, title_font, box_width, title_max_lines
                )

                # タイトルの下に余白があれば、そこに概要（desc）も表示する
                used_height = len(title_lines) * title_line_height
                remaining_height = box_height - used_height - 2
                desc_line_height = self.schedule_desc_font.metrics("linespace")
                desc_max_lines = int(remaining_height // desc_line_height)
                desc_lines = self._wrap_lines(
                    guide_text.clean(program.get('desc')), self.schedule_desc_font, box_width, desc_max_lines
                )

                text_x = x1 + 5
                text_y = y1 + 3
                if title_lines:
                    title_item = canvas.create_text(
                        text_x, text_y,
                        text="\n".join(title_lines),
                        font=title_font,
                        justify=tk.LEFT,
                        anchor=tk.NW,
                        fill=title_fill
                    )
                    items.append(title_item)
                    if program_url:
                        canvas.addtag_withtag(self.SCHEDULE_LINK_TAG, title_item)
                        self._schedule_item_urls[title_item] = program_url
                    if series_entry is not None:
                        mark_items = self._draw_radiru_mark(
                            text_x + title_font.measure(f"{program['start']} "), text_y, title_font, colors
                        )
                        items.extend(mark_items)
                        plain_lines = self._wrap_lines(
                            f"{program['start']} {title}", title_font, box_width, title_max_lines
                        )
                        self._radiru_marks[rect] = (title_item, "\n".join(plain_lines), mark_items)
                    text_y += used_height + 2

                if desc_lines:
                    desc_item = canvas.create_text(
                        text_x, text_y,
                        text="\n".join(desc_lines),
                        font=self.schedule_desc_font,
                        justify=tk.LEFT,
                        anchor=tk.NW,
                        fill=colors['desc']
                    )
                    items.append(desc_item)

                for item in items:
                    canvas.addtag_withtag(self.SCHEDULE_PROGRAM_TAG, item)
                    self._schedule_item_programs[item] = program

            # 現在時刻の線（今週の、今日の列だけ）
            if mode != 'timefree' and is_today_col:
                y_now = now_minutes * self.PIXELS_PER_MINUTE
                canvas.create_line(
                    col_left + 1, y_now, col_left + col_width - 1, y_now,
                    fill=colors['now_line'], width=2, tags=("now_line",)
                )

        self._start_radiru_episode_check(radiru_checks)

    def _draw_radiru_mark(self, x, y, font, colors):
        """番組名の前に「聴」（聴き逃しで取得できる見込み）の小さな印を描く"""
        size = font.metrics("linespace") - 2
        box = self.schedule_canvas.create_rectangle(
            x, y + 1, x + size, y + 1 + size, outline=colors['radiru_available_outline'],
            fill=colors['radiru_mark_fill'], width=1
        )
        text = self.schedule_canvas.create_text(
            x + size / 2, y + 1 + size / 2, text="聴", fill=colors['radiru_available_outline'],
            font=(self.colors["font"], max(6, int(font.cget("size")) - 1), "bold")
        )
        return [box, text]

    def _update_schedule_legend(self, mode):
        """過去7日の表示中だけ、色の説明をステータス行に出す"""
        label = getattr(self, 'legend_label', None)
        if label is None:
            return
        # 番組表タブを開いているときだけ出す（ほかのタブには関係がないので）
        if mode != 'timefree' or getattr(self, '_current_tab', 'schedule') != 'schedule':
            label.config(text="")
            return
        text = "灰色系: 放送済み　赤系: 放送前"
        if self._is_nhk_station(self.schedule_station_var.get()):
            text += "　聴: 聴き逃しで取得可"
        label.config(text=text)

    # ---- 操作行 ----

    FONT_SIZE_LABELS = {'small': '小', 'medium': '中', 'large': '大'}

    def _on_font_label_selected(self, event=None):
        labels = {label: value for value, label in self.FONT_SIZE_LABELS.items()}
        self.schedule_font_size_var.set(labels[self.schedule_font_label_var.get()])
        self._on_schedule_font_size_changed()

    def _on_schedule_view_changed(self):
        """「今週」「次の週」「過去7日」の切り替え"""
        view = self.schedule_view_var.get()
        if self._search_panel_visible:
            self.close_search()
        if view == 'timefree':
            self.schedule_mode_var.set('timefree')
        else:
            self.schedule_mode_var.set('upcoming')
            self._schedule_week_offset = 1 if view == 'week1' else 0
        self.on_schedule_mode_changed()

    SEARCH_PLACEHOLDER = "番組を検索"

    def _setup_search_placeholder(self):
        """検索欄が空のときは薄い字で「番組を検索」と出しておく"""
        entry = self.guide_search_entry
        self._search_placeholder_shown = False

        def show(event=None):
            if not self.guide_search_var.get():
                self._search_placeholder_shown = True
                self.guide_search_var.set(self.SEARCH_PLACEHOLDER)
                entry.configure(style="Placeholder.TEntry")

        def hide(event=None):
            if self._search_placeholder_shown:
                self._search_placeholder_shown = False
                self.guide_search_var.set("")
                entry.configure(style="TEntry")

        entry.bind("<FocusIn>", hide, add="+")
        entry.bind("<FocusOut>", show, add="+")
        self._show_search_placeholder = show
        show()

    def _on_guide_search_enter(self):
        keyword = "" if self._search_placeholder_shown else self.guide_search_var.get().strip()
        if not keyword:
            return
        self.open_search(keyword)

    # NHK聴き逃しのエピソード一覧を使い回す時間（秒）。局の切替や表示モードの
    # 切替のたびに同じ番組を問い合わせ直さないため
    RADIRU_EPISODE_CACHE_SECONDS = 600

    def _start_radiru_episode_check(self, checks):
        """番組表の描画後、NHK聴き逃しに番組名が載っている枠について、その回が
        実際に配信中かをバックグラウンドで確かめる

        番組名単位の判定だけでは、再放送の枠（「マイ・フェイバリット・アルバム」の
        午後6時など、聴き逃しは本放送のみ）や配信期限切れの回まで「取得できる」
        表示になってしまうため。問い合わせは枠ごとではなく番組（シリーズ）ごとに
        1回だけ行う。
        """
        if not checks:
            return
        generation = self._radiru_check_generation
        threading.Thread(
            target=self._radiru_episode_check_worker, args=(generation, checks), daemon=True
        ).start()

    def _fetch_radiru_episodes_cached(self, series_site_id, corner_site_id):
        """番組のエピソード一覧を、一定時間キャッシュしながら取得する"""
        cache_key = (series_site_id, corner_site_id)
        cached = self._radiru_episode_cache.get(cache_key)
        if cached and time.monotonic() - cached[0] < self.RADIRU_EPISODE_CACHE_SECONDS:
            return cached[1]
        episodes = self.radiru_manager.fetch_series_episodes(series_site_id, corner_site_id)
        self._radiru_episode_cache[cache_key] = (time.monotonic(), episodes)
        return episodes

    def _radiru_episode_check_worker(self, generation, checks):
        """_start_radiru_episode_check の本体（バックグラウンドスレッド）"""
        unavailable_rects = []
        episodes_by_series = {}
        for rect, entry, air_start, air_end in checks:
            if generation != self._radiru_check_generation:
                return
            series_key = (entry['series_site_id'], entry['corner_site_id'])
            if series_key not in episodes_by_series:
                try:
                    episodes_by_series[series_key] = self._fetch_radiru_episodes_cached(*series_key)
                except Exception:
                    # 確かめられなかった番組は番組名単位の表示のままにしておく
                    logger.warning(f"NHK聴き逃しのエピソード一覧取得に失敗しました ({entry.get('title')})",
                                   exc_info=True)
                    episodes_by_series[series_key] = None
            episodes = episodes_by_series[series_key]
            if episodes is None:
                continue
            if self.radiru_manager.find_episode_for_date(episodes, air_start, air_end) is None:
                unavailable_rects.append(rect)
        self.root.after(0, self._apply_radiru_episode_check, generation, unavailable_rects)

    def _apply_radiru_episode_check(self, generation, unavailable_rects):
        """回ごとの配信確認の結果を番組表に反映する（メインスレッドから呼ばれる）"""
        if generation != self._radiru_check_generation:
            return
        outline = self._get_schedule_colors()['radiru_unavailable_outline']
        for rect in unavailable_rects:
            self.schedule_canvas.itemconfig(rect, outline=outline, width=1)
            # 「聴」の印も外し、印のために空けていた場所を詰める
            mark = self._radiru_marks.pop(rect, None)
            if mark is not None:
                title_item, plain_text, mark_items = mark
                self.schedule_canvas.itemconfig(title_item, text=plain_text)
                for item in mark_items:
                    self.schedule_canvas.delete(item)

    def _schedule_item_under_pointer(self):
        """番組表キャンバス上で、いまマウスポインタの下にあるアイテムIDを返す（無ければNone）"""
        current = self.schedule_canvas.find_withtag("current")
        return current[0] if current else None

    def _on_schedule_item_enter(self, event):
        program = self._schedule_item_programs.get(self._schedule_item_under_pointer())
        if program is not None:
            self._show_tooltip(event, program)

    def _on_schedule_item_double_click(self, event):
        program = self._schedule_item_programs.get(self._schedule_item_under_pointer())
        if program is None:
            return
        if self._schedule_display_mode == 'timefree':
            self._open_timefree_download_dialog(program)
        else:
            self._open_reservation_dialog_from_program(program)

    def _on_schedule_link_click(self, event):
        url = self._schedule_item_urls.get(self._schedule_item_under_pointer())
        if url:
            webbrowser.open(url)

    def _get_program_image(self, url):
        """番組画像をPhotoImageとして取得する（メモリ内キャッシュ＋マネージャー側のディスクキャッシュを利用）"""
        if not url:
            return None
        if url in self._image_cache:
            return self._image_cache[url]

        return self._store_program_image(url, self.manager.get_image(url))

    def _store_program_image(self, url, data):
        """取得した画像データをPhotoImageにして、メモリ内キャッシュに入れて返す"""
        photo = None
        if data:
            try:
                image = Image.open(io.BytesIO(data))
                image.thumbnail((self.TOOLTIP_WIDTH - 24, 160))
                photo = ImageTk.PhotoImage(image)
            except Exception:
                logger.exception(f"Error decoding image {url}")
                photo = None

        # 長期間起動しっぱなしで際限なく増えないよう、古いものから捨てる
        # （表示中のツールチップはラベル側が参照を保持しているので消えない）
        while len(self._image_cache) >= self.IMAGE_CACHE_MAX_ENTRIES:
            del self._image_cache[next(iter(self._image_cache))]
        self._image_cache[url] = photo
        return photo

    def _tooltip_image(self, url):
        """ツールチップに出す画像を、画面を止めずに用意できる範囲で返す

        メモリかディスクにあればすぐ返す。無ければNoneを返し、裏で取得を始める。
        取得できたら、まだ同じ番組のツールチップを出していれば画像付きで出し直す
        （通信を画面の処理の中で待つと、回線が遅いとき画面全体が数秒止まるため）
        """
        if not url:
            return None
        if url in self._image_cache or self.manager.has_cached_image(url):
            return self._get_program_image(url)
        if url not in self._image_loading:
            self._image_loading.add(url)
            threading.Thread(target=self._fetch_tooltip_image_worker, args=(url,), daemon=True).start()
        return None

    def _fetch_tooltip_image_worker(self, url):
        data = self.manager.get_image(url)
        try:
            self.root.after(0, self._on_tooltip_image_fetched, url, data)
        except (RuntimeError, tk.TclError):
            pass  # 取得中にアプリが終了した

    def _on_tooltip_image_fetched(self, url, data):
        self._image_loading.discard(url)
        photo = self._store_program_image(url, data)
        shown = self._tooltip_shown
        if photo and self._tooltip is not None and shown and shown[2].get('img') == url:
            x_root, y_root, program = shown

            class _Pointer:
                pass
            pointer = _Pointer()
            pointer.x_root, pointer.y_root = x_root, y_root
            self._show_tooltip(pointer, program)

    TOOLTIP_WIDTH = 320

    def _show_tooltip(self, event, program):
        """番組の枠にマウスを乗せた時に、画像・時刻・番組名・概要を吹き出しで出す"""
        self._hide_tooltip()
        tooltip = tk.Toplevel(self.root)
        tooltip.withdraw()
        tooltip.wm_overrideredirect(True)
        self._tooltip = tooltip
        self._tooltip_shown = (event.x_root, event.y_root, program)

        colors = self._get_schedule_colors()
        font = self.colors["font"]
        frame = tk.Frame(
            tooltip, background=colors['tooltip_bg'], padx=12, pady=10,
            highlightbackground=colors['tooltip_border'], highlightcolor=colors['tooltip_border'],
            highlightthickness=1
        )
        frame.pack()
        wrap = self.TOOLTIP_WIDTH - 24

        photo = self._tooltip_image(program.get('img'))
        if photo:
            image_label = tk.Label(frame, image=photo, background=colors['tooltip_bg'])
            image_label.image = photo  # ガベージコレクション防止のため参照を保持
            image_label.pack(anchor=tk.W, pady=(0, 8))

        def line(text, fg, size=9, weight="normal"):
            tk.Label(
                frame, text=text, background=colors['tooltip_bg'], foreground=fg,
                font=(font, size, weight), wraplength=wrap, justify=tk.LEFT, anchor=tk.W
            ).pack(anchor=tk.W, fill=tk.X)

        line(f"{program['start']}-{program['end']}", colors['tooltip_time'], weight="bold")
        line(guide_text.clean(program.get('title')), colors['title'], size=10, weight="bold")
        desc = guide_text.clean(program.get('desc'), keep_breaks=True)
        if desc:
            line(desc, colors['title'])

        # 画面の外にはみ出すときは、マウスの左側・上側に出す
        tooltip.update_idletasks()
        width, height = tooltip.winfo_reqwidth(), tooltip.winfo_reqheight()
        x, y = event.x_root + 14, event.y_root + 14
        right = self.root.winfo_vrootx() + self.root.winfo_screenwidth()
        bottom = self.root.winfo_vrooty() + self.root.winfo_screenheight()
        if x + width > right:
            x = max(0, event.x_root - width - 14)
        if y + height > bottom:
            y = max(0, event.y_root - height - 14)
        tooltip.wm_geometry(f"+{x}+{y}")
        tooltip.deiconify()

    def _hide_tooltip(self):
        if self._tooltip is not None:
            self._tooltip.destroy()
            self._tooltip = None
        self._tooltip_shown = None
