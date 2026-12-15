from gui.notice_markdown import render


def test_headings_bullets_and_continuations_without_markdown_marks():
    md = """# お知らせ

## Ver1.25 リリース

録音保存先の不具合を直しました。

- 「設定」で変えた**フォルダ**が、
  元に戻る不具合を直しました
  - 外付けドライブのときは `既定` に録音します
- [マニュアル](https://example.com) を見てください
"""
    out = render(md)
    assert out[0] == ("Ver1.25 リリース\n", "h2")
    texts = "".join(t for t, _ in out)
    assert "#" not in texts and "**" not in texts and "`" not in texts and "](" not in texts
    bullets = [(t, tag) for t, tag in out if tag.startswith("bullet")]
    assert bullets[0] == ("•\t「設定」で変えたフォルダが、元に戻る不具合を直しました\n", "bullet1")
    assert bullets[1][1] == "bullet2" and "既定" in bullets[1][0]
    assert bullets[2][0] == "•\tマニュアル を見てください"


def test_plain_text_is_kept():
    assert render("取得できませんでした。\nもう一度") == [("取得できませんでした。もう一度", "para")]
