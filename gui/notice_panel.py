"""「お知らせ」タブ（GitHub上のNOTICE.mdを表示）"""

import tkinter as tk
from tkinter import ttk
import hashlib
import logging
import threading

import requests

from gui import notice_markdown

logger = logging.getLogger(__name__)


class NoticePanelMixin:
    # 広告枠（将来用）。広告が無い間は出さず、本文を全幅にする
    NOTICE_AD_SIZE = (336, 280)
    NOTICE_AD_ENABLED = False

    def _setup_notice_panel(self, parent):
        """「お知らせ」タブをセットアップ

        GitHub上のNOTICE.md（NOTICE_URL）を取得し、見出しと箇条書きを整えて表示する
        （Markdownの記号は見せない。notice_markdown.render）。
        """
        notice_frame = ttk.Frame(parent, padding=(16, 12))
        notice_frame.pack(fill=tk.BOTH, expand=True)

        header = ttk.Frame(notice_frame)
        header.pack(fill=tk.X, pady=(0, 8))
        self.notice_status_var = tk.StringVar(value="")
        ttk.Label(header, textvariable=self.notice_status_var, style="Small.TLabel").pack(
            side=tk.LEFT
        )
        ttk.Button(header, text="更新", command=self._refresh_notice).pack(side=tk.RIGHT)

        body = ttk.Frame(notice_frame)
        body.pack(fill=tk.BOTH, expand=True)

        # 右側の広告枠。NOTICE_AD_ENABLED のときだけ出す（読み込み処理はまだ無い）
        width, height = self.NOTICE_AD_SIZE
        self.notice_ad_frame = ttk.Frame(body, width=width)
        ttk.Label(self.notice_ad_frame, text="広告", style="Small.TLabel").pack(anchor=tk.W)
        self.notice_ad_slot = ttk.Frame(self.notice_ad_frame, width=width, height=height, style="Panel.TFrame")
        self.notice_ad_slot.pack()
        self.notice_ad_slot.pack_propagate(False)
        self._set_notice_ad_visible(self.NOTICE_AD_ENABLED)

        self.notice_text_border = tk.Frame(body, highlightthickness=1)
        self.notice_text_border.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar = ttk.Scrollbar(self.notice_text_border, orient=tk.VERTICAL)
        self.notice_text = tk.Text(
            self.notice_text_border, wrap=tk.WORD, state=tk.DISABLED, relief=tk.FLAT,
            padx=22, pady=18, yscrollcommand=scrollbar.set, borderwidth=0, highlightthickness=0,
            cursor="arrow", spacing1=2, spacing3=2,
        )
        scrollbar.config(command=self.notice_text.yview)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.notice_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # 前回お知らせタブを開いたときの内容（これと違えばタブに印を付ける）
        self._notice_seen_hash = self.manager.load_settings().get('notice_seen_hash')
        self._notice_hash = None
        self._apply_notice_theme()
        self._set_notice_text("読み込み中…")

    def _set_notice_ad_visible(self, visible):
        if visible:
            self.notice_ad_frame.pack(side=tk.RIGHT, fill=tk.Y, padx=(16, 0))
        else:
            self.notice_ad_frame.pack_forget()

    def _get_notice_colors(self):
        """現在のテーマに応じたお知らせ欄（tk.Text）の配色を返す

        tk.Textもtk.Menu/tk.Canvasと同様にttkテーマの管理外のため、テーマ切り替え時に
        自前で配色し直す必要がある
        """
        return {
            'background': self.colors['panel'], 'foreground': self.colors['fg'],
            'insertbackground': self.colors['fg'], 'selectbackground': self.colors['sel'],
            'selectforeground': self.colors['fg'],
        }

    def _apply_notice_theme(self):
        """お知らせ欄（tk.Text）に、現在のテーマの配色と見出しの書体を反映し直す"""
        if not hasattr(self, 'notice_text'):
            return
        c = self.colors
        text = self.notice_text
        text.configure(font=(c['font'], 10), **self._get_notice_colors())
        self.notice_text_border.configure(
            background=c['panel'], highlightbackground=c['line'], highlightcolor=c['line']
        )
        text.tag_configure("h1", font=(c['head_font'], 14, "bold"), spacing3=6)
        text.tag_configure("h2", font=(c['head_font'], 12, "bold"), spacing1=6, spacing3=4)
        text.tag_configure("h3", font=(c['head_font'], 11, "bold"), spacing1=4, spacing3=2)
        text.tag_configure("para", foreground=c['fg'], spacing3=4)
        text.tag_configure("bullet1", lmargin1=6, lmargin2=24, tabs=(24,))
        text.tag_configure("bullet2", lmargin1=30, lmargin2=48, tabs=(48,), foreground=c['sub'])
        text.tag_configure("gap", font=(c['font'], 5))

    def _refresh_notice(self):
        """お知らせ欄の内容をGitHubから取得し直す（バックグラウンドスレッドで実行）"""
        self.notice_status_var.set("取得中…")
        thread = threading.Thread(target=self._fetch_notice_worker, daemon=True)
        thread.start()

    def _fetch_notice_worker(self):
        """バックグラウンドスレッド本体: NOTICE_URLからテキストを取得する。
        Tkinterウィジェットには一切触れず、完了後の反映はroot.after経由で行う。
        """
        try:
            res = requests.get(self.NOTICE_URL, timeout=8)
            res.raise_for_status()
            text = res.text.strip() or "（お知らせはありません）"
            status = ""
        except Exception as e:
            logger.warning(f"お知らせの取得に失敗しました: {e}")
            text = "お知らせを取得できませんでした。\nネットワーク接続を確認して「更新」を押してください。"
            status = "取得失敗"
        self.root.after(0, self._set_notice_text, text, status)

    def _set_notice_text(self, text, status=""):
        """お知らせ欄の内容を差し替える（メインスレッド専用）。内容が変わっていればタブに印を付ける"""
        self._notice_raw_text = text
        widget = self.notice_text
        widget.configure(state=tk.NORMAL)
        widget.delete("1.0", tk.END)
        for chunk, tag in notice_markdown.render(text):
            widget.insert(tk.END, chunk, (tag,))
        widget.configure(state=tk.DISABLED)
        self.notice_status_var.set(status)
        # 取得できたお知らせだけを「既読かどうか」の比較に使う
        if not status and text not in ("読み込み中…",):
            self._notice_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
            if getattr(self, '_current_tab', None) == "notice":
                self._mark_notice_seen()
            else:
                self._set_tab_badge("notice", self._notice_hash != self._notice_seen_hash)

    def _mark_notice_seen(self):
        """お知らせタブを開いたら、印を消して今の内容を既読として覚える"""
        self._set_tab_badge("notice", False)
        if self._notice_hash and self._notice_hash != self._notice_seen_hash:
            self._notice_seen_hash = self._notice_hash
            self.manager.save_settings({'notice_seen_hash': self._notice_hash})
