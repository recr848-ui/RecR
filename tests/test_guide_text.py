from gui.guide_text import clean


def test_fullwidth_letters_and_digits_become_halfwidth():
    assert clean("「Ｅｌｖ１ｓ：３０　＃１　Ｈｉｔｓ」") == "「Elv1s:30 #1 Hits」"


def test_japanese_punctuation_next_to_japanese_is_kept():
    assert clean("出演：山田　花子") == "出演：山田　花子"


def test_html_tags_are_removed():
    assert clean("今週は<br />特集<b>です</b>&amp;more") == "今週は 特集です&more"


def test_breaks_kept_for_tooltip():
    assert clean("一行目<br>二行目<div>三行目</div>", keep_breaks=True) == "一行目\n二行目\n三行目"


def test_empty_values():
    assert clean(None) == "" and clean("") == ""
