"""お知らせ（NOTICE.md）の Markdown を、記号を見せずに表示するための行の並びに直す

tk.Text に入れる (文字列, タグ) の並びを返すだけで、Tk には触れない。
扱うのは NOTICE.md で使っている書き方（見出し・箇条書きとその続きの行・段落・強調・コード・リンク）だけ。
"""

import re

_INLINE = [
    (re.compile(r"\[([^\]]+)\]\([^)]+\)"), r"\1"),   # [文字](URL) → 文字
    (re.compile(r"\*\*([^*]+)\*\*"), r"\1"),          # **強調**
    (re.compile(r"`([^`]+)`"), r"\1"),                # `コード`
]
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_BULLET = re.compile(r"^(\s*)[-*]\s+(.*)$")


def _inline(text):
    for pattern, repl in _INLINE:
        text = pattern.sub(repl, text)
    return text.strip()


def render(markdown):
    """[(文字列, タグ), ...]。タグは h1 / h2 / h3 / bullet1 / bullet2 / para / gap

    箇条書きの次の行が字下げだけの続きの行なら、同じ項目の文につなげる。
    いちばん上の「# お知らせ」はタブの名前と同じなので出さない。
    """
    blocks = []  # [tag, text]
    first_heading = True
    for raw in markdown.splitlines():
        line = raw.rstrip()
        if not line.strip():
            blocks.append(["gap", ""])
            continue
        heading = _HEADING.match(line)
        if heading:
            level = len(heading.group(1))
            if level == 1 and first_heading:
                first_heading = False
                continue
            blocks.append([f"h{min(level, 3)}", _inline(heading.group(2))])
            continue
        bullet = _BULLET.match(line)
        if bullet:
            depth = 2 if len(bullet.group(1).expandtabs(2)) >= 2 else 1
            blocks.append([f"bullet{depth}", _inline(bullet.group(2))])
            continue
        if line.startswith(" ") and blocks and blocks[-1][0].startswith("bullet"):
            blocks[-1][1] += _inline(line)
            continue
        if blocks and blocks[-1][0] == "para":
            blocks[-1][1] += _inline(line)
            continue
        blocks.append(["para", _inline(line)])

    out = []
    for tag, text in blocks:
        if tag == "gap":
            if out and out[-1][1] != "gap":
                out.append(("\n", "gap"))
            continue
        if tag.startswith("bullet"):
            text = "•\t" + text
        out.append((text + "\n", tag))
    while out and out[0][1] == "gap":
        out.pop(0)
    while out and out[-1][1] == "gap":
        out.pop()
    if out:
        # 最後の行の改行は付けない（末尾に空行ができないように）
        out[-1] = (out[-1][0].rstrip("\n"), out[-1][1])
    return out
