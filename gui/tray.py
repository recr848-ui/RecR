"""ウィンドウを閉じたときのタスクトレイ常駐とアプリ終了"""

from tkinter import messagebox
from datetime import datetime, timedelta
import ctypes
import logging
import re
import sys

from PIL import Image, ImageDraw
import pystray

from gui.theme import TRAY
from utils import autostart, reservation_logic
from utils.paths import get_icon_path

logger = logging.getLogger(__name__)


# Windowsのトレイのツールチップは127文字まで（超えるとpystrayがエラーになる）
TRAY_TIP_MAX = 127
SEPARATOR = pystray.Menu.SEPARATOR


def _shorten(text, limit=24):
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _menu_text(text):
    """Windowsのメニューでは & が下線の印になるため、文字として出すには && にする"""
    return text.replace("&", "&&")


def _title_bar_visible(x, y, width):
    """ウィンドウの上の辺（タイトルバー）が、いまの画面のどこかに見えるか"""
    if sys.platform != "win32":
        return True
    metrics = ctypes.windll.user32.GetSystemMetrics
    # SM_XVIRTUALSCREEN/SM_YVIRTUALSCREEN/SM_CXVIRTUALSCREEN/SM_CYVIRTUALSCREEN: 全モニターを合わせた範囲
    left, top, screen_width, screen_height = (metrics(i) for i in (76, 77, 78, 79))
    margin = 100
    return (x + width > left + margin and x < left + screen_width - margin
            and top <= y < top + screen_height - margin)


