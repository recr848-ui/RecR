"""録音保存先の空き容量の定期確認と警告"""

from datetime import datetime
from tkinter import messagebox
import logging
import shutil
import threading

logger = logging.getLogger(__name__)

_GB = 1024 ** 3
_MB = 1024 ** 2


def free_bytes(folder):
    """folder のあるドライブの空き容量（バイト）。調べられなければ None

    フォルダがまだ無ければ（消された等）、存在する親フォルダで調べる。
    """
    for path in (folder, *folder.parents):
        try:
            return shutil.disk_usage(path).free
        except FileNotFoundError:
            continue
        except OSError as e:
            logger.debug(f"空き容量を調べられませんでした: {path} ({e})")
            return None
    return None


def format_free(size):
    return f"{size / _GB:.1f}GB" if size >= _GB else f"{size // _MB}MB"


class DiskWatchMixin:
    # 起動直後は番組表の自動更新などと重ならないよう少し待つ
    DISK_CHECK_STARTUP_DELAY_MS = 10 * 1000
    DISK_CHECK_INTERVAL_MS = 10 * 60 * 1000
    # 空きがこれを下回ったら知らせる（1時間の録音は、radikoのAACで約22MB、MP3の320kbpsで約144MB）
    DISK_LOW_BYTES = 2 * _GB
    # ここまで減ったら、録音が失敗するおそれがあるとして改めて知らせる
    DISK_CRITICAL_BYTES = 500 * _MB

    def _setup_disk_watch(self):
        self._disk_check_in_progress = False
        # 最後に知らせた (段階, 日付)。段階は 0=十分 1=少ない 2=残りわずか
        self._disk_warned = (0, None)
        self._disk_dialog_open = False
        self._disk_check_job = self.root.after(self.DISK_CHECK_STARTUP_DELAY_MS, self._check_disk_space)

    def _check_disk_space(self):
        """バックグラウンドで保存先の空き容量を調べる

        保存先がつながらないネットワークドライブだと応答に時間がかかり、
        メインスレッドで調べると画面が固まるため。
        """
        if not self._disk_check_in_progress:
            self._disk_check_in_progress = True
            folder = self.manager.output_dir

            def worker():
                try:
                    free = free_bytes(folder)
                    if free is not None:
                        self.root.after(0, self._on_disk_space_checked, folder, free)
                except Exception:
                    logger.exception("空き容量の確認でエラーが発生しました")
                finally:
                    self._disk_check_in_progress = False

            threading.Thread(target=worker, name="disk-check", daemon=True).start()
        self._disk_check_job = self.root.after(self.DISK_CHECK_INTERVAL_MS, self._check_disk_space)

    def _on_disk_space_checked(self, folder, free, today=None):
        """空き容量が少なければ知らせる（メインスレッドで実行）

        同じ段階のあいだは1日1回だけ。さらに減って次の段階に入ったときは、その日でも知らせる。
        """
        today = today or datetime.now().date()
        level = 2 if free < self.DISK_CRITICAL_BYTES else 1 if free < self.DISK_LOW_BYTES else 0
        if level == 0:
            self._disk_warned = (0, None)
            return
        warned_level, warned_date = self._disk_warned
        if warned_date == today and level <= warned_level:
            return
        self._disk_warned = (level, today)
        logger.warning(f"録音保存先の空き容量が少なくなっています: {folder} 残り{format_free(free)}")
        consequence = (
            "このままでは録音に失敗するおそれがあります。" if level == 2
            else "いっぱいになると録音できなくなります。"
        )
        self._notify_disk_warning(
            f"録音保存先の空き容量が残り{format_free(free)}です。\n"
            f"{consequence}不要なファイルを削除してください。\n保存先: {folder}"
        )

    def _notify_disk_warning(self, message):
        """トレイ常駐中なら通知、そうでなければダイアログで知らせる"""
        if self._tray_icon is not None:
            self._notify_via_tray("空き容量の警告", message)
            return
        if self._disk_dialog_open:
            # 前の警告が閉じられていない（席を外している等）。何枚も重ねない
            return
        self._disk_dialog_open = True
        try:
            messagebox.showwarning("空き容量の警告", message)
        finally:
            self._disk_dialog_open = False
