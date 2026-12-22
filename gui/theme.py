"""画面の色とフォント（モダン／レトロ）の定義と、ttkスタイルへの反映

色とフォントはこのファイルだけに書き、画面側には直接書かない。
ttkの部品はスタイルで、tkの部品（メニュー・テキスト・キャンバスなど）は
各画面が THEME の値を読んで描き直すことで、テーマ切り替えに追従する。
"""

import tkinter as tk
from tkinter import ttk
from tkinter import font as tkfont

DEFAULT_THEME = "modern"
THEME_NAMES = {"modern": "モダン", "retro": "レトロ"}

_THEMES = {
    "modern": {
        "bg": "#f7f8fa",            # 背景
        "panel": "#ffffff",         # パネル・入力欄・一覧
        "bar_bg": "#ffffff",        # 上部バーの背景
        "bar_fg": "#18202c",        # 上部バーの文字
        "fg": "#18202c",            # 文字
        "sub": "#566072",           # 補足文字
        "line": "#dde1e8",          # 罫線
        "accent": "#1d5bd6",        # アクセント
        "on_accent": "#ffffff",     # アクセント上の文字
        "sel": "#e6eefc",           # 予約・選択の塗り
        "rec": "#c0262d",           # 録音・現在時刻線・削除
        # 番組表
        "past_fill": "#e4e6ea",
        "past_outline": "#b4bac4",
        "unaired_fill": "#fbe9ea",
        "unaired_outline": "#e3b4b7",
        "radiru_outline": "#137a4b",
        "radiru_mark_fill": "#e3f3ea",
        "link": "#1d5bd6",
        "scrim": "#000000",         # ダイアログの後ろを暗くする幕
        # フォント
        "font": "Yu Gothic UI",
        "head_font": "Yu Gothic UI",
    },
    "retro": {
        "bg": "#f1e8d5",
        "panel": "#fbf6e9",
        "bar_bg": "#3d2b20",
        "bar_fg": "#f6ecd6",
        "fg": "#2e2119",
        "sub": "#6b5645",
        "line": "#cdbb9a",
        "accent": "#a32a1f",
        "on_accent": "#fff6e4",
        "sel": "#f3d9c4",
        "rec": "#a32a1f",
        "past_fill": "#ddd5c4",
        "past_outline": "#b3a68c",
        "unaired_fill": "#eadde3",
        "unaired_outline": "#bf9ca9",
        "radiru_outline": "#2f6b3a",
        "radiru_mark_fill": "#e2e8d6",
        "link": "#1f4e79",
        "scrim": "#1a120c",
        "font": "Yu Gothic UI",
        "head_font": "Yu Mincho",
    },
}

# メーターとタスクトレイのアイコンは「機材」の見た目なので、テーマによらず同じ色にする
METER = {
    "led_off": "#262626",
    "led_low": "#3fdd6a",
    "led_mid": "#f5c542",
    "led_high": "#ff4d4d",
    "led_peak": "#ffffff",
    "led_bg": "#141414",
    "bezel": "#000000",
    "face": "#f2ead9",
    "frame": "#1a1a1a",
    "scale": "#4a4a4a",
    "red_zone": "#c1392b",
    "needle": "#a02020",
    "logo": "#1a1a1a",
    "logo_font": "Times New Roman",
}
TRAY = {"idle": "#3a6ea5", "recording": "#c1392b", "hole": "#ffffff"}

BASE_FONT_SIZE = 10
SCRIM_ALPHA = 0.35  # ダイアログの後ろの幕の濃さ（0〜1）


def normalize_name(name):
    """保存されたテーマ名を、今のテーマ名にそろえる（知らない名前はモダン）"""
    return name if name in _THEMES else DEFAULT_THEME


def colors(name):
    return dict(_THEMES[normalize_name(name)])


