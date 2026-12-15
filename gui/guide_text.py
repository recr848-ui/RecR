"""番組表に出す文字の整え（表示だけ。保存データとキーワード照合には使わない）"""

import html
import re

_TAG = re.compile(r"<[^>]+>")
_BREAK = re.compile(r"<\s*br\s*/?\s*>|<\s*/?\s*(p|div|li)\b[^>]*>", re.IGNORECASE)
_SPACES = re.compile(r"[ \t]+")
_BLANK_LINES = re.compile(r"\n\s*\n+")

# 全角の英数字（０-９、Ａ-Ｚ、ａ-ｚ）は常に半角にする
_FULLWIDTH_ALNUM = {
    code: code - 0xFEE0
    for start, end in ((0xFF10, 0xFF19), (0xFF21, 0xFF3A), (0xFF41, 0xFF5A))
    for code in range(start, end + 1)
}


def _is_fullwidth_symbol(ch):
    code = ord(ch)
    return 0xFF01 <= code <= 0xFF5E or code == 0x3000


def _halfwidth(text):
    """全角英数字を半角にする。全角の記号と空白は、前後が半角の文字に挟まれているときだけ
    半角にする（「Ｅｌｖ１ｓ：３０　＃１」→「Elv1s:30 #1」。「出演：山田」の「：」はそのまま）"""
    chars = list(text.translate(_FULLWIDTH_ALNUM))
    i = 0
    while i < len(chars):
        if not _is_fullwidth_symbol(chars[i]):
            i += 1
            continue
        end = i
        while end < len(chars) and _is_fullwidth_symbol(chars[end]):
            end += 1
        before = chars[i - 1] if i > 0 else ""
        after = chars[end] if end < len(chars) else ""
        if before.isascii() and before.strip() and after.isascii() and after.strip():
            for j in range(i, end):
                code = ord(chars[j])
                chars[j] = " " if code == 0x3000 else chr(code - 0xFEE0)
        i = end
    return "".join(chars)


def clean(text, keep_breaks=False):
    """HTMLの記号を取り除き、全角英数字を半角にする

    keep_breaks: Trueなら <br> などを改行として残す（吹き出し用）。Falseなら空白にする（枠の中用）
    """
    if not text:
        return ""
    text = _BREAK.sub("\n", text)
    text = _TAG.sub("", text)
    text = html.unescape(text)
    text = _halfwidth(text)
    if keep_breaks:
        lines = [_SPACES.sub(" ", line).strip() for line in text.splitlines()]
        return _BLANK_LINES.sub("\n", "\n".join(lines)).strip()
    return _SPACES.sub(" ", text.replace("\n", " ")).strip()