class TrayMixin:
    # 終了するとき、この時間内に始まる予約があれば知らせる
    QUIT_WARN_WITHIN = timedelta(hours=2)

    def on_close_button(self):
        """ウィンドウの×ボタン: アプリを終了せず、タスクトレイへ最小化する"""
        self._save_window_state()
        self.root.withdraw()
        self._show_tray_icon()
        if not self._tray_hint_shown:
            self._tray_hint_shown = True
            self.manager.save_settings({'tray_hint_shown': True})
            self.root.after(500, lambda: self._notify_via_tray(
                "RecR", "タスクトレイに最小化しました。アイコンをクリックすると元に戻ります。"
            ))

    def _create_tray_image(self):
        """タスクトレイアイコン用の画像を生成する

        アプリのアイコンを使い、録音中は右下に赤い丸を重ねて、ウィンドウを開かなくても
        状態が一目で分かるようにする。アイコンを読めないときは丸だけの簡単な絵にする
        """
        size = 64
        recording = bool(self._active_recordings)
        try:
            with Image.open(get_icon_path()) as icon:
                image = icon.ico.getimage((size, size)).convert("RGBA")
        except Exception:
            logger.exception("アイコンを読み込めませんでした")
            image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            draw = ImageDraw.Draw(image)
            draw.ellipse((2, 2, size - 2, size - 2), fill=TRAY["recording"] if recording else TRAY["idle"])
            draw.ellipse((size * 0.32, size * 0.32, size * 0.68, size * 0.68), fill=TRAY["hole"])
            return image
        if recording:
            draw = ImageDraw.Draw(image)
            draw.ellipse((24, 24, size - 1, size - 1), fill=TRAY["hole"])
            draw.ellipse((29, 29, size - 6, size - 6), fill=TRAY["recording"])
        return image

    def _reservation_line(self, start_dt, end_dt, reservation, now):
        """「今日 22:00–23:00 NHK-FM「〇〇」」"""
        days = (start_dt.date() - now.date()).days
        if days == 0:
            day = "今日"
        elif days == 1:
            day = "明日"
        else:
            day = self._date_label(start_dt.date())
        title = _shorten(reservation.get('title') or "番組名なし")
        return (f"{day} {start_dt:%H:%M}–{end_dt:%H:%M} "
                f"{reservation.get('station', '')}「{title}」")

    def _next_reservation_text(self, now=None):
        """「次：今日 22:00–23:00 NHK-FM「〇〇」」（同じ時刻に始まる予約が他にもあれば「ほか○件」）"""
        now = now or datetime.now()
        upcoming = reservation_logic.upcoming_reservations(self.manager.load_reservations(), now=now)
        if not upcoming:
            return "次の予約はありません"
        start_dt, end_dt, reservation = upcoming[0]
        text = f"次：{self._reservation_line(start_dt, end_dt, reservation, now)}"
        same_time = sum(1 for other_start, _, _ in upcoming[1:] if other_start == start_dt)
        if same_time:
            text += f" ほか{same_time}件"
        return text

    def _tray_title(self):
        """タスクトレイアイコンのツールチップ（録音中ならその局名と、次の予約）"""
        if self._active_recordings:
            head = f"RecR - 録音中（{'、'.join(self._recording_station_names())}）"
        else:
            head = "RecR"
        return f"{head}\n{self._next_reservation_text()}"[:TRAY_TIP_MAX]

    def _tray_action(self, handler):
        """トレイメニューの処理。pystrayのコールバックは専用スレッドで呼ばれるため、
        Tkの操作はafter経由でメインスレッドに渡す"""
        return lambda icon, item: self.root.after(0, handler)

    def _build_tray_menu(self):
        """右クリックのメニュー: 次の予約（見るだけ）／録音の停止（録音中だけ）／表示する／
        録音保存先フォルダを開く／終了する"""
        item = pystray.MenuItem
        items = [item(_menu_text(self._next_reservation_text()), None, enabled=False), SEPARATOR]
        if self._active_recordings:
            for recording_id, info in self._sorted_active_recordings():
                station = info['station']
                title = info.get('title')
                label = f"録音を停止：{station}" + (f"「{_shorten(title)}」" if title else "")
                items.append(item(
                    _menu_text(label),
                    self._tray_action(lambda r=recording_id: self._stop_recording_by_id(r)),
                ))
            items.append(SEPARATOR)
        items += [
            item("表示する", self._on_tray_restore, default=True),
            item("録音保存先フォルダを開く", self._tray_action(self._open_output_folder)),
            SEPARATOR,
            item("終了する", self._on_tray_quit),
        ]
        return pystray.Menu(*items)

    def _show_tray_icon(self):
        """タスクトレイアイコンを表示する（未生成なら生成する）"""
        if self._tray_icon is not None:
            return
        self._tray_icon = pystray.Icon(
            "RecR", self._create_tray_image(), self._tray_title(), self._build_tray_menu()
        )
        self._tray_icon.run_detached()

    def _hide_tray_icon(self):
        """タスクトレイアイコンを非表示にする"""
        if self._tray_icon is not None:
            self._tray_icon.stop()
            self._tray_icon = None

    def _update_tray_icon_state(self):
        """録音の開始/終了と毎分の更新で、表示中のタスクトレイアイコンの見た目・ツールチップ・
        メニューを今の状態に合わせる"""
        if self._tray_icon is None:
            return
        try:
            self._tray_icon.icon = self._create_tray_image()
            self._tray_icon.title = self._tray_title()
            self._tray_icon.menu = self._build_tray_menu()
        except Exception:
            logger.exception("タスクトレイアイコンの更新に失敗しました")

    def start_in_tray(self):
        """ログイン時の自動起動（--tray付き）: ウィンドウを出さずにタスクトレイに入れておく"""
        self.root.withdraw()
        self._show_tray_icon()

    def _save_window_state(self):
        """ウィンドウの大きさ・位置・最大化・開いているタブを保存する（次の起動で元に戻す）

        ×ボタンでトレイに入れるときと終了するときに呼ぶ。最大化中は、戻したときの
        大きさが分からないため、前に保存した大きさ・位置をそのまま残す。
        """
        values = {'last_tab': getattr(self, '_current_tab', None)}
        try:
            state = self.root.state()
            if state == 'zoomed':
                values['window_zoomed'] = True
            elif state == 'normal':
                values['window_zoomed'] = False
                values['window_geometry'] = self.root.wm_geometry()
        except Exception:
            logger.exception("ウィンドウの状態を取得できませんでした")
        self.manager.save_settings(values)

    def _restore_window_state(self, settings):
        """前回保存したウィンドウの大きさ・位置・最大化を戻す

        画面の構成が変わって（外部モニターを外したなど）見えない位置になる場合は、位置は戻さない。
        トレイに入れたまま起動したときは、最大化は最初に表示したときに行う（_apply_pending_zoom）。
        """
        match = re.fullmatch(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", settings.get('window_geometry') or "")
        if match:
            width, height, x, y = map(int, match.groups())
            if width >= 400 and height >= 300:
                if _title_bar_visible(x, y, width):
                    self.root.geometry(f"{width}x{height}+{x}+{y}")
                else:
                    self.root.geometry(f"{width}x{height}")
        self._pending_zoom = bool(settings.get('window_zoomed'))
        if self.root.state() != 'withdrawn':
            self._apply_pending_zoom()

    def _restore_last_tab(self, settings):
        tab = settings.get('last_tab')
        if tab in self._tab_frames:
            self.select_tab(tab)

    def _apply_pending_zoom(self):
        """トレイに入れたまま起動したときは、最初に表示したときに最大化する"""
        if getattr(self, '_pending_zoom', False):
            self._pending_zoom = False
            self.root.state('zoomed')

    def _sync_launch_at_login(self, show_error=False):
        """「ログイン時に起動する」の設定に合わせて、Windowsのスタートアップ登録を揃える

        起動時にも呼び、exeを移動していたら今の場所で登録し直す。
        """
        try:
            autostart.sync(self.launch_at_login_var.get())
        except OSError as e:
            logger.exception("ログイン時の起動の登録・削除に失敗しました")
            if show_error:
                messagebox.showerror(
                    "設定", f"ログイン時の起動の設定を変更できませんでした:\n{e}"
                )

    def _on_launch_at_login_changed(self):
        self.manager.save_settings({'launch_at_login': self.launch_at_login_var.get()})
        self._sync_launch_at_login(show_error=True)

    def _notify_via_tray(self, title, message):
        """タスクトレイアイコン経由でバルーン通知を出す（アイコン未表示なら何もしない）"""
        if self._tray_icon is None:
            return
        try:
            self._tray_icon.notify(message, title)
        except Exception:
            logger.exception("タスクトレイ通知の表示に失敗しました")

    def _on_tray_restore(self, icon=None, item=None):
        """タスクトレイアイコンのクリック/「表示」選択時: ウィンドウを元に戻す

        pystrayのコールバックは専用スレッドで呼ばれるため、Tkの操作はafter経由でメインスレッドに委譲する
        """
        self.root.after(0, self._restore_window)

    def _restore_window(self):
        self._hide_tray_icon()
        self.root.deiconify()
        self._apply_pending_zoom()
        self.root.lift()
        self.root.focus_force()

    def _on_tray_quit(self, icon=None, item=None):
        """タスクトレイメニューの「終了する」選択時: アプリを終了する"""
        self.root.after(0, self.quit_app)

    def quit_app(self):
        """アプリを終了する（メニューの「終了」、またはタスクトレイの「終了」から呼ばれる）

        録音中・取得中のとき、またはQUIT_WARN_WITHIN以内に始まる予約があるときは、
        確かめてから終了する。了承が得られたら、再生中・録音中の処理を停止してから終了する
        """
        lines = []
        parts = []
        if self._active_recordings:
            parts.append(f"録音中（{'、'.join(self._recording_station_names())}）")
        if self._active_downloads:
            titles = "、".join(
                f"{e['station']}「{e['title']}」" for e in self._active_downloads.values()
            )
            parts.append(f"タイムフリー取得中（{titles}）")
        if parts:
            lines.append(f"現在{'・'.join(parts)}です。\n終了すると中断されます。")
        now = datetime.now()
        upcoming = reservation_logic.upcoming_reservations(
            self.manager.load_reservations(), now=now, within=self.QUIT_WARN_WITHIN
        )
        if upcoming:
            hours = int(self.QUIT_WARN_WITHIN.total_seconds() // 3600)
            if lines:
                lines.append("")
            lines.append(f"{hours}時間以内に始まる予約があります。終了すると録音されません。")
            lines += [f"・{self._reservation_line(*entry, now)}" for entry in upcoming[:3]]
            if len(upcoming) > 3:
                lines.append(f"ほか{len(upcoming) - 3}件")
        if lines and not messagebox.askyesno(
            "終了確認", "\n".join(lines) + "\n\n終了してもよろしいですか？"
        ):
            return
        self._save_window_state()
        self._hide_tray_icon()
        if self._eq_update_job:
            self.root.after_cancel(self._eq_update_job)
            self._eq_update_job = None
        if self._recording_watch_job:
            self.root.after_cancel(self._recording_watch_job)
            self._recording_watch_job = None
        if self._reservation_check_job:
            self.root.after_cancel(self._reservation_check_job)
            self._reservation_check_job = None
        if self._reservation_list_refresh_job:
            self.root.after_cancel(self._reservation_list_refresh_job)
            self._reservation_list_refresh_job = None
        if self._program_guide_refresh_job:
            self.root.after_cancel(self._program_guide_refresh_job)
            self._program_guide_refresh_job = None
        if self._full_refresh_check_job:
            self.root.after_cancel(self._full_refresh_check_job)
            self._full_refresh_check_job = None
        if self._missed_recovery_job:
            self.root.after_cancel(self._missed_recovery_job)
            self._missed_recovery_job = None
        if self._cm_fp_check_job:
            self.root.after_cancel(self._cm_fp_check_job)
            self._cm_fp_check_job = None
        self.cm_fp_collector.stop("アプリ終了", wait=3, resume_later=True)
        self.cm_chapterer.stop()
        self.manager.stop_playback()
        self.manager.stop_recording()
        self.manager.stop_all_downloads()
        self.root.destroy()