def _mix(color_a, color_b, ratio):
    """2色を混ぜる（ratio=0でa、1でb）。押したときの色などに使う"""
    a = [int(color_a[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(color_b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * ratio):02x}" for x, y in zip(a, b))


def _check_image(size, fill, border, mark):
    """チェックボックスの四角を描く。markがNoneなら印なし。
    右側を空けて、文字との間をあける。4倍で描いてから縮めて、斜めの線を滑らかにする"""
    from PIL import Image, ImageDraw

    k = 4
    gap = max(4, size // 3)
    img = Image.new("RGBA", ((size + gap) * k, size * k), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    s = size * k
    draw.rectangle([0, 0, s - 1, s - 1], fill=fill, outline=border, width=k)
    if mark:
        points = [(s * 0.22, s * 0.52), (s * 0.42, s * 0.72), (s * 0.78, s * 0.30)]
        draw.line(points, fill=mark, width=round(s * 0.13), joint="curve")
    return img.resize((size + gap, size), Image.LANCZOS)


# 作ったPhotoImageは、消されないようにここで持っておく（ウィンドウごと・テーマごと）
_check_images = {}


def _use_check_images(root, style, name, c):
    """clamのチェックボックスは印が「×」なので、見本どおり「✓」の画像に差し替える"""
    from PIL import ImageTk

    key = (str(root), id(root.tk), name)
    element = f"RecR_{name}.Checkbutton.indicator"
    if key not in _check_images:
        size = max(13, round(14 * root.winfo_fpixels("1i") / 96))
        disabled_fill = c["bg"]
        images = {
            "off": _check_image(size, c["panel"], c["sub"], None),
            "on": _check_image(size, c["accent"], c["accent"], c["on_accent"]),
            "off_disabled": _check_image(size, disabled_fill, c["line"], None),
            "on_disabled": _check_image(size, disabled_fill, c["line"], c["sub"]),
        }
        photos = {k: ImageTk.PhotoImage(v, master=root) for k, v in images.items()}
        _check_images[key] = photos
        try:
            style.element_create(
                element, "image", photos["off"],
                ("selected", "disabled", photos["on_disabled"]),
                ("disabled", photos["off_disabled"]),
                ("selected", photos["on"]),
            )
        except tk.TclError:
            pass  # 同じウィンドウで作り済み
    style.layout("TCheckbutton", [
        ("Checkbutton.padding", {"sticky": "nswe", "children": [
            (element, {"side": "left", "sticky": ""}),
            ("Checkbutton.focus", {"side": "left", "sticky": "w", "children": [
                ("Checkbutton.label", {"sticky": "nswe"}),
            ]}),
        ]}),
    ])


def _apply_frame_styles(style, c, body, head):
    """上部バー・録音中の帯・タブ・ステータス行・録音メニューの見た目"""
    size = BASE_FONT_SIZE
    # 上部バー（レトロでは暗い色）
    style.configure("Bar.TFrame", background=c["bar_bg"])
    style.configure("Logo.TLabel", background=c["bar_bg"], foreground=c["bar_fg"],
                    font=(head, size + 8, "bold"))
    style.configure("Rec.TButton", foreground=c["rec"], font=(body, size, "bold"))
    style.map("Rec.TButton", foreground=[("disabled", c["sub"])])
    style.configure("Drop.TButton", padding=(6, 4), font=(body, size - 2))
    # 録音中・取得中の帯（進行中だけ出す）
    style.configure("Strip.TFrame", background=c["sel"])
    style.configure("Strip.TLabel", background=c["sel"], foreground=c["fg"])
    style.configure("StripRec.TLabel", background=c["sel"], foreground=c["rec"], font=(body, size, "bold"))
    style.configure("StripInfo.TLabel", background=c["sel"], foreground=c["fg"], font=(body, size, "bold"))
    style.configure("Strip.TButton", padding=(6, 1))
    style.configure(
        "Strip.Horizontal.TProgressbar", background=c["accent"], troughcolor=c["panel"],
        bordercolor=c["line"], lightcolor=c["accent"], darkcolor=c["accent"], thickness=6,
    )
    # タブ。ttkのタブは見本の形（文字＋下線）にできないので、自前のタブ列を使い、
    # Notebook のタブは隠す
    style.layout("Hidden.TNotebook.Tab", [])
    style.configure("Hidden.TNotebook", background=c["bg"], borderwidth=0, bordercolor=c["bg"],
                    lightcolor=c["bg"], darkcolor=c["bg"], tabmargins=0)
    style.configure("TabBar.TFrame", background=c["panel"])
    style.configure("Tab.TLabel", background=c["panel"], foreground=c["sub"], padding=(18, 10, 18, 7),
                    font=(head, size + 1, "bold"))
    style.configure("TabOn.TLabel", background=c["panel"], foreground=c["accent"], padding=(18, 10, 18, 7),
                    font=(head, size + 1, "bold"))
    style.configure("TabLine.TFrame", background=c["panel"])
    style.configure("TabLineOn.TFrame", background=c["accent"])
    style.configure("TabBadge.TLabel", background=c["panel"], foreground=c["rec"],
                    font=(body, size - 2, "bold"))
    # ステータス行
    style.configure("Status.TFrame", background=c["bg"])
    style.configure("Status.TLabel", background=c["bg"], foreground=c["sub"], font=(body, size - 1))
    # 録音メニュー（パネル色の上に置く部品）
    style.configure("Popup.TFrame", background=c["panel"])
    style.configure("Popup.TLabel", background=c["panel"], foreground=c["fg"])
    style.configure("PopupSub.TLabel", background=c["panel"], foreground=c["sub"], font=(body, size - 1))
    style.configure("Popup.TRadiobutton", background=c["panel"])
    style.map("Popup.TRadiobutton", background=[("active", c["panel"])])
    style.configure("Chip.TButton", padding=(8, 2))
    # ダイアログ（パネル色の上に置く部品）
    style.configure("Dialog.TFrame", background=c["panel"])
    style.configure("Dialog.TLabel", background=c["panel"], foreground=c["fg"])
    style.configure("DialogSub.TLabel", background=c["panel"], foreground=c["sub"], font=(body, size - 1))
    style.configure("DialogHead.TLabel", background=c["panel"], foreground=c["fg"],
                    font=(head, size + 4, "bold"))
    style.configure("DialogSection.TLabel", background=c["panel"], foreground=c["fg"],
                    font=(head, size + 1, "bold"))
    style.configure("DialogLine.TFrame", background=c["line"])
    for widget in ("TCheckbutton", "TRadiobutton"):
        style.configure(f"Dialog.{widget}", background=c["panel"], focuscolor=c["panel"])
        style.map(f"Dialog.{widget}", background=[("active", c["panel"])])
    style.configure("Calendar.TButton", padding=(2, 3), width=3, anchor="center")
    style.configure("CalendarToday.TButton", padding=(2, 3), width=3, anchor="center",
                    font=(body, size, "bold"), foreground=c["accent"])
    style.configure("Calendar.Accent.TButton", padding=(2, 3), width=3, anchor="center")
    style.configure("Wide.Accent.TButton", padding=(10, 8))
    # 番組表の「今週／次の週／過去7日」。選んでいるものを塗る
    style.configure(
        "Toggle.Toolbutton", background=c["panel"], foreground=c["fg"], bordercolor=c["line"],
        lightcolor=c["panel"], darkcolor=c["panel"], padding=(12, 5), relief="solid", anchor="center",
    )
    style.map(
        "Toggle.Toolbutton",
        background=[("selected", c["sel"]), ("active", c["sel"])],
        lightcolor=[("selected", c["sel"]), ("active", c["sel"])],
        darkcolor=[("selected", c["sel"]), ("active", c["sel"])],
        relief=[("selected", "solid")],
    )
    style.configure("Placeholder.TEntry", foreground=c["sub"])
    style.configure("Heading.TLabel", font=(body, size + 1, "bold"))
    style.configure("Legend.TLabel", background=c["bg"], foreground=c["sub"], font=(body, size - 1))


def apply(root, name):
    """テーマをttkスタイルと既定フォントに反映する。戻り値はそのテーマの色"""
    c = colors(name)
    body, head = c["font"], c["head_font"]

    for font_name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont", "TkCaptionFont"):
        try:
            tkfont.nametofont(font_name, root=root).configure(family=body, size=BASE_FONT_SIZE)
        except tk.TclError:
            pass

    style = ttk.Style(root)
    style.theme_use("clam")
    pressed = _mix(c["panel"], c["fg"], 0.08)
    accent_hover = _mix(c["accent"], "#000000", 0.12)

    style.configure(
        ".", background=c["bg"], foreground=c["fg"], bordercolor=c["line"],
        lightcolor=c["panel"], darkcolor=c["line"], troughcolor=c["bg"],
        focuscolor=c["accent"], selectbackground=c["sel"], selectforeground=c["fg"],
        insertcolor=c["fg"], fieldbackground=c["panel"], arrowcolor=c["sub"],
        font=(body, BASE_FONT_SIZE),
    )
    style.map(".", foreground=[("disabled", c["sub"])])

    style.configure("TFrame", background=c["bg"])
    style.configure("Panel.TFrame", background=c["panel"])
    style.configure("TLabel", background=c["bg"], foreground=c["fg"])
    style.configure("Sub.TLabel", foreground=c["sub"])
    style.configure("Small.TLabel", foreground=c["sub"], font=(body, BASE_FONT_SIZE - 2))
    style.configure("Info.TLabel", foreground=c["accent"])
    style.configure("Rec.TLabel", foreground=c["rec"])
    style.configure("Title.TLabel", font=(head, BASE_FONT_SIZE + 6, "bold"))
    style.configure("Indicator.TLabel", foreground=c["rec"], font=(body, BASE_FONT_SIZE + 2, "bold"))

    style.configure(
        "TButton", background=c["panel"], foreground=c["fg"], bordercolor=c["line"],
        lightcolor=c["panel"], darkcolor=c["panel"], padding=(10, 4), relief="solid",
        focuscolor=c["panel"],
        # clam の既定（最低11文字分）だと短いボタンが間延びするので、文字に合わせる
        width=-4,
    )
    style.map(
        "TButton",
        background=[("disabled", c["bg"]), ("pressed", pressed), ("active", c["sel"])],
        lightcolor=[("disabled", c["bg"]), ("pressed", pressed), ("active", c["sel"])],
        darkcolor=[("disabled", c["bg"]), ("pressed", pressed), ("active", c["sel"])],
        bordercolor=[("focus", c["accent"])],
    )
    style.configure(
        "Accent.TButton", background=c["accent"], foreground=c["on_accent"],
        bordercolor=c["accent"], lightcolor=c["accent"], darkcolor=c["accent"],
        focuscolor=c["accent"], font=(body, BASE_FONT_SIZE, "bold"),
    )
    style.map(
        "Accent.TButton",
        background=[("disabled", c["line"]), ("pressed", accent_hover), ("active", accent_hover)],
        lightcolor=[("disabled", c["line"]), ("pressed", accent_hover), ("active", accent_hover)],
        darkcolor=[("disabled", c["line"]), ("pressed", accent_hover), ("active", accent_hover)],
        foreground=[("disabled", c["panel"])],
        bordercolor=[("disabled", c["line"])],
    )
    style.configure("Danger.TButton", foreground=c["rec"])
    style.map("Danger.TButton", foreground=[("disabled", c["line"])])

    # 「モダン／レトロ」のような、選んだほうが塗られる切り替えボタン
    style.configure(
        "Segment.Toolbutton", background=c["panel"], foreground=c["fg"], bordercolor=c["line"],
        lightcolor=c["panel"], darkcolor=c["panel"], padding=(12, 5), relief="solid",
        anchor="center",
    )
    style.map(
        "Segment.Toolbutton",
        background=[("selected", c["accent"]), ("active", c["sel"])],
        lightcolor=[("selected", c["accent"]), ("active", c["sel"])],
        darkcolor=[("selected", c["accent"]), ("active", c["sel"])],
        foreground=[("selected", c["on_accent"])],
        bordercolor=[("selected", c["accent"])],
        relief=[("selected", "solid")],
    )

    for widget in ("TEntry", "TCombobox", "TSpinbox"):
        style.configure(
            widget, fieldbackground=c["panel"], foreground=c["fg"], bordercolor=c["line"],
            lightcolor=c["panel"], darkcolor=c["panel"], background=c["panel"],
            arrowcolor=c["sub"], padding=(6, 3),
        )
        style.map(
            widget,
            fieldbackground=[("readonly", c["panel"]), ("disabled", c["bg"])],
            foreground=[("disabled", c["sub"])],
            bordercolor=[("focus", c["accent"])],
            lightcolor=[("focus", c["panel"])],
            background=[("active", c["panel"]), ("pressed", c["panel"])],
            selectbackground=[("readonly", c["panel"]), ("!readonly", c["sel"])],
            selectforeground=[("readonly", c["fg"]), ("!readonly", c["fg"])],
        )

    _use_check_images(root, style, normalize_name(name), c)
    for widget in ("TCheckbutton", "TRadiobutton"):
        style.configure(
            widget, background=c["bg"], foreground=c["fg"], indicatorbackground=c["panel"],
            indicatorforeground=c["on_accent"], upperbordercolor=c["sub"], lowerbordercolor=c["sub"],
            focuscolor=c["bg"],
        )
        style.map(
            widget,
            background=[("active", c["bg"])],
            indicatorbackground=[("disabled", c["bg"]), ("selected", c["accent"]), ("pressed", c["sel"])],
            upperbordercolor=[("selected", c["accent"])],
            lowerbordercolor=[("selected", c["accent"])],
            foreground=[("disabled", c["sub"])],
        )

    style.configure("TLabelframe", background=c["bg"], bordercolor=c["line"], lightcolor=c["bg"], darkcolor=c["bg"])
    style.configure("TLabelframe.Label", background=c["bg"], foreground=c["sub"])

    style.configure("TNotebook", background=c["bg"], bordercolor=c["line"], lightcolor=c["bg"],
                    darkcolor=c["bg"], tabmargins=(0, 0, 0, 0))
    style.configure(
        "TNotebook.Tab", background=c["bg"], foreground=c["sub"], bordercolor=c["bg"],
        lightcolor=c["bg"], darkcolor=c["bg"], padding=(16, 6), font=(head, BASE_FONT_SIZE + 1, "bold"),
        focuscolor=c["bg"],
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", c["bg"]), ("active", c["bg"])],
        foreground=[("selected", c["accent"]), ("active", c["fg"])],
        lightcolor=[("selected", c["accent"])],
        expand=[("selected", (0, 0, 0, 0))],
    )

    style.configure(
        "Treeview", background=c["panel"], fieldbackground=c["panel"], foreground=c["fg"],
        bordercolor=c["line"], lightcolor=c["panel"], darkcolor=c["panel"], rowheight=32,
    )
    style.map(
        "Treeview",
        background=[("selected", c["sel"])],
        foreground=[("selected", c["fg"])],
    )
    style.configure(
        "Treeview.Heading", background=c["sel"], foreground=c["fg"], bordercolor=c["line"],
        lightcolor=c["sel"], darkcolor=c["sel"], relief="flat", padding=(8, 7),
        font=(body, BASE_FONT_SIZE, "bold"),
    )
    style.map("Treeview.Heading", background=[("active", c["sel"])])
    # ダイアログの中の一覧は、行を詰めて高さを抑える
    style.configure("Compact.Treeview", rowheight=24)
    style.configure("Compact.Treeview.Heading", padding=(6, 3))

    style.configure(
        "TScrollbar", background=c["line"], troughcolor=c["bg"], bordercolor=c["bg"],
        lightcolor=c["line"], darkcolor=c["line"], arrowcolor=c["sub"], gripcount=0,
    )
    style.map("TScrollbar", background=[("active", c["sub"])])
    style.configure(
        "TProgressbar", background=c["accent"], troughcolor=c["line"], bordercolor=c["line"],
        lightcolor=c["accent"], darkcolor=c["accent"],
    )
    style.configure("TSeparator", background=c["line"])

    _apply_frame_styles(style, c, body, head)

    # Comboboxの開いたときの一覧（tkのListbox）。これから作るものは option で、
    # 作成済みのものは呼び出し側が refresh_combobox_lists で塗り直す
    for pattern, value in (
        ("*TCombobox*Listbox.background", c["panel"]),
        ("*TCombobox*Listbox.foreground", c["fg"]),
        ("*TCombobox*Listbox.selectBackground", c["sel"]),
        ("*TCombobox*Listbox.selectForeground", c["fg"]),
        ("*TCombobox*Listbox.font", (body, BASE_FONT_SIZE)),
        # ダイアログ（tk.Toplevel）の地の色
        ("*Toplevel.background", c["bg"]),
    ):
        root.option_add(pattern, value)

    root.configure(background=c["bg"])
    return c


def refresh_combobox_lists(widget, c):
    """作成済みのComboboxの一覧（ポップダウン）の色を塗り直す"""
    if isinstance(widget, ttk.Combobox):
        try:
            popdown = widget.tk.call("ttk::combobox::PopdownWindow", widget)
            widget.tk.call(
                f"{popdown}.f.l", "configure", "-background", c["panel"], "-foreground", c["fg"],
                "-selectbackground", c["sel"], "-selectforeground", c["fg"],
            )
        except tk.TclError:
            pass
    for child in widget.winfo_children():
        refresh_combobox_lists(child, c)


def menu_colors(c):
    """tk.Menu の配色。チェック・ラジオの印（selectcolor）は背景と必ず違う色にする"""
    return {
        "background": c["panel"], "foreground": c["fg"],
        "activebackground": c["sel"], "activeforeground": c["fg"],
        "selectcolor": c["accent"], "disabledforeground": c["sub"],
    }
