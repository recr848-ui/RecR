"""RecRApp（実際のTkウィンドウ + RadikoManager）を組み合わせた結合テスト。

単体テスト（test_radiko_manager.py / test_reservation_logic.py）はロジック単体を
対象にしているのに対し、ここでは実際のTkウィジェット生成やGUIクラスの初期化処理を
通して、「毎分/定期的に自身を再スケジュールするループが、処理中に例外が起きても
止まらずに回り続けるか」を確認する。長時間起動しっぱなしの運用で、この再スケジュール
が一度でも止まると該当機能（予約チェック・予約一覧更新・番組表更新）が復旧不能に
なるため、単体テストでは検出しにくいこの振る舞いを対象にしている。

ネットワークアクセス（エリア判定・番組表取得）は一切行わないようRadikoManagerを
モックし、tkinterのTkウィンドウのみ実物を使う。

Tkの実ウィンドウはテストごとに作り直すとTcl側の状態がまれに壊れて
「main thread is not in main loop」等でflakyになるため、モジュール内で
1つだけ生成して使い回す（各テストではその上にRecRAppを作り直し、
ウィジェットだけ後始末する）。
"""
import os
import time
import tkinter as tk
from datetime import datetime, timedelta
from tkinter import messagebox, ttk

import pystray
import pytest

from utils.radiko_manager import RadikoManager
from src.main import RecRApp


@pytest.fixture(scope="module")
def shared_root():
    try:
        root = tk.Tk()
        root.withdraw()
    except tk.TclError:
        pytest.skip("Tkが使えるディスプレイがない環境のためスキップ")
    yield root
    try:
        root.destroy()
    except tk.TclError:
        pass


def _cancel_periodic_jobs(recr_app):
    """アプリが after() に積んだ定期ジョブを全部キャンセルする"""
    for job_attr in (
        "_reservation_check_job",
        "_reservation_list_refresh_job",
        "_program_guide_refresh_job",
        "_full_refresh_check_job",
        "_missed_recovery_job",
        "_cm_fp_check_job",
        "_radiru_refresh_check_job",
        "_eq_update_job",
        "_recording_watch_job",
        "_area_check_job",
        "_disk_check_job",
    ):
        job = getattr(recr_app, job_attr, None)
        if job:
            try:
                recr_app.root.after_cancel(job)
            except tk.TclError:
                pass


@pytest.fixture
def app(monkeypatch, tmp_path, shared_root):
    """ネットワークを一切使わない、実Tkウィンドウ上のRecRAppインスタンス"""
    monkeypatch.setattr(RadikoManager, "_detect_area_stations", lambda self: None)

    def offline_authenticate(self):
        raise ConnectionError("テストではradikoに接続しない")

    # エリアの判定し直し（定期チェック・予約開始前の確認）でも実際に接続しない
    monkeypatch.setattr(RadikoManager, "_authenticate", offline_authenticate)
    monkeypatch.setattr(
        RadikoManager, "get_program_schedule", lambda self, station, days=10: []
    )
    monkeypatch.setattr(
        RadikoManager, "get_sample_schedule", lambda self, station, days=10: []
    )
    monkeypatch.setattr(RadikoManager, "get_timefree_schedule", lambda self, station, **kwargs: [])
    # messagebox系は全部モックする。showwarning等を1つでも生で残すと、
    # 起動時の _refresh_stale_stations 等から本物のポップアップダイアログが
    # 実際の画面上に表示されてしまう（実際に一度これで表示させてしまった）
    monkeypatch.setattr(messagebox, "askyesno", lambda *a, **k: False)
    monkeypatch.setattr(messagebox, "showwarning", lambda *a, **k: None)
    monkeypatch.setattr(messagebox, "showerror", lambda *a, **k: None)
    monkeypatch.setattr(messagebox, "showinfo", lambda *a, **k: None)
    monkeypatch.setattr(messagebox, "askokcancel", lambda *a, **k: False)
    # 全局番組表の自動更新は本テストの対象外。バックグラウンドスレッドが
    # テスト終了後（Tk破棄後）に root.after を呼んでエラーになるのを避ける
    monkeypatch.setattr(RecRApp, "_start_full_schedule_refresh", lambda self: None)
    # お知らせ欄の取得も同じ理由（実ネットワークアクセス・テスト終了後の
    # バックグラウンドスレッド）でテスト対象外とする
    monkeypatch.setattr(RecRApp, "_refresh_notice", lambda self: None)
    # 起動時の番組表の自動更新と聴き逃しインデックスの更新も同じ理由で動かさない。
    # テスト終了後も動き続けると、別のテストが差し替えたos.replaceを呼んで結果を狂わせ、
    # 終了時にTkの後始末で固まる
    monkeypatch.setattr(RecRApp, "_refresh_stale_stations", lambda self: None)
    monkeypatch.setattr(RecRApp, "_start_radiru_index_refresh", lambda self: None)
    # quit_app()はTkウィンドウそのものを破棄するが、rootはモジュール内で
    # 使い回すため、実際の破棄はモジュール終了時のshared_rootに任せる
    monkeypatch.setattr(shared_root, "destroy", lambda: None)

    orig_init = RadikoManager.__init__

    def patched_init(self):
        orig_init(self)
        self.output_dir = tmp_path / "output"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.cache_dir = tmp_path / "config"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_file = self.cache_dir / "schedule_cache.json"
        self.settings_file = self.cache_dir / "settings.json"
        self.reservations_file = self.cache_dir / "reservations.json"
        self.freeword_file = self.cache_dir / "freeword_keywords.json"
        self.export_file = self.cache_dir / "settings_export.json"
        self.image_cache_dir = self.cache_dir / "images"

    monkeypatch.setattr(RadikoManager, "__init__", patched_init)

    recr_app = RecRApp(shared_root)
    yield recr_app

    # after()に積まれた定期ジョブが残ったままだと次のテスト（や後始末後）にも
    # コールバックが飛んでしまうため、明示的に全部キャンセルしてから
    # ウィジェットを後片付けする（rootそのものは次のテストのために残す）
    _cancel_periodic_jobs(recr_app)
    for widget in list(shared_root.winfo_children()):
        widget.destroy()
    shared_root.config(menu="")


def test_startup_schedules_all_three_self_rescheduling_loops(app):
    """起動時に、予約チェック・予約一覧更新・番組表更新の3つのループが仕込まれている"""
    assert app._reservation_check_job is not None
    assert app._reservation_list_refresh_job is not None
    assert app._program_guide_refresh_job is not None


def test_reservation_check_reschedules_even_if_check_due_reservations_raises(app, monkeypatch):
    """_check_due_reservationsが例外を投げても、次回分は必ず再予約される"""
    app.root.after_cancel(app._reservation_check_job)
    app._reservation_check_job = None
    monkeypatch.setattr(
        app, "_check_due_reservations", lambda: (_ for _ in ()).throw(RuntimeError("boom"))
    )

    app._schedule_reservation_check()  # 例外を投げずに完走すること

    assert app._reservation_check_job is not None


def test_reservation_list_refresh_reschedules_even_if_refresh_raises(app, monkeypatch):
    """_refresh_reservation_listが例外を投げても、次回分は必ず再予約される"""
    app.root.after_cancel(app._reservation_list_refresh_job)
    app._reservation_list_refresh_job = None
    monkeypatch.setattr(
        app, "_refresh_reservation_list", lambda: (_ for _ in ()).throw(RuntimeError("boom"))
    )

    app._schedule_reservation_list_minute_refresh()

    assert app._reservation_list_refresh_job is not None


def test_program_guide_refresh_reschedules_even_if_display_schedule_raises(app, monkeypatch):
    """display_scheduleが例外を投げても、次回分は必ず再予約される"""
    app.root.after_cancel(app._program_guide_refresh_job)
    app._program_guide_refresh_job = None
    monkeypatch.setattr(app, "_schedule_is_visible", lambda: True)
    monkeypatch.setattr(
        app, "display_schedule", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
    )

    app._schedule_program_guide_minute_refresh()

    assert app._program_guide_refresh_job is not None


def test_program_guide_minute_refresh_waits_until_guide_is_visible(app, monkeypatch):
    """番組表が見えない間は毎分の描き直しを飛ばし、見えたときに1回だけ描き直す"""
    app.root.after_cancel(app._program_guide_refresh_job)
    calls = []
    monkeypatch.setattr(app, "display_schedule", lambda *a, **k: calls.append(1))
    visible = {"value": False}
    monkeypatch.setattr(app, "_schedule_is_visible", lambda: visible["value"])

    app._schedule_program_guide_minute_refresh()
    app._schedule_program_guide_minute_refresh()
    assert calls == []

    visible["value"] = True
    app.select_tab("schedule")
    assert calls == [1]
    # 描き直しが済んだら、もう一度タブを選んでも描き直さない
    app._schedule_redraw_pending = False
    app.select_tab("schedule")
    assert calls == [1]


def test_schedule_is_visible_only_on_guide_tab_with_window_shown(app, monkeypatch):
    monkeypatch.setattr(app.root, "state", lambda: "normal")
    app.select_tab("schedule")
    assert app._schedule_is_visible()
    app.select_tab("reservation")
    assert not app._schedule_is_visible()
    app.select_tab("schedule")
    monkeypatch.setattr(app.root, "state", lambda: "withdrawn")
    assert not app._schedule_is_visible()
    monkeypatch.setattr(app.root, "state", lambda: "iconic")
    assert not app._schedule_is_visible()


def test_quit_app_cancels_program_guide_job(app):
    """終了処理で番組表の再スケジュールジョブも他のジョブと同様に確実にキャンセルされる"""
    assert app._program_guide_refresh_job is not None
    app.quit_app()
    assert app._program_guide_refresh_job is None


def test_delete_finished_reservations_includes_timefree_downloaded_without_opt_in(
    app, monkeypatch
):
    """タイムフリーで取得済み（DL済）の予約は、last_resultがfailedのままでも
    「失敗を含める」を選ばなくても削除対象に入り、本当に未解決の失敗予約は残る
    """
    downloaded = app.manager.add_reservation({
        'station': 'TBSラジオ', 'date_iso': '2026-09-01', 'start': '05:00', 'end': '06:00',
        'title': 'DL済みで解決済みの予約', 'repeat': 'once',
        'last_run_date': '2026-09-01', 'last_result': 'failed', 'timefree_downloaded': True,
    })
    # 録音自体は一度も実行されず（last_run_date未設定のまま）、タイムフリーで
    # 直接取得できたケース（実際に報告された状況）
    downloaded_never_run = app.manager.add_reservation({
        'station': 'NHK AM（東京）', 'date_iso': '2026-09-07', 'start': '21:05', 'end': '21:55',
        'title': 'last_run_date未設定のままDL済みの予約', 'repeat': 'once',
        'last_run_date': None, 'timefree_downloaded': True,
    })
    unresolved = app.manager.add_reservation({
        'station': 'TBSラジオ', 'date_iso': '2026-09-01', 'start': '07:00', 'end': '08:00',
        'title': '本当に未解決の失敗予約', 'repeat': 'once',
        'last_run_date': '2026-09-01', 'last_result': 'failed',
    })
    succeeded = app.manager.add_reservation({
        'station': 'TBSラジオ', 'date_iso': '2026-09-01', 'start': '09:00', 'end': '10:00',
        'title': '普通に成功した予約', 'repeat': 'once',
        'last_run_date': '2026-09-01', 'last_result': 'success',
    })

    # 確認ダイアログでは「失敗を含める」のチェックを入れない操作を模擬する
    monkeypatch.setattr(app, "_confirm_delete_finished_reservations", lambda *a, **k: False)

    app._delete_finished_reservations()

    remaining_ids = {r['id'] for r in app.manager.load_reservations()}
    assert downloaded['id'] not in remaining_ids
    assert downloaded_never_run['id'] not in remaining_ids
    assert succeeded['id'] not in remaining_ids
    assert unresolved['id'] in remaining_ids


def test_menu_checkbutton_indicator_is_visible_against_menu_background(app):
    """メニューのチェック/ラジオ印（selectcolor）が背景色と
    同化して見えなくならないこと（モダン・レトロ両方で背景と別の色であること）

    実機で「ダークテーマにするとメニューのチェックがどこについているか分からない」
    という報告があったための回帰テスト。tk.MenuはttkテーマではなくOS既定色に
    依存するため、背景色とselectcolorを明示的に管理している
    """
    for theme in ("modern", "retro"):
        app.theme_var.set(theme)
        app._on_theme_changed()
        assert app._menus, "メニューが1つも登録されていない"
        for menu in app._menus:
            bg = str(menu.cget("bg"))
            select_color = str(menu.cget("selectcolor"))
            assert select_color, f"selectcolorが未設定（{theme}テーマ）"
            assert select_color.lower() != bg.lower(), (
                f"{theme}テーマでチェック印の色（{select_color}）が"
                f"メニュー背景（{bg}）と同化している"
            )


def _find_widgets(root, cls_name=None, text=None):
    """widget木を再帰的に探索し、クラス名/textが一致するウィジェットを全て返す"""
    results = []
    for child in root.winfo_children():
        matches = True
        if cls_name is not None and child.winfo_class() != cls_name:
            matches = False
        if matches and text is not None:
            try:
                if str(child.cget('text')) != text:
                    matches = False
            except tk.TclError:
                matches = False
        if matches:
            results.append(child)
        results.extend(_find_widgets(child, cls_name, text))
    return results


def test_editing_freeword_reservation_to_weekly_clears_freeword_source(app):
    """フリーワード由来の単発予約を編集ダイアログで「毎週」に切り替えて保存すると、
    source/keyword_idがクリアされ、以後は通常の手動予約として扱われること。

    クリアしないと、この予約のdate_isoが元の1回分の放送日のまま更新されないため、
    フリーワードの重複判定に毎回ひっかからず、同じキーワードに一致する将来の回を
    別の単発予約として際限なく自動作成し続けてしまう不具合があった
    """
    reservation = app.manager.add_reservation({
        'station': 'TBSラジオ', 'repeat': 'once', 'date_iso': '2026-09-01',
        'start': '05:00', 'end': '06:00', 'title': 'テスト番組',
        'source': 'freeword', 'keyword_id': 'kw1',
    })

    toplevels_before = set(app.root.winfo_children())
    app._open_reservation_dialog(existing=reservation)
    new_toplevels = [
        w for w in app.root.winfo_children()
        if w not in toplevels_before and isinstance(w, tk.Toplevel)
    ]
    assert len(new_toplevels) == 1, "予約編集ダイアログが開かれていない"
    dialog = new_toplevels[0]

    try:
        weekly_radios = _find_widgets(dialog, cls_name="TRadiobutton", text="毎週")
        assert weekly_radios, "「毎週」ラジオボタンが見つからない"
        weekly_radios[0].invoke()

        save_buttons = _find_widgets(dialog, cls_name="TButton", text="保存")
        assert save_buttons, "「保存」ボタンが見つからない"
        save_buttons[0].invoke()
    finally:
        if dialog.winfo_exists():
            dialog.destroy()

    updated = app.manager.get_reservation(reservation['id'])
    assert updated['repeat'] == 'weekly'
    assert updated.get('source') is None
    assert updated.get('keyword_id') is None


def _broadcast_now():
    """番組表の「今日」になる日時（朝5時に切り替わる）"""
    return datetime.now() - timedelta(hours=5)


def _canvas_texts(canvas):
    return [
        canvas.itemcget(item, "text")
        for item in canvas.find_withtag("all")
        if canvas.type(item) == "text"
    ]


def test_display_schedule_shows_placeholder_when_empty(app):
    """番組表が0件のとき、目盛りだけの空グリッドを放置せず案内メッセージを出す"""
    app.display_schedule([], mode='upcoming')
    texts = _canvas_texts(app.schedule_canvas)
    assert any("番組表がありません" in t for t in texts)

    app.display_schedule([], mode='timefree')
    texts = _canvas_texts(app.schedule_canvas)
    assert any("タイムフリー番組表がありません" in t for t in texts)


def test_display_schedule_hides_placeholder_when_programs_exist(app):
    """番組が1件でもあれば、空状態の案内メッセージは出ない"""
    programs = [{
        'date': '9/11(金)', 'date_iso': '2099-01-01', 'start': '09:00', 'end': '10:00',
        'title': 'テスト番組',
    }]
    app.display_schedule(programs, mode='upcoming')
    texts = _canvas_texts(app.schedule_canvas)
    assert not any("番組表がありません" in t for t in texts)


def test_notice_text_is_read_only_and_updates_via_set_notice_text(app):
    """お知らせ欄は読み取り専用（ユーザーが誤って編集できない）で、
    _set_notice_textで内容とステータスを差し替えられること
    """
    assert str(app.notice_text.cget("state")) == "disabled"

    app._set_notice_text("新しいお知らせ本文", status="")
    assert app.notice_text.get("1.0", "end-1c") == "新しいお知らせ本文"
    assert str(app.notice_text.cget("state")) == "disabled"
    assert app.notice_status_var.get() == ""

    app._set_notice_text("取得失敗時の文面", status="取得失敗")
    assert app.notice_text.get("1.0", "end-1c") == "取得失敗時の文面"
    assert app.notice_status_var.get() == "取得失敗"


def test_notice_text_colors_track_theme(app):
    """お知らせ欄（tk.Text）もメニューやCanvasと同様、テーマ切り替えで
    背景色が更新されること（同化して読めなくなる回帰を防ぐ）
    """
    app.theme_var.set("modern")
    app._on_theme_changed()
    modern_bg = str(app.notice_text.cget("bg"))

    app.theme_var.set("retro")
    app._on_theme_changed()
    retro_bg = str(app.notice_text.cget("bg"))

    assert modern_bg != retro_bg


def test_schedule_font_size_levels_scale_fonts_and_grid_height(app):
    """番組表の文字サイズ設定（小/中/大）で、文字サイズが2ptずつ増え、
    グリッドの縦方向の拡大率（PIXELS_PER_MINUTE、ひいてはグリッドの高さ）も
    タイトルの文字サイズに比例して大きくなること
    """
    app.display_schedule([], mode='upcoming')  # _schedule_grid_heightを確定させる

    expected = {
        'small': {'title': 8, 'desc': 7, 'hour_label': 8, 'date_header': 9, 'ppm': 2.0},
        'medium': {'title': 10, 'desc': 9, 'hour_label': 10, 'date_header': 11, 'ppm': 2.5},
        'large': {'title': 12, 'desc': 11, 'hour_label': 12, 'date_header': 13, 'ppm': 3.0},
    }

    grid_heights = {}
    for level, exp in expected.items():
        app.schedule_font_size_var.set(level)
        app._on_schedule_font_size_changed()

        assert app.schedule_title_font.cget('size') == exp['title']
        assert app.schedule_title_link_font.cget('size') == exp['title']
        assert app.schedule_desc_font.cget('size') == exp['desc']
        assert app._schedule_hour_label_size == exp['hour_label']
        assert app._schedule_date_header_size == exp['date_header']
        assert app.PIXELS_PER_MINUTE == pytest.approx(exp['ppm'])
        grid_heights[level] = app._schedule_grid_height

    assert grid_heights['small'] < grid_heights['medium'] < grid_heights['large']


def test_timefree_schedule_refetches_when_cache_is_entirely_out_of_window(app, monkeypatch):
    """タイムフリーのキャッシュが7日以上前に取得したままで、対象期間（当日を含む
    過去7日間）を丸ごと過ぎ去っている場合、キャッシュがあっても空グリッドで
    済ませず再取得を促すこと。

    実際にNHK FMでこれが発生していた（9日前に取得したキャッシュが残っていて、
    display_scheduleの日付フィルタで全件除外され、空の番組表になっていた）
    """
    station = "TBSラジオ"
    stale_programs = [{
        'date': '9/3(木)', 'date_iso': '2026-09-03', 'start': '05:00', 'end': '06:00',
        'title': '9日以上前の古いキャッシュ番組',
    }]
    app.manager.save_schedule_cache(f"{station}::timefree", stale_programs)

    fresh_programs = [{
        'date': '9/18(金)', 'date_iso': '2026-09-18', 'start': '05:00', 'end': '06:00',
        'title': '再取得された新しい番組',
    }]
    monkeypatch.setattr(app.manager, "get_timefree_schedule", lambda st, **kwargs: fresh_programs)

    def fail_if_called(*a, **k):
        raise AssertionError("取得しないと表示できないのに確認ダイアログを出した")
    monkeypatch.setattr(messagebox, "askyesno", fail_if_called)

    app.schedule_station_var.set(station)
    app.load_timefree_schedule_for_current_station()

    assert app._current_programs == fresh_programs


def test_timefree_schedule_uses_cache_when_still_within_window(app, monkeypatch):
    """タイムフリーのキャッシュに対象期間内のデータが残っていれば、
    再取得を促さずそのキャッシュをそのまま使うこと（正常系の回帰防止）
    """
    station = "TBSラジオ"
    # 対象期間（今日を含む過去7日間）に必ず収まるよう、実行時の日付から相対的に決める
    recent_date_iso = (_broadcast_now() - timedelta(days=3)).strftime("%Y-%m-%d")
    fresh_cached = [{
        'date': recent_date_iso, 'date_iso': recent_date_iso, 'start': '05:00', 'end': '06:00',
        'title': '期間内のキャッシュ番組',
    }]
    app.manager.save_schedule_cache(f"{station}::timefree", fresh_cached)

    def fail_if_called(*a, **k):
        raise AssertionError("キャッシュが有効なのに再取得の確認ダイアログを出した")
    monkeypatch.setattr(messagebox, "askyesno", fail_if_called)

    app.schedule_station_var.set(station)
    app.load_timefree_schedule_for_current_station()

    assert app._current_programs == fresh_cached


def test_schedule_font_size_setting_persists(app):
    """番組表の文字サイズ設定は、次回起動時に反映されるよう保存されること"""
    app.schedule_font_size_var.set('large')
    app._on_schedule_font_size_changed()
    assert app.manager.load_settings().get('schedule_font_size') == 'large'


def test_full_schedule_refresh_also_refreshes_timefree_cache(app, monkeypatch):
    """毎日の全局自動更新（_full_schedule_refresh_worker）で、通常の番組表だけで
    なくタイムフリー（過去7日間）のキャッシュも一緒に更新されること。

    以前はこの自動更新がタイムフリー側のキャッシュに一切触れておらず、該当局の
    タイムフリータブを開かない限り何日経っても更新されなかった（対象期間を
    丸ごと過ぎ去ってから開くと空の番組表になる不具合があった）
    """
    # prune_stale_schedule_cacheが実行されるため、テスト環境のフォールバック局
    # 一覧（_DEFAULT_STATION_MAPPING）に実在する局名を使う必要がある
    station = next(iter(app.manager.station_mapping))
    today_iso = datetime.now().strftime("%Y-%m-%d")

    upcoming_programs = [{
        'date': '1/1(木)', 'date_iso': '2099-01-01', 'start': '09:00', 'end': '10:00',
        'title': '未来の番組',
    }]
    timefree_programs = [{
        'date': '今日', 'date_iso': today_iso, 'start': '05:00', 'end': '06:00',
        'title': '過去の番組',
    }]
    monkeypatch.setattr(
        app.manager, "get_program_schedule", lambda station, days=10: upcoming_programs
    )
    monkeypatch.setattr(app.manager, "get_timefree_schedule", lambda station, **kwargs: timefree_programs)
    monkeypatch.setattr(app.manager, "scan_freewords_for_station", lambda station, programs: [])

    app._full_schedule_refresh_worker([station], today_iso)
    for _ in range(10):
        app.root.update()

    assert app.manager.load_cached_schedule(station) == upcoming_programs
    assert app.manager.load_cached_schedule(f"{station}::timefree") == timefree_programs


def test_full_schedule_refresh_waits_for_startup_stale_refresh(app, monkeypatch):
    """起動時の自動番組表更新（_refresh_stale_stations）の実行中は毎日の全局自動更新を
    始めず、終わったらすぐに始めること。

    以前は両方が同時に走り、しばらく起動していなかった後の起動で同じ局の番組表を
    二重に取得していた
    """
    started = []
    monkeypatch.setattr(app, "_start_full_schedule_refresh", lambda: started.append(True))
    monkeypatch.setattr(app, "FULL_SCHEDULE_REFRESH_TIME", "00:00")
    app.manager.save_settings({'last_full_schedule_refresh_date': '2000-01-01'})

    app._stale_refresh_in_progress = True
    app._check_full_schedule_refresh_due()
    assert started == []

    dialog = tk.Toplevel(app.root)
    today_iso = datetime.now().strftime("%Y-%m-%d")
    app._on_stale_refresh_done(dialog, False, [], [], today_iso)
    assert started == [True]
    assert app._stale_refresh_in_progress is False


def test_station_fetch_worker_starts_only_after_event_loop_runs(app, monkeypatch):
    """複数局の並列取得スレッドは、Tkのイベントループが回ってから開始すること。

    以前は起動処理（mainloop開始前）の中でスレッドを開始しており、ワーカーが
    root.after を呼んだ時点で「main thread is not in main loop」で落ちて、
    進捗ダイアログが閉じなくなっていた
    """
    started = []
    monkeypatch.setattr(
        app, "_fetch_and_cache_schedule_no_ui",
        lambda station, cancel_event: (started.append(station), (True, False, None))[1],
    )
    done = []

    def on_done(*args):
        done.append(args)
        # ワーカースレッドが抜けきる（進捗用のTk変数が解放される）までループを回してから止める
        app.root.after(300, app.root.quit)

    app._fetch_stations_with_progress(["TBS"], "テスト", on_done)
    time.sleep(0.2)
    assert started == []

    # 実アプリと同じく mainloop を回す（root.update() だけではワーカーの root.after が失敗する）
    timeout_job = app.root.after(5000, app.root.quit)
    app.root.mainloop()
    app.root.after_cancel(timeout_job)
    assert started == ["TBS"]
    dialog, cancelled, failed, refreshed, any_created = done[0]
    assert (cancelled, failed, refreshed, any_created) == (False, [], ["TBS"], False)
    dialog.destroy()


def test_load_schedule_skips_sync_fetch_while_startup_refresh_runs(app, monkeypatch):
    """起動時の自動更新の実行中は、表示中の局にキャッシュが無くても同期取得しないこと
    （自動更新側が同じ局を取得しており、完了時にあらためて表示されるため）"""
    fetched = []
    monkeypatch.setattr(app, "fetch_and_cache_schedule", lambda st: fetched.append(st) or ([], False))
    monkeypatch.setattr(app.manager, "load_cached_schedule", lambda st: None)

    app._stale_refresh_in_progress = True
    app.load_schedule_for_current_station()
    assert fetched == []

    app._stale_refresh_in_progress = False
    app.load_schedule_for_current_station()
    assert fetched == [app.schedule_station_var.get()]


def test_full_schedule_refresh_skips_stations_refreshed_at_startup(app):
    """起動時の自動更新でその日に取得し終えた局は、毎日の全局自動更新で取得し直さないこと"""
    stations = app.manager.get_stations()
    today_iso = datetime.now().strftime("%Y-%m-%d")

    app._stations_refreshed_today = (today_iso, {stations[0]})
    assert app._stations_for_full_refresh(today_iso) == stations[1:]

    # 前日に取得した局は対象に戻す
    app._stations_refreshed_today = ('2000-01-01', {stations[0]})
    assert app._stations_for_full_refresh(today_iso) == stations


def test_fetch_and_cache_schedule_also_refreshes_timefree_cache(app, monkeypatch):
    """fetch_and_cache_schedule（「番組表を取得」ボタン・起動時の自動更新・
    「番組表を一括更新」が共通で通る経路）を呼ぶと、通常の番組表と同じ
    タイミングでタイムフリー（過去7日間）のキャッシュも一緒に更新されること
    """
    station = next(iter(app.manager.station_mapping))
    today_iso = datetime.now().strftime("%Y-%m-%d")

    upcoming_programs = [{
        'date': '1/1(木)', 'date_iso': '2099-01-01', 'start': '09:00', 'end': '10:00',
        'title': '未来の番組',
    }]
    timefree_programs = [{
        'date': '今日', 'date_iso': today_iso, 'start': '05:00', 'end': '06:00',
        'title': '過去の番組',
    }]
    monkeypatch.setattr(
        app.manager, "get_program_schedule", lambda station, days=10: upcoming_programs
    )
    monkeypatch.setattr(app.manager, "get_timefree_schedule", lambda station, **kwargs: timefree_programs)

    app.fetch_and_cache_schedule(station)

    assert app.manager.load_cached_schedule(f"{station}::timefree") == timefree_programs


def test_fetch_and_cache_schedule_ignores_timefree_fetch_failure(app, monkeypatch):
    """タイムフリー側の取得が例外を投げても、通常の番組表取得自体は失敗にしない
    （ベストエフォート）こと
    """
    station = next(iter(app.manager.station_mapping))
    upcoming_programs = [{
        'date': '1/1(木)', 'date_iso': '2099-01-01', 'start': '09:00', 'end': '10:00',
        'title': '未来の番組',
    }]
    monkeypatch.setattr(
        app.manager, "get_program_schedule", lambda station, days=10: upcoming_programs
    )

    def raise_err(station, **kwargs):
        raise RuntimeError("boom")
    monkeypatch.setattr(app.manager, "get_timefree_schedule", raise_err)

    programs, success = app.fetch_and_cache_schedule(station)

    assert success is True
    assert programs == upcoming_programs


def test_timefree_columns_ordered_oldest_to_newest_left_to_right(app):
    """タイムフリー番組表の列は、通常の番組表と同じく左が過去・右が現在になる
    よう並ぶこと（get_timefree_scheduleの取得順は「今日→過去」なので、
    表示側で並べ替えないと逆順になってしまっていた）
    """
    now = _broadcast_now()
    programs = []
    # 取得順をそのまま模した並び: 今日(offset0)→過去(offset1..3)
    for offset in range(4):
        d = now - timedelta(days=offset)
        programs.append({
            'date': f'{d.month}/{d.day}', 'date_iso': d.strftime('%Y-%m-%d'),
            'start': '05:00', 'end': '06:00', 'title': f'offset{offset}',
        })

    app.display_schedule(programs, mode='timefree')

    labels = [
        w.cget('text')
        for cell in app.day_header_frame.winfo_children()
        for w in cell.winfo_children()
        if w.winfo_class() == 'TLabel'
    ]
    # 過去7日は、データのない日も含めて常に7列（右端が今日）
    assert len(labels) == 7
    expected = [
        f"{(now - timedelta(days=offset)).month}/{(now - timedelta(days=offset)).day}"
        for offset in range(3, -1, -1)
    ]
    assert labels[-4:] == expected


@pytest.mark.parametrize("clock, expected_past", [
    ((0, 30), []),
    ((4, 59), []),
    ((14, 0), ["朝"]),
    ((23, 45), ["朝", "昼"]),
])
def test_guide_grays_out_only_programs_that_have_ended(app, monkeypatch, clock, expected_past):
    """グレーになるのは放送が終わった番組だけで、ダブルクリック時の動作とも一致すること
    （0〜4時台に、これから放送する「今日」の番組がグレーになり、押すと予約が開いていた）
    """
    from gui import reservation_tab, schedule_tab

    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 24, *clock)

    monkeypatch.setattr(schedule_tab, "datetime", FixedDatetime)
    monkeypatch.setattr(reservation_tab, "datetime", FixedDatetime)
    programs = [
        {'date': '12/24(木)', 'date_iso': '2026-12-24', 'start': start, 'end': end, 'title': title}
        for start, end, title in (
            ("05:00", "06:00", "朝"), ("13:30", "14:30", "昼"),
            ("23:30", "00:30", "深夜"), ("03:00", "05:00", "早朝"),
        )
    ]
    app.display_schedule(programs)

    past_fill = app._get_schedule_colors()['past_fill']
    grayed = [
        title for (_, _, title), rect in app._program_canvas_items.items()
        if app.schedule_canvas.itemcget(rect, "fill") == past_fill
    ]
    assert grayed == expected_past

    downloaded = []
    monkeypatch.setattr(app, "_open_timefree_download_dialog", lambda p: downloaded.append(p['title']))
    monkeypatch.setattr(app, "_open_reservation_dialog", lambda **kwargs: None)
    monkeypatch.setattr(app, "_confirm_immediate_recording", lambda *args: None)
    for program in programs:
        app._open_reservation_dialog_from_program(program)
    assert downloaded == expected_past


def _set_guide_clock(monkeypatch, *args):
    """番組表・検索・クリック時の処理から見た現在時刻を固定する"""
    from gui import reservation_tab, schedule_tab, search_panel

    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(*args)

    for module in (reservation_tab, schedule_tab, search_panel):
        monkeypatch.setattr(module, "datetime", FixedDatetime)


def test_guide_keeps_the_broadcast_day_until_five(app, monkeypatch):
    """0時を過ぎても朝5時までは前の日の列が左端に残り、放送中の番組は録音、
    これからの番組は予約、終わった番組はタイムフリーになること。5時に次の日へ切り替わること
    """
    station = next(iter(app.search_station_vars))
    app.schedule_station_var.set(station)
    programs = [
        {'date': date, 'date_iso': iso, 'start': start, 'end': end, 'title': title}
        for date, iso, start, end, title in (
            ('12/23', '2026-12-23', "23:00", "23:30", "前日"),
            ('12/24', '2026-12-24', "23:00", "00:00", "終了"),
            ('12/24', '2026-12-24', "01:00", "03:00", "放送中"),
            ('12/24', '2026-12-24', "03:00", "05:00", "これから"),
            ('12/25', '2026-12-25', "05:00", "06:00", "朝"),
        )
    ]
    app.manager.save_schedule_cache(station, programs)
    # 予約の日付は実際のカレンダーの日付（番組表の12/24の27時 = 12/25の3時）
    app.manager.add_reservation({
        'station': station, 'repeat': 'once', 'date_iso': '2026-12-25',
        'start': '03:00', 'end': '05:00', 'title': 'これから',
    })
    colors = app._get_schedule_colors()

    def fills():
        return {title: app.schedule_canvas.itemcget(rect, "fill")
                for (_, _, title), rect in app._program_canvas_items.items()}

    _set_guide_clock(monkeypatch, 2026, 12, 25, 1, 30)
    app.display_schedule(programs)
    assert _header_labels(app)[:2] == ['12/24', '12/25']
    assert fills() == {
        "終了": colors['past_fill'], "放送中": colors['future_fill'],
        "これから": colors['reserved_fill'], "朝": colors['future_fill'],
    }
    line_x = app.schedule_canvas.coords("now_line")[0]
    assert line_x < app.TIME_LABEL_WIDTH + app._schedule_column_width()

    actions = []
    monkeypatch.setattr(app, "_open_timefree_download_dialog", lambda p: actions.append(("tf", p['title'])))
    monkeypatch.setattr(app, "_confirm_immediate_recording", lambda p, end: actions.append(("rec", p['title'])))
    monkeypatch.setattr(app, "_open_reservation_dialog",
                        lambda prefill: actions.append((prefill['date_iso'], prefill['title'])))
    for program in programs[1:]:
        app._open_reservation_dialog_from_program(program)
    assert actions == [("tf", "終了"), ("rec", "放送中"), ("2026-12-25", "これから"), ("2026-12-25", "朝")]

    for name, var in app.search_station_vars.items():
        var.set(name == station)
    app.search_var.set("これから")
    app.perform_search()
    assert len(app._search_result_map) == 1

    # 開いたままでも、5時を過ぎて描き直すと次の日の列に切り替わる
    _set_guide_clock(monkeypatch, 2026, 12, 25, 5, 0)
    app.display_schedule(app._current_programs)
    assert _header_labels(app)[0] == '12/25'
    assert fills() == {"朝": colors['future_fill']}


def test_timefree_view_ends_with_the_broadcast_day_after_midnight(app, monkeypatch):
    _set_guide_clock(monkeypatch, 2026, 12, 25, 1, 30)
    app.display_schedule([
        {'date': '12/24', 'date_iso': '2026-12-24', 'start': "23:00", 'end': "00:00", 'title': "今夜"},
        {'date': '12/25', 'date_iso': '2026-12-25', 'start': "05:00", 'end': "06:00", 'title': "朝"},
    ], mode='timefree')
    assert _header_labels(app)[-1] == '12/24'
    assert [title for _, _, title in app._program_canvas_items] == ["今夜"]


def test_nhk_timefree_grays_out_slots_without_radiru_episode(app, monkeypatch):
    """NHKのタイムフリー表示で、番組名が聴き逃しインデックスに載っていても、
    その回のエピソードが配信されていない枠（再放送の枠など）は、回ごとの
    確認後に「取得不可」の枠線に戻ること。番組名だけの判定で緑枠のまま
    になり、ダブルクリックすると取得できない、ということがあったため
    """
    d = _broadcast_now() - timedelta(days=1)
    date_iso = d.strftime('%Y-%m-%d')
    programs = [
        {'date': f'{d.month}/{d.day}', 'date_iso': date_iso,
         'start': '18:00', 'end': '18:50', 'title': 'マイ・フェイバリット・アルバム 再放送'},
        {'date': f'{d.month}/{d.day}', 'date_iso': date_iso,
         'start': '22:30', 'end': '23:20', 'title': 'マイ・フェイバリット・アルバム 本放送'},
    ]
    entry = {'series_site_id': 'S', 'corner_site_id': '01', 'title': 'マイ・フェイバリット・アルバム'}
    monkeypatch.setattr(app.radiru_manager, "load_index", lambda: {})
    monkeypatch.setattr(app.radiru_manager, "find_series_for_program", lambda *a, **k: entry)
    fetch_calls = []
    monkeypatch.setattr(app.radiru_manager, "fetch_series_episodes",
                        lambda *a: fetch_calls.append(a) or [
                            {'aa_contents_id': f'x_{date_iso}T22:30:00+09:00_{date_iso}T23:20:00+09:00'}
                        ])
    started = []
    monkeypatch.setattr(RecRApp, "_start_radiru_episode_check",
                        lambda self, checks: started.append(checks))
    app.schedule_station_var.set("NHK FM(東京)")

    app.display_schedule(programs, mode='timefree')
    colors = app._get_schedule_colors()
    rerun_rect = app._program_canvas_items[(date_iso, '18:00', programs[0]['title'])]
    main_rect = app._program_canvas_items[(date_iso, '22:30', programs[1]['title'])]
    assert app.schedule_canvas.itemcget(rerun_rect, 'outline') == colors['radiru_available_outline']

    app._radiru_episode_check_worker(app._radiru_check_generation, started[0])
    app.root.update()

    assert app.schedule_canvas.itemcget(rerun_rect, 'outline') == colors['radiru_unavailable_outline']
    assert app.schedule_canvas.itemcget(main_rect, 'outline') == colors['radiru_available_outline']
    # 同じ番組のエピソード一覧は1回だけ問い合わせる
    assert len(fetch_calls) == 1


def test_wrap_cache_is_bounded(app, monkeypatch):
    """折り返し結果のキャッシュは上限件数を超えて増え続けない"""
    monkeypatch.setattr(app, "WRAP_CACHE_MAX_ENTRIES", 5)
    app._wrap_cache.clear()

    for i in range(20):
        app._wrap_lines(f"番組{i}", app.schedule_title_font, 100, 2)

    assert len(app._wrap_cache) <= 5


def test_image_cache_is_bounded_and_keeps_newest(app, monkeypatch):
    """番組画像のキャッシュは上限件数を超えたら古いものから捨てる"""
    monkeypatch.setattr(app, "IMAGE_CACHE_MAX_ENTRIES", 3)
    monkeypatch.setattr(app.manager, "get_image", lambda url: None)
    app._image_cache.clear()

    for i in range(10):
        app._get_program_image(f"https://example.invalid/{i}.jpg")

    assert list(app._image_cache) == [f"https://example.invalid/{i}.jpg" for i in (7, 8, 9)]


# --- 予約録音の開始失敗・途中中断からの再開 ----------------------------------------

def _add_due_reservation(app, minutes=60):
    """今ちょうど開始時刻を迎えた単発予約を1件追加する"""
    from datetime import datetime, timedelta

    now = datetime.now()
    return app.manager.add_reservation({
        "station": app.manager.get_stations()[0],
        "title": "テスト番組",
        "repeat": "once",
        "date_iso": now.date().isoformat(),
        "start": now.strftime("%H:%M"),
        "end": (now + timedelta(minutes=minutes)).strftime("%H:%M"),
    })


def _record_after_calls(app, monkeypatch):
    """root.after を実際には予約せず、呼び出し内容だけ記録する（テスト後にジョブを残さない）"""
    calls = []
    monkeypatch.setattr(
        app.root, "after", lambda ms, func=None, *args: calls.append((ms, func, args)) or "job"
    )
    return calls


def test_reservation_start_failure_keeps_retrying_until_program_ends(app, monkeypatch):
    """開始時の通信エラー1回でその回を諦めず、番組終了まで再試行を予約する"""
    reservation = _add_due_reservation(app)
    monkeypatch.setattr(app.manager, "start_recording", lambda *a, **k: (False, None))
    calls = _record_after_calls(app, monkeypatch)

    app._check_due_reservations()

    resumes = [c for c in calls if c[1] == app._resume_reservation_recording]
    assert len(resumes) == 1
    assert resumes[0][0] == app.RESERVATION_RESUME_RETRY_SECONDS * 1000
    assert resumes[0][2][0] == reservation["id"]
    # 実行済みとして記録されているので、通常の巡回からは二重に開始されない
    assert app.manager.get_due_reservations() == []


def test_resumed_reservation_is_recorded_as_partial_even_if_rest_succeeds(app, monkeypatch):
    from datetime import datetime, timedelta

    reservation = _add_due_reservation(app)
    station = reservation["station"]
    occurrence = datetime.now().date().isoformat()
    end_dt = datetime.now() + timedelta(minutes=60)
    started = []
    monkeypatch.setattr(app.manager, "start_recording", lambda *a, **k: (False, None))
    _record_after_calls(app, monkeypatch)
    app._check_due_reservations()

    monkeypatch.setattr(
        app.manager, "start_recording", lambda *a, **k: started.append(a) or (True, "x.aac")
    )
    monkeypatch.setattr(app, "_register_active_recording", lambda *a, **k: None)
    monkeypatch.setattr(app, "_watch_background_recording", lambda *a, **k: None)
    app._resume_reservation_recording(reservation["id"], occurrence, end_dt)
    assert len(started) == 1

    app._on_reservation_recording_complete(
        reservation["id"], occurrence, station, True, "x.aac", None, end_dt
    )

    assert app.manager.get_reservation(reservation["id"])["last_result"] == "partial"
    assert app._reservation_resume_state == {}


def test_interrupted_reservation_recording_schedules_resume(app, monkeypatch):
    from datetime import datetime, timedelta

    reservation = _add_due_reservation(app)
    occurrence = datetime.now().date().isoformat()
    calls = _record_after_calls(app, monkeypatch)

    app._on_reservation_recording_complete(
        reservation["id"], occurrence, reservation["station"], True, "x.aac", "timed out",
        datetime.now() + timedelta(minutes=30),
    )

    assert [c for c in calls if c[1] == app._resume_reservation_recording]
    assert app.manager.get_reservation(reservation["id"])["last_result"] == "partial"


def test_interrupted_reservation_recording_does_not_resume_near_program_end(app, monkeypatch):
    from datetime import datetime, timedelta

    reservation = _add_due_reservation(app)
    occurrence = datetime.now().date().isoformat()
    calls = _record_after_calls(app, monkeypatch)

    app._on_reservation_recording_complete(
        reservation["id"], occurrence, reservation["station"], True, "x.aac", "timed out",
        datetime.now() + timedelta(seconds=20),
    )

    assert not [c for c in calls if c[1] == app._resume_reservation_recording]
    assert app._reservation_resume_state == {}


def test_reservation_resume_backs_off_and_stops_when_reservation_deleted(app, monkeypatch):
    from datetime import datetime, timedelta

    reservation = _add_due_reservation(app)
    occurrence = datetime.now().date().isoformat()
    end_dt = datetime.now() + timedelta(hours=2)
    calls = _record_after_calls(app, monkeypatch)
    monkeypatch.setattr(app.manager, "start_recording", lambda *a, **k: (False, None))

    for _ in range(3):
        app._resume_reservation_recording(reservation["id"], occurrence, end_dt)
    assert [c[0] for c in calls if c[1] == app._resume_reservation_recording] == [15000, 30000, 60000]

    app.manager.delete_reservation(reservation["id"])
    calls.clear()
    app._resume_reservation_recording(reservation["id"], occurrence, end_dt)
    assert calls == []
    assert app._reservation_resume_state == {}


def test_reservation_list_shows_overdue_unrun_and_merged_datetime(app, monkeypatch):
    """放送時刻を過ぎて一度も実行されていない単発予約は「待機中」ではなく「未実行」と表示し、
    日付と時刻は1つの列にまとめる"""
    past = (datetime.now() - timedelta(days=2)).strftime("%Y-%m-%d")
    future = (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%d")
    reservations = [
        {'id': 'past', 'station': 'A', 'repeat': 'once', 'date_iso': past,
         'start': '21:05', 'end': '21:55', 'title': 'p', 'enabled': True, 'last_run_date': None},
        {'id': 'future', 'station': 'A', 'repeat': 'once', 'date_iso': future,
         'start': '21:05', 'end': '21:55', 'title': 'f', 'enabled': True, 'last_run_date': None},
        {'id': 'weekly', 'station': 'A', 'repeat': 'weekly',
         'weekday': (datetime.now() - timedelta(days=2)).weekday(),
         'start': '21:05', 'end': '21:55', 'title': 'w', 'enabled': True, 'last_run_date': None},
    ]
    monkeypatch.setattr(app.manager, "load_reservations", lambda: reservations)

    app._refresh_reservation_list()

    tree = app.reservation_tree
    rows = {app._reservation_row_map[item]: tree.set(item) for item in tree.get_children("")}
    assert rows['past']['status'] == "未実行"
    assert rows['future']['status'] == "待機中"
    assert rows['weekly']['status'] == "待機中"
    past_day = datetime.strptime(past, "%Y-%m-%d").date()
    assert rows['past']['schedule'] == f"{app._date_label(past_day)} 21:05–21:55"
    assert rows['weekly']['schedule'].startswith("毎週") and rows['weekly']['schedule'].endswith("曜 21:05–21:55")
    assert "time" not in tree["columns"]


def test_files_list_sorts_size_column_by_bytes(app, tmp_path):
    """サイズ列は表示文字列（「980 KB」「1.2 MB」）ではなくバイト数で並べ替える"""
    app.manager.output_dir = tmp_path
    for name, size in (("a.mp3", 980 * 1024), ("b.mp3", 1200 * 1024), ("c.mp3", 20 * 1024)):
        (tmp_path / name).write_bytes(b"\0" * size)
    app._refresh_files_list()

    tree = app.files_tree
    app._sort_treeview_column(tree, "size", False)
    assert [tree.set(item, "title") for item in tree.get_children("")] == ["c.mp3", "a.mp3", "b.mp3"]

    app._sort_treeview_column(tree, "size", True)
    assert [tree.set(item, "title") for item in tree.get_children("")] == ["b.mp3", "a.mp3", "c.mp3"]


def _old_file(path, size=1024):
    path.write_bytes(b"\0" * size)
    os.utime(path, (time.time() - 3600, time.time() - 3600))
    return path


def test_cm_chapter_button_queues_selected_m4a_or_all(app, monkeypatch, tmp_path):
    """選んだファイル（未選択なら全部）のうち、録音中でない m4a だけを順番待ちに入れる"""
    app.manager.output_dir = tmp_path
    a = _old_file(tmp_path / "a.m4a")
    _old_file(tmp_path / "b.mp3")
    c = _old_file(tmp_path / "c.m4a")
    (tmp_path / "recording.m4a").write_bytes(b"\0" * 1024)  # 更新されたばかり＝録音中かもしれない
    _old_file(tmp_path / ".a.cmtmp.m4a")  # 付けている途中の一時ファイルは一覧に出さない
    app._refresh_files_list()
    assert ".a.cmtmp.m4a" not in [app.files_tree.set(i, "title") for i in app.files_tree.get_children("")]
    requested = []
    monkeypatch.setattr(app.cm_chapterer, "request", lambda path, reason: requested.append((path, reason)))
    monkeypatch.setattr(messagebox, "askyesno", lambda *a, **k: True)

    app._add_cm_chapters_to_files()
    assert sorted(p.name for p, _ in requested) == ["a.m4a", "c.m4a"]

    requested.clear()
    item = next(i for i, p in app._files_row_map.items() if p == c)
    app.files_tree.selection_set(item)
    app._add_cm_chapters_to_files()
    assert requested == [(c, "手動")]
    assert a.exists()


def test_cm_chapters_are_requested_after_recording_when_enabled(app, monkeypatch, tmp_path):
    requested = []
    monkeypatch.setattr(app.cm_chapterer, "request", lambda path, reason: requested.append(path.name))
    path = tmp_path / "rec.m4a"
    path.write_bytes(b"\0" * 10)
    app._on_manual_recording_complete("TBSラジオ", True, str(path), None)
    assert requested == ["rec.m4a"]
    app.cm_chapterer.update_settings({'cm_chapter_auto': False})
    app._on_manual_recording_complete("TBSラジオ", True, str(path), None)
    assert requested == ["rec.m4a"]


# --- 取り逃した予約の自動取得 ---------------------------------------------

def _add_missed_reservation(app, station, hours_ago=2, **extra):
    """放送が終わったのに一度も実行されなかった単発予約を1件追加する"""
    start = (datetime.now() - timedelta(hours=hours_ago)).replace(second=0, microsecond=0)
    if start.hour < 5 or start.hour >= 23:
        pytest.skip("放送日（5時区切り）と日付またぎの扱いは別のテストで確認する")
    data = {
        "station": station, "title": "取り逃した番組", "repeat": "once",
        "date_iso": start.date().isoformat(), "start": start.strftime("%H:%M"),
        "end": (start + timedelta(minutes=50)).strftime("%H:%M"),
        "source": "freeword", "keyword_id": "kw",
    }
    data.update(extra)
    return app.manager.add_reservation(data)


def _run_after_calls_for(calls, func):
    for _, f, args in [c for c in calls if c[1] == func]:
        f(*args)


def _missed_recovery_target(app, reservation, station):
    plan = app._missed_recovery_plan(app.manager.get_reservation(reservation["id"]))
    assert plan is not None
    plan.update(reservation_id=reservation["id"], station=station, title="取り逃した番組", metadata={})
    return plan


def test_missed_recovery_plan_waits_after_program_end_and_respects_limits(app):
    station = app.manager.get_stations()[0]
    reservation = _add_missed_reservation(app, station)
    plan = app._missed_recovery_plan(reservation)
    assert plan is not None and plan["ready"] and plan["attempts"] == 0

    # 放送終了直後はまだ試みない
    end_dt = plan["end_dt"]
    assert app._missed_recovery_plan(reservation, now=end_dt + timedelta(minutes=1))["ready"] is False
    # タイムフリー・聴き逃しの期限（約1週間）を過ぎたら対象外
    assert app._missed_recovery_plan(reservation, now=end_dt + timedelta(days=8)) is None
    # 同じ回で上限回数まで試したら対象外
    app.manager.update_reservation(reservation["id"], {"auto_recovery": {
        "occurrence": plan["occurrence"], "attempts": app.MISSED_RECOVERY_MAX_ATTEMPTS,
    }})
    assert app._missed_recovery_plan(app.manager.get_reservation(reservation["id"])) is None


def test_missed_recovery_downloads_via_timefree_and_marks_downloaded(app, monkeypatch):
    station = next(s for s in app.manager.get_stations() if not s.startswith("NHK"))
    reservation = _add_missed_reservation(app, station)
    calls = _record_after_calls(app, monkeypatch)
    started = []

    def fake_start(station_arg, ft, to, on_complete=None, **kwargs):
        started.append((station_arg, ft, to))
        on_complete(True, "out.m4a", None)
        return True, "out.m4a"

    monkeypatch.setattr(app.manager, "start_timefree_download", fake_start)
    monkeypatch.setattr(app.manager, "is_download_limit_reached", lambda: False)
    target = _missed_recovery_target(app, reservation, station)

    app._recover_missed_reservation(target, "m4a", 192, "title_date")
    _run_after_calls_for(calls, app._on_missed_recovery_finished)

    assert started == [(station, target["start_dt"].strftime("%Y%m%d%H%M%S"),
                        target["end_dt"].strftime("%Y%m%d%H%M%S"))]
    saved = app.manager.get_reservation(reservation["id"])
    assert saved["timefree_downloaded"] is True
    assert saved["auto_recovery"] == {"occurrence": target["occurrence"], "attempts": 1}
    assert app._missed_recovery_plan(saved) is None


def test_missed_recovery_waits_without_counting_when_download_limit_reached(app, monkeypatch):
    station = next(s for s in app.manager.get_stations() if not s.startswith("NHK"))
    reservation = _add_missed_reservation(app, station)
    _record_after_calls(app, monkeypatch)
    monkeypatch.setattr(app.manager, "is_download_limit_reached", lambda: True)
    monkeypatch.setattr(
        app.manager, "start_timefree_download", lambda *a, **k: pytest.fail("上限なのに開始した")
    )

    app._recover_missed_reservation(_missed_recovery_target(app, reservation, station), "m4a", 192, "title_date")

    assert not app.manager.get_reservation(reservation["id"]).get("auto_recovery")


def test_missed_recovery_uses_radiru_for_nhk_and_counts_failed_attempts(app, monkeypatch):
    """NHKはタイムフリーではなく聴き逃しで取る。聴き逃しに無い回（再放送枠など）は
    失敗として数え、上限に達したら以後は試みない"""
    station = "NHK FM（東京）"
    reservation = _add_missed_reservation(app, station)
    calls = _record_after_calls(app, monkeypatch)
    monkeypatch.setattr(
        app.manager, "start_timefree_download",
        lambda *a, **k: pytest.fail("NHKをタイムフリーで取得しようとした"),
    )
    monkeypatch.setattr(app.radiru_manager, "find_series_for_program",
                        lambda *a, **k: {"series_site_id": "s", "corner_site_id": "c"})
    monkeypatch.setattr(app.radiru_manager, "fetch_series_episodes", lambda *a: [])

    for attempt in range(1, app.MISSED_RECOVERY_MAX_ATTEMPTS + 1):
        target = _missed_recovery_target(app, reservation, station)
        app._recover_missed_reservation(target, "m4a", 192, "title_date")
        assert app.manager.get_reservation(reservation["id"])["auto_recovery"]["attempts"] == attempt

    _run_after_calls_for(calls, app._on_missed_recovery_finished)
    saved = app.manager.get_reservation(reservation["id"])
    assert not saved.get("timefree_downloaded")
    assert app._missed_recovery_plan(saved) is None


def test_missed_recovery_downloads_nhk_episode_from_radiru(app, monkeypatch):
    station = "NHK FM（東京）"
    reservation = _add_missed_reservation(app, station)
    calls = _record_after_calls(app, monkeypatch)
    downloaded = []
    monkeypatch.setattr(app.radiru_manager, "find_series_for_program",
                        lambda *a, **k: {"series_site_id": "s", "corner_site_id": "c"})
    monkeypatch.setattr(app.radiru_manager, "fetch_series_episodes", lambda *a: ["ep"])
    monkeypatch.setattr(app.radiru_manager, "find_episode_for_date",
                        lambda episodes, start, end: {"stream_url": "https://example.invalid/x.m3u8"})
    monkeypatch.setattr(app.radiru_manager, "download_episode",
                        lambda url, path, on_progress=None: downloaded.append(url))
    monkeypatch.setattr(app.manager, "write_metadata_tags", lambda *a: None)

    app._recover_missed_reservation(_missed_recovery_target(app, reservation, station), "m4a", 192, "title_date")
    _run_after_calls_for(calls, app._on_missed_recovery_finished)

    assert downloaded == ["https://example.invalid/x.m3u8"]
    assert app.manager.get_reservation(reservation["id"])["timefree_downloaded"] is True


def test_missed_recovery_skips_when_disabled(app, monkeypatch):
    _add_missed_reservation(app, app.manager.get_stations()[0])
    started = []
    monkeypatch.setattr(app, "_missed_recovery_worker", lambda *a: started.append(a))
    app.auto_recover_missed_var.set(False)
    app._run_missed_reservation_recovery()
    assert started == []


def test_reservation_check_gap_triggers_missed_recovery(app, monkeypatch):
    triggered = []
    monkeypatch.setattr(app, "_run_missed_reservation_recovery", lambda: triggered.append(True))
    now = datetime.now()
    app._last_reservation_check_at = None
    app._detect_reservation_check_gap(now=now)
    app._detect_reservation_check_gap(now=now + timedelta(seconds=15))
    assert triggered == []
    app._detect_reservation_check_gap(now=now + timedelta(hours=3))
    assert triggered == [True]


def test_editing_once_freeword_reservation_makes_it_manual(app):
    """フリーワード由来の予約をダイアログで編集して保存したら手動予約として扱う
    （番組表の更新で編集内容が戻されたり、削除されたりしないようにする）"""
    reservation = app.manager.add_reservation({
        'station': 'TBSラジオ', 'repeat': 'once', 'date_iso': '2026-09-01',
        'start': '05:00', 'end': '06:00', 'title': 'テスト番組',
        'source': 'freeword', 'keyword_id': 'kw1',
    })
    toplevels_before = set(app.root.winfo_children())
    app._open_reservation_dialog(existing=reservation)
    dialog = next(
        w for w in app.root.winfo_children()
        if w not in toplevels_before and isinstance(w, tk.Toplevel)
    )
    try:
        _find_widgets(dialog, cls_name="TButton", text="保存")[0].invoke()
    finally:
        if dialog.winfo_exists():
            dialog.destroy()

    updated = app.manager.get_reservation(reservation['id'])
    assert updated['repeat'] == 'once'
    assert updated.get('source') is None
    assert updated.get('keyword_id') is None


def test_cm_fp_busy_reason_reports_recordings_and_downloads(app):
    """CMフィンガープリント取得は、オンタイム録音・タイムフリー/聴き逃し取得の間は止まる"""
    assert app._cm_fp_busy_reason() is None
    app._active_recordings["a.aac"] = {'station': "TBS", 'title': "x", 'start_dt': None, 'end_dt': None}
    app._active_downloads["NHK-FM|radiru|1"] = {'station': "NHK-FM", 'title': "y"}
    reason = app._cm_fp_busy_reason()
    assert "オンタイム録音中（TBS）" in reason
    assert "NHK-FM「y」" in reason


def test_cm_fp_dialog_saves_settings(app):
    """設定画面で保存した値が設定ファイルと取得処理の両方に反映される"""
    before = set(app.root.winfo_children())
    app._open_cm_fp_dialog()
    dialog = next(w for w in app.root.winfo_children() if w not in before)

    def find(widget, cls, text):
        for child in widget.winfo_children():
            if isinstance(child, cls) and child.cget("text") == text:
                return child
            found = find(child, cls, text)
            if found is not None:
                return found
        return None

    find(dialog, ttk.Checkbutton, "毎日自動で取得する").invoke()
    find(dialog, ttk.Button, "保存").invoke()
    assert app.manager.load_settings()['cm_fp_enabled'] is True
    assert app.manager.load_settings()['cm_fp_window_start'] == 11
    assert app.cm_fp_collector.settings['cm_fp_enabled'] is True
    assert not dialog.winfo_exists()


def _fake_recordings(app, monkeypatch):
    """実際には配信を取りに行かず、録音の開始・停止だけを記録する"""
    active = {}

    def start_recording(station, duration, reservation_id=None, **kwargs):
        recording_id = f"{station}_{len(active)}.aac"
        active[recording_id] = (station, reservation_id)
        return True, recording_id

    def is_recording_active(station=None, reservation_id=None, recording_id=None):
        return any(
            (station is None or st == station)
            and (reservation_id is None or rid == reservation_id)
            and (recording_id is None or key == recording_id)
            for key, (st, rid) in active.items()
        )

    def stop_recording(station=None, recording_id=None):
        for key, (st, _) in list(active.items()):
            if (station is None or st == station) and (recording_id is None or key == recording_id):
                del active[key]

    monkeypatch.setattr(app.manager, "start_recording", start_recording)
    monkeypatch.setattr(app.manager, "is_recording_active", is_recording_active)
    monkeypatch.setattr(app.manager, "stop_recording", stop_recording)
    monkeypatch.setattr(app.manager, "is_station_in_area", lambda station: True)
    return active


def _due(app, monkeypatch, *reservation_ids, station="TBS"):
    now = datetime.now()
    due = [
        ({'id': rid, 'station': station, 'title': rid, 'start': "01:00", 'end': "01:30"},
         now, now + timedelta(minutes=30), now.date().isoformat())
        for rid in reservation_ids
    ]
    monkeypatch.setattr(app.manager, "get_due_reservations", lambda: due)


def test_reservations_on_same_station_record_side_by_side(app, monkeypatch):
    """同じ局で続く番組は、前の録音を止めずに次の録音を始める。3本重なってもよい"""
    active = _fake_recordings(app, monkeypatch)
    for reservation_id in ("first", "second", "third"):
        _due(app, monkeypatch, reservation_id)
        app._check_due_reservations()
        app._check_due_reservations()  # 同じ予約は二重に始めない
    assert sorted(rid for _, rid in active.values()) == ["first", "second", "third"]
    assert len(app._active_recordings) == 3
    assert len([i for i in app._build_tray_menu().items if i.text.startswith("録音を停止")]) == 3
    assert app._recording_station_names() == ["TBS"]

    # 停止は1本ずつ
    second = next(key for key, (_, rid) in active.items() if rid == "second")
    app._stop_recording_by_id(second)
    assert sorted(rid for _, rid in active.values()) == ["first", "third"]
    assert len(app._active_recordings) == 2
    app._active_recordings.clear()


def test_reservation_starts_while_station_is_recorded_manually(app, monkeypatch):
    """手動録音中の局でも予約録音が始まり、手動録音は止まらない"""
    active = _fake_recordings(app, monkeypatch)
    station = app.schedule_station_var.get()
    app.duration_var.set("30")
    app._toggle_recording()
    _due(app, monkeypatch, "reserved", station=station)
    app._check_due_reservations()
    assert sorted(str(rid) for _, rid in active.values()) == ["None", "reserved"]

    app._toggle_recording()  # 手動録音の停止は、予約録音に影響しない
    assert [rid for _, rid in active.values()] == ["reserved"]
    assert app._manual_recording_station is None
    app._active_recordings.clear()


# --- 接続元のエリアが変わったとき ----------------------------------------------------

FUKUOKA_STATIONS = {"RKBラジオ": "RKB", "KBCラジオ": "KBC", "NHK-FM": "JOAK-FM"}


def _move_to_fukuoka(app, monkeypatch):
    """以後の認証で、接続元が福岡（JP40）と判定されるようにする"""
    monkeypatch.setattr(app.manager, "_authenticate", lambda: ("JP40", "福岡県", "token"))
    monkeypatch.setattr(
        app.manager, "_fetch_area_station_mapping", lambda area_id: dict(FUKUOKA_STATIONS)
    )


def _add_due_tokyo_reservation(app):
    """福岡では聴けない局（TBS）の、今ちょうど開始時刻を迎えた予約"""
    reservation_id = _add_due_reservation(app)["id"]
    app.manager.update_reservation(reservation_id, {"station": "TBS"})
    return app.manager.get_reservation(reservation_id)


def test_area_change_rebuilds_station_lists_and_area_label(app, monkeypatch):
    app.schedule_station_var.set("TBS")
    app.search_station_vars["NHK-FM"].set(False)
    _move_to_fukuoka(app, monkeypatch)

    assert app.manager.refresh_area() is True
    app.root.update()

    stations = list(FUKUOKA_STATIONS)
    assert "福岡県（JP40）" in app.area_label.cget("text")
    assert list(app.station_combo.cget("values")) == stations
    assert list(app.search_station_vars) == stations
    # 前からある局はチェック状態を引き継ぐ
    assert app.search_station_vars["NHK-FM"].get() is False
    assert app.search_station_vars["RKBラジオ"].get() is True
    # 設定画面の「起動時の局」も新しい局一覧になる
    dialog = app._open_settings_dialog()
    try:
        combos = [w for w in _walk(dialog) if isinstance(w, ttk.Combobox)]
        assert any(list(c.cget("values")) == stations for c in combos)
    finally:
        dialog.destroy()
    # 新しいエリアに無い局を選んでいたら、新しいエリアの局に切り替わる
    assert app.schedule_station_var.get() == "NHK-FM"


def test_reservation_start_stops_retrying_when_area_changed(app, monkeypatch):
    """開始時の認証でエリア外と分かった予約は、番組終了まで再試行し続けない"""
    reservation = _add_due_tokyo_reservation(app)
    _move_to_fukuoka(app, monkeypatch)
    warnings = []
    monkeypatch.setattr(app, "_notify_reservation_warning", warnings.append)
    calls = _record_after_calls(app, monkeypatch)

    app._check_due_reservations()

    assert not [c for c in calls if c[1] == app._resume_reservation_recording]
    assert app.manager.get_reservation(reservation["id"])["last_result"] == "failed"
    assert len(warnings) == 1 and "福岡県" in warnings[0]


def test_due_reservation_rechecks_area_before_giving_up(app, monkeypatch):
    """オフライン起動で関東の局一覧のままでも、予約の局が本来のエリアにあれば録音する"""
    reservation = _add_due_reservation(app)
    app.manager.update_reservation(reservation["id"], {"station": "RKBラジオ"})
    assert not app.manager.is_station_in_area("RKBラジオ")
    _move_to_fukuoka(app, monkeypatch)
    started = []
    monkeypatch.setattr(
        app.manager, "start_recording", lambda station, *a, **k: started.append(station) or (True, "x.aac")
    )
    monkeypatch.setattr(app, "_register_active_recording", lambda *a, **k: None)
    monkeypatch.setattr(app, "_watch_background_recording", lambda *a, **k: None)
    _record_after_calls(app, monkeypatch)

    app._check_due_reservations()

    assert started == ["RKBラジオ"]


def test_interrupted_recording_outside_new_area_does_not_resume(app, monkeypatch):
    reservation = _add_due_tokyo_reservation(app)
    occurrence = datetime.now().date().isoformat()
    _move_to_fukuoka(app, monkeypatch)
    app.manager.refresh_area()
    warnings = []
    monkeypatch.setattr(app, "_notify_reservation_warning", warnings.append)
    calls = _record_after_calls(app, monkeypatch)

    app._on_reservation_recording_complete(
        reservation["id"], occurrence, reservation["station"], False, "x.aac",
        "403 Client Error: Forbidden", datetime.now() + timedelta(minutes=30),
    )

    assert not [c for c in calls if c[1] == app._resume_reservation_recording]
    assert app._reservation_resume_state == {}
    assert len(warnings) == 1 and "福岡県" in warnings[0]


def test_start_failure_hint_names_area_only_for_out_of_area_station(app, monkeypatch):
    _move_to_fukuoka(app, monkeypatch)
    app.manager.refresh_area()
    app.root.update()

    assert "現在のエリア（福岡県）では聴けません" in app._start_failure_hint("TBS")
    assert app._start_failure_hint("RKBラジオ") == "通信状況をご確認ください。"


def test_cm_fp_resumes_interrupted_run_on_same_day(app, monkeypatch):
    """その日の自動取得が途中で終わっていたら（アプリの再起動など）、続きから再開する"""
    from datetime import datetime as _dt
    started = []
    monkeypatch.setattr(app.cm_fp_collector, "is_running", lambda: False)
    monkeypatch.setattr(app.cm_fp_collector, "start_run", lambda reason: started.append(reason) or True)
    monkeypatch.setattr(app, "_queue_due_cm_chapters", lambda: None)
    today = _dt.now().strftime("%Y-%m-%d")
    app.manager.save_settings({
        'cm_fp_enabled': True, 'cm_fp_time': "00:00",
        'cm_fp_last_run_date': today, 'cm_fp_run_pending': False,
    })
    app._check_cm_fp_run_due()
    assert started == []

    app.manager.save_settings({'cm_fp_run_pending': True})
    app._check_cm_fp_run_due()
    assert started == ["前回中断した取得の再開"]
    assert app.manager.load_settings()['cm_fp_last_run_date'] == today


def test_cm_fp_daily_run_marks_pending(app, monkeypatch):
    started = []
    monkeypatch.setattr(app.cm_fp_collector, "is_running", lambda: False)
    monkeypatch.setattr(app.cm_fp_collector, "start_run", lambda reason: started.append(reason) or True)
    monkeypatch.setattr(app, "_queue_due_cm_chapters", lambda: None)
    app.manager.save_settings({
        'cm_fp_enabled': True, 'cm_fp_time': "00:00", 'cm_fp_last_run_date': "2000-01-01",
    })
    app._check_cm_fp_run_due()
    assert started == ["毎日の自動取得"]
    assert app.manager.load_settings()['cm_fp_run_pending'] is True


def _open_freeword_dialog(app, existing=None):
    toplevels_before = set(app.root.winfo_children())
    app._open_freeword_dialog(existing=existing)
    return next(
        w for w in app.root.winfo_children()
        if w not in toplevels_before and isinstance(w, tk.Toplevel)
    )


def test_new_freeword_excludes_reruns_by_default_but_old_ones_keep_behavior(app):
    """新しく登録するキーワードは「再放送は録音しない」が既定でオン。
    以前の版で登録したキーワード（項目が無い）は、編集して保存してもオフのまま"""
    dialog = _open_freeword_dialog(app)
    try:
        entry = _find_widgets(dialog, cls_name="TEntry")[0]
        entry.insert(0, "新しいキーワード")
        _find_widgets(dialog, cls_name="TButton", text="保存")[0].invoke()
    finally:
        if dialog.winfo_exists():
            dialog.destroy()
    new = next(fw for fw in app.manager.load_freewords() if fw['keyword'] == "新しいキーワード")
    assert new['exclude_rerun'] is True
    assert new['weekdays'] is None and new['time_from'] == ''
    assert new['exclude_words'] == ''

    old = app.manager.add_freeword({'keyword': "古いキーワード", 'stations': ['TBS']})
    dialog = _open_freeword_dialog(app, existing=old)
    try:
        _find_widgets(dialog, cls_name="TButton", text="保存")[0].invoke()
    finally:
        if dialog.winfo_exists():
            dialog.destroy()
    assert app.manager.get_freeword(old['id'])['exclude_rerun'] is False


def test_freeword_dialog_saves_weekdays_and_time_range(app):
    old = app.manager.add_freeword({'keyword': "キーワード", 'stations': ['TBS']})
    dialog = _open_freeword_dialog(app, existing=old)
    try:
        _find_widgets(dialog, cls_name="TCheckbutton", text="曜日を指定")[0].invoke()
        _find_widgets(dialog, cls_name="TCheckbutton", text="土")[0].invoke()
        _find_widgets(dialog, cls_name="TCheckbutton", text="時間帯を指定")[0].invoke()
        entries = _find_widgets(dialog, cls_name="TEntry")
        time_from, time_to = entries[1], entries[2]
        time_from.delete(0, tk.END)
        time_from.insert(0, "22:00")
        time_to.delete(0, tk.END)
        time_to.insert(0, "3:00")
        _find_widgets(dialog, cls_name="TButton", text="保存")[0].invoke()
    finally:
        if dialog.winfo_exists():
            dialog.destroy()
    saved = app.manager.get_freeword(old['id'])
    assert saved['weekdays'] == [0, 1, 2, 3, 4, 5]
    assert (saved['time_from'], saved['time_to']) == ("22:00", "03:00")


# --- 録音保存先の空き容量の警告 ------------------------------------------------

_GB = 1024 ** 3
_MB = 1024 ** 2


@pytest.fixture
def disk_warnings(app, monkeypatch):
    shown = []
    monkeypatch.setattr(messagebox, "showwarning", lambda title, message, **k: shown.append(message))
    return shown


def test_disk_space_warns_once_a_day_and_again_when_critical(app, disk_warnings):
    folder = app.manager.output_dir
    day1, day2 = datetime(2026, 12, 14).date(), datetime(2026, 12, 15).date()

    app._on_disk_space_checked(folder, 2 * _GB, today=day1)  # ちょうど2GBは十分
    assert disk_warnings == []
    app._on_disk_space_checked(folder, int(1.5 * _GB), today=day1)
    app._on_disk_space_checked(folder, int(1.4 * _GB), today=day1)
    assert len(disk_warnings) == 1
    assert "1.5GB" in disk_warnings[0] and str(folder) in disk_warnings[0]

    app._on_disk_space_checked(folder, 400 * _MB, today=day1)
    app._on_disk_space_checked(folder, 600 * _MB, today=day1)  # 少し戻っても同じ日は繰り返さない
    assert len(disk_warnings) == 2
    assert "400MB" in disk_warnings[1] and "失敗するおそれ" in disk_warnings[1]

    app._on_disk_space_checked(folder, 600 * _MB, today=day2)
    assert len(disk_warnings) == 3


def test_disk_space_warns_again_after_space_was_freed(app, disk_warnings):
    folder = app.manager.output_dir
    for free in (_GB, 10 * _GB, _GB):
        app._on_disk_space_checked(folder, free)
    assert len(disk_warnings) == 2


def test_disk_space_warning_uses_tray_when_minimized(app, disk_warnings, monkeypatch):
    sent = []
    monkeypatch.setattr(app, "_tray_icon", object())
    monkeypatch.setattr(app, "_notify_via_tray", lambda title, message: sent.append(message))
    app._on_disk_space_checked(app.manager.output_dir, _GB)
    assert len(sent) == 1 and disk_warnings == []


def test_disk_space_warning_dialogs_do_not_pile_up(app, monkeypatch):
    shown = []

    def showwarning(title, message, **k):
        shown.append(message)
        app._notify_disk_warning("開いている間に出た次の警告")

    monkeypatch.setattr(messagebox, "showwarning", showwarning)
    app._notify_disk_warning("最初の警告")
    app._notify_disk_warning("閉じた後の警告")
    assert shown == ["最初の警告", "閉じた後の警告"]


def test_check_disk_space_reschedules_and_reports_low_space(app, disk_warnings, monkeypatch):
    monkeypatch.setattr("gui.disk_watch.free_bytes", lambda folder: _GB)
    app.root.after_cancel(app._disk_check_job)
    first_job = app._disk_check_job
    app.root.after(0, app._check_disk_space)
    deadline = time.time() + 5

    def stop_when_done():
        if disk_warnings or time.time() > deadline:
            app.root.quit()
        else:
            app.root.after(20, stop_when_done)

    app.root.after(20, stop_when_done)
    app.root.mainloop()
    assert len(disk_warnings) == 1
    assert app._disk_check_job != first_job


def test_free_bytes_uses_existing_parent_and_survives_errors(tmp_path, monkeypatch):
    from gui import disk_watch

    assert disk_watch.free_bytes(tmp_path / "missing" / "deeper") > 0

    def broken(path):
        raise PermissionError("つながらないドライブ")

    monkeypatch.setattr(disk_watch.shutil, "disk_usage", broken)
    assert disk_watch.free_bytes(tmp_path) is None


# --- 録音保存先の保存と復元 ----------------------------------------------------

def _restart_app(app):
    """同じ設定ファイルのままアプリを起動し直した状態を作る"""
    _cancel_periodic_jobs(app)
    restarted = RecRApp(app.root)
    _cancel_periodic_jobs(restarted)
    return restarted


def test_changed_output_dir_survives_restart(app, monkeypatch, tmp_path):
    chosen = tmp_path / "録音 保存先"
    monkeypatch.setattr("gui.settings_menu.filedialog.askdirectory", lambda **k: str(chosen))
    app._change_output_dir()
    assert app.manager.output_dir == chosen and chosen.is_dir()

    assert _restart_app(app).manager.output_dir == chosen


def test_unavailable_output_dir_falls_back_but_keeps_setting(app, monkeypatch, tmp_path):
    default_dir = app.manager.output_dir
    blocker = tmp_path / "blocker"
    blocker.write_text("フォルダではない")
    missing = blocker / "recordings"  # 作れない場所（つながっていないドライブの代わり）
    app.manager.save_settings({'output_dir': str(missing)})
    notices = []
    monkeypatch.setattr(
        RecRApp, "_notify_output_dir_unavailable", lambda self, folder: notices.append(folder), raising=False
    )

    restarted = _restart_app(app)
    assert restarted.manager.output_dir == default_dir
    assert notices == [missing]
    # 次につながったときに元の保存先へ戻れるよう、設定は残しておく
    assert restarted.manager.load_settings()['output_dir'] == str(missing)

    blocker.unlink()
    assert _restart_app(restarted).manager.output_dir == missing


def test_change_output_dir_to_unusable_folder_keeps_current(app, monkeypatch, tmp_path):
    before = app.manager.output_dir
    blocker = tmp_path / "blocker"
    blocker.write_text("フォルダではない")
    errors = []
    monkeypatch.setattr(messagebox, "showerror", lambda title, message, **k: errors.append(message))
    monkeypatch.setattr(
        "gui.settings_menu.filedialog.askdirectory", lambda **k: str(blocker / "recordings")
    )
    app._change_output_dir()
    assert app.manager.output_dir == before
    assert 'output_dir' not in app.manager.load_settings()
    assert len(errors) == 1


def test_every_menu_setting_survives_restart(app, monkeypatch):
    """設定画面・上部バー・番組表で変えられる項目を全部変えて、再起動後も残っていることを確かめる"""
    monkeypatch.setattr(app, "display_schedule", lambda *a, **k: None)
    app.manager.station_mapping = {"NHK-FM": "JOAK-FM", "TBSラジオ": "TBS"}
    monkeypatch.setattr(RadikoManager, "get_stations", lambda self: ["NHK-FM", "TBSラジオ"])

    by_variable = [
        ("theme_var", "retro", "_on_theme_changed"),
        ("eq_mode_var", "spectrum", "_on_eq_mode_changed"),
        ("format_var", "mp3", "_on_format_changed"),
        ("bitrate_var", "320", "_on_bitrate_changed"),
        ("filename_pattern_var", "title_date", "_on_filename_pattern_changed"),
        ("default_station_var", "TBSラジオ", "_on_default_station_changed"),
        ("recording_margin_before_var", 45, "_on_recording_margin_changed"),
        ("recording_margin_after_var", 90, "_on_recording_margin_changed"),
        ("prevent_sleep_var", False, "_on_prevent_sleep_changed"),
        ("auto_recover_missed_var", False, "_on_auto_recover_missed_changed"),
        ("schedule_font_size_var", "large", "_on_schedule_font_size_changed"),
        ("launch_at_login_var", True, "_on_launch_at_login_changed"),
    ]
    for name, value, handler in by_variable:
        assert getattr(app, name).get() != value, name
        getattr(app, name).set(value)
        getattr(app, handler)()

    app._apply_setting_changes({'fetch_days': 7, 'stale': 2, 'downloads': 6})

    restarted = _restart_app(app)
    for name, value, _ in by_variable:
        assert getattr(restarted, name).get() == value, name
    assert restarted.SCHEDULE_FETCH_DAYS == 7
    assert restarted.SCHEDULE_STALE_THRESHOLD_DAYS == 2
    assert restarted.manager.max_concurrent_timefree_downloads == 6
    assert restarted.manager.recording_margin_before_seconds == 45
    assert restarted.manager.recording_margin_after_seconds == 90


def test_shared_margin_from_older_version_applies_to_both_sides(app):
    app.manager.save_settings({'recording_margin_seconds': 90})
    restarted = _restart_app(app)
    assert restarted.manager.recording_margin_before_seconds == 90
    assert restarted.manager.recording_margin_after_seconds == 90


def test_margin_selectors_follow_settings_unless_chosen(app):
    app.manager.recording_margin_after_seconds = 90
    frame, read = app._create_margin_selectors(app.root, {'margin_before': 30})
    assert read() == {'margin_before': 30, 'margin_after': None}
    after = [w for w in frame.winfo_children() if isinstance(w, ttk.Combobox)][1]
    assert after.get() == "設定に合わせる（90秒）"
    frame.destroy()


def test_dialog_settings_survive_restart(app):
    """専用の画面で変える設定（全局自動更新の時刻・CMフィンガープリント）が再起動後も読み込まれる"""
    saved = {
        'full_schedule_refresh_time': "04:30",
        'cm_fp_enabled': True, 'cm_fp_time': "07:15", 'cm_fp_window_start': 9,
        'cm_fp_window_end': 25, 'cm_fp_retention_days': 14, 'cm_fp_keep_audio': True,
        'cm_chapter_auto': False,
    }
    app.manager.save_settings(saved)
    restarted = _restart_app(app)
    assert restarted.FULL_SCHEDULE_REFRESH_TIME == "04:30"
    loaded = {**restarted.cm_fp_collector.settings, **restarted.cm_chapterer.settings}
    for key, value in saved.items():
        if key != 'full_schedule_refresh_time':
            assert loaded[key] == value, key


# --- 予約一覧の初期の並び ------------------------------------------------------

def test_reservation_list_is_sorted_by_air_time_by_default(app):
    now = datetime.now()

    def add(title, start_dt, **extra):
        app.manager.add_reservation({
            'station': "NHK-FM", 'repeat': 'once', 'date_iso': start_dt.strftime("%Y-%m-%d"),
            'start': start_dt.strftime("%H:%M"),
            'end': (start_dt + timedelta(minutes=30)).strftime("%H:%M"), 'title': title, **extra,
        })

    weekly_start = now + timedelta(days=2)
    add("3日後", now + timedelta(days=3))
    add("毎週（次は2日後）", weekly_start, repeat='weekly', weekday=weekly_start.weekday())
    add("録音済み", now - timedelta(days=1), last_run_date="2026-01-01", last_result='success')
    add("明日", now + timedelta(days=1))
    app._refresh_reservation_list()

    tree = app.reservation_tree

    def titles():
        return [tree.set(item, "title") for item in tree.get_children("")]

    expected = ["録音済み", "明日", "毎週（次は2日後）", "3日後"]
    assert titles() == expected

    # 最初に見出しをクリックしたら逆順になり、一覧を作り直しても保たれる
    tree.tk.call(tree.heading("schedule", "command"))
    assert titles() == expected[::-1]
    app._refresh_reservation_list()
    assert titles() == expected[::-1]


def test_theme_defaults_to_modern_and_ignores_old_light_dark_setting(app):
    """旧版の 'theme'（light/dark）が残っていても、新しい版はモダンで始まり、
    旧版の値は書き換えない（旧版に戻したときに起動できなくならないように）
    """
    app.manager.save_settings({'theme': 'dark'})
    restarted = _restart_app(app)
    assert restarted.theme_var.get() == "modern"

    restarted.theme_var.set("retro")
    restarted._on_theme_changed()
    settings = restarted.manager.load_settings()
    assert settings['ui_theme'] == "retro"
    assert settings['theme'] == "dark"


def test_theme_switch_recolors_widgets_without_restart(app):
    """テーマを切り替えると、ttkのスタイルと、ttk以外の部品（番組表・メニュー）が塗り直される"""
    from tkinter import ttk
    from gui import theme

    style = ttk.Style(app.root)
    for name in ("modern", "retro"):
        app.theme_var.set(name)
        app._on_theme_changed()
        expected = theme.colors(name)
        assert style.lookup("TFrame", "background") == expected["bg"]
        assert style.lookup("Accent.TButton", "background") == expected["accent"]
        assert str(app.schedule_canvas.cget("background")) == expected["bg"]
        assert str(app._menus[0].cget("background")) == expected["panel"]
        assert app._get_schedule_colors()["reserved_outline"] == expected["accent"]


def test_gui_code_has_no_hard_coded_colors():
    """色は gui/theme.py にだけ書く（画面側に直接書くとテーマ切り替えに追従しない）"""
    import re
    from pathlib import Path

    repo = Path(__file__).resolve().parent.parent
    pattern = re.compile(r'["\'](#[0-9a-fA-F]{3,6}|gray\d+|red|blue|white|black)["\']')
    offenders = []
    for path in list((repo / "gui").glob("*.py")) + [repo / "src" / "main.py"]:
        if path.name == "theme.py":
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if pattern.search(line):
                offenders.append(f"{path.name}:{number}: {line.strip()}")
    assert not offenders, "\n".join(offenders)


def test_tabs_are_the_five_new_ones_and_start_on_the_program_guide(app):
    labels = [app.notebook.tab(i, "text") for i in range(app.notebook.index("end"))]
    assert labels == ["番組表", "予約", "キーワード", "録音ファイル", "お知らせ"]
    assert app.notebook.select() == str(app._tab_frames["schedule"])
    app.select_tab("notice")
    assert app.notebook.select() == str(app._tab_frames["notice"])
    assert str(app._tab_widgets["notice"][0].cget("style")) == "TabOn.TLabel"
    assert str(app._tab_widgets["schedule"][0].cget("style")) == "Tab.TLabel"


def test_record_button_shows_duration_and_rejects_bad_input(app, monkeypatch):
    app.duration_var.set("90")
    assert app.record_button.cget("text") == "● 録音 90分"
    errors = []
    monkeypatch.setattr(messagebox, "showerror", lambda *a, **k: errors.append(a))
    for bad in ("0", "361", "abc"):
        app.duration_var.set(bad)
        assert app.record_button.cget("text") == "● 録音"
        app.start_recording()
    assert len(errors) == 3


def test_playback_keeps_its_station_when_the_selector_changes(app, monkeypatch):
    stations = app.manager.get_stations()
    if len(stations) < 2:
        pytest.skip("局が2つ以上必要")
    played = []
    monkeypatch.setattr(app.manager, "play_live", lambda st: played.append(st) or True)
    monkeypatch.setattr(app.manager, "is_playing", lambda: True)
    monkeypatch.setattr(app.manager, "stop_playback", lambda: None)
    monkeypatch.setattr(app, "on_schedule_station_changed", lambda *a: None)
    app.schedule_station_var.set(stations[0])
    app._toggle_playback()
    assert app.play_button.cget("text") == "■ 停止"
    app.schedule_station_var.set(stations[1])
    assert app._playing_station == stations[0]
    assert app.playing_label.cget("text") == f"再生中: {stations[0]}"
    app._toggle_playback()
    assert app.play_button.cget("text") == "▶ 再生"
    assert app.playing_label.cget("text") == ""
    assert played == [stations[0]]


def test_manual_recording_turns_record_button_into_stop(app, monkeypatch):
    station = app.schedule_station_var.get()
    active = {"on": False}

    def fake_start(st, minutes, **kwargs):
        active["on"] = True
        return True, "dummy.aac"

    monkeypatch.setattr(app.manager, "start_recording", fake_start)
    monkeypatch.setattr(app.manager, "is_recording_active", lambda *a, **k: active["on"])
    monkeypatch.setattr(app.manager, "stop_recording", lambda **k: active.update(on=False))
    app.duration_var.set("30")
    app._toggle_recording()
    assert app._manual_recording_station == station
    assert app.record_button.cget("text") == "■ 停止"
    assert app.active_strip.winfo_manager() == "pack"
    app._toggle_recording()
    assert app._manual_recording_station is None
    assert app.record_button.cget("text") == "● 録音 30分"
    assert app.active_strip.winfo_manager() == ""


def test_download_strip_shows_progress_and_hides_when_done(app):
    app._register_active_download("TBS|20261215100000", "TBS", "20261215100000", "番組")
    assert app.active_strip.winfo_manager() == "pack"
    app._update_active_download_progress("TBS|20261215100000", 21, 50)
    label, bar = app._download_progress_labels["TBS|20261215100000"]
    assert "42%" in label.cget("text")
    assert float(bar.cget("value")) == 42
    app._unregister_active_download("TBS|20261215100000")
    assert app.active_strip.winfo_manager() == ""


def test_record_menu_sets_duration_and_enables_bitrate_only_for_mp3(app):
    app._open_record_menu()
    try:
        assert app._record_menu is not None
        app.format_var.set("aac")
        app._on_format_changed()
        assert str(app.bitrate_combo.cget("state")) == "disabled"
        app.format_var.set("mp3")
        app._on_format_changed()
        assert str(app.bitrate_combo.cget("state")) == "readonly"
        app.duration_var.set("120")
        assert app.record_button.cget("text") == "● 録音 120分"
    finally:
        app._close_record_menu()
    assert app._record_menu is None


def test_meter_defaults_to_vu_but_keeps_a_saved_choice(app):
    assert app.eq_mode_var.get() == "peak"
    app.eq_mode_var.set("spectrum")
    app._on_eq_mode_changed()
    assert _restart_app(app).eq_mode_var.get() == "spectrum"


def _guide_program(day, start, end, title, **extra):
    return {'date': f'{day.month}/{day.day}', 'date_iso': day.strftime('%Y-%m-%d'),
            'start': start, 'end': end, 'title': title, **extra}


def _header_labels(app):
    return [
        w.cget('text') for cell in app.day_header_frame.winfo_children()
        for w in cell.winfo_children() if w.winfo_class() == 'TLabel'
    ]


def test_next_week_shows_seven_empty_columns_with_dates(app):
    today = _broadcast_now().date()
    programs = [_guide_program(today, '23:00', '23:30', '今日の番組')]
    app._schedule_week_offset = 1
    app.display_schedule(programs, mode='upcoming')
    labels = _header_labels(app)
    assert len(labels) == 7
    first = today + timedelta(days=7)
    assert labels[0].startswith(f"{first.month}/{first.day}(")
    assert any("この週の番組表はまだありません" in t for t in _canvas_texts(app.schedule_canvas))
    app._schedule_week_offset = 0
    app.display_schedule(programs, mode='upcoming')
    assert _header_labels(app)[0] == f"{today.month}/{today.day}"


def test_columns_stretch_to_the_window_width(app):
    app.schedule_canvas.update_idletasks()
    width = app.schedule_canvas.winfo_width()
    expected = max(app.SCHEDULE_MIN_COLUMN_WIDTH, (width - app.TIME_LABEL_WIDTH - 2) // 7)
    assert app._schedule_column_width() == expected


def test_guide_text_is_cleaned_for_display_only(app):
    today = _broadcast_now().date()
    program = _guide_program(today, '23:00', '23:50', 'Ｅｌｖ１ｓ', desc='特集<br>です')
    app.display_schedule([program], mode='upcoming')
    texts = _canvas_texts(app.schedule_canvas)
    assert any("Elv1s" in t for t in texts)
    assert not any("<br>" in t for t in texts)
    assert program['title'] == 'Ｅｌｖ１ｓ'  # 元のデータは変えない


def test_radiru_mark_is_removed_when_the_episode_is_not_available(app, monkeypatch):
    day = _broadcast_now() - timedelta(days=1)
    programs = [_guide_program(day, '18:00', '18:50', 'マイ・フェイバリット・アルバム')]
    entry = {'series_site_id': 'S', 'corner_site_id': '01', 'title': 'x'}
    monkeypatch.setattr(app.radiru_manager, "load_index", lambda: {})
    monkeypatch.setattr(app.radiru_manager, "find_series_for_program", lambda *a, **k: entry)
    monkeypatch.setattr(app.radiru_manager, "fetch_series_episodes", lambda *a: [])
    started = []
    monkeypatch.setattr(RecRApp, "_start_radiru_episode_check", lambda self, checks: started.append(checks))
    app.schedule_station_var.set("NHK FM(東京)")
    app.display_schedule(programs, mode='timefree')
    assert "聴" in _canvas_texts(app.schedule_canvas)
    assert "聴き逃しで取得可" in app.legend_label.cget("text")

    app._radiru_episode_check_worker(app._radiru_check_generation, started[0])
    app.root.update()
    texts = _canvas_texts(app.schedule_canvas)
    assert "聴" not in texts
    assert any(t.startswith("18:00 マイ") for t in texts)

    app.display_schedule(programs, mode='upcoming')
    assert app.legend_label.cget("text") == ""


def test_view_buttons_switch_week_and_timefree(app, monkeypatch):
    calls = []
    monkeypatch.setattr(app, "load_schedule_for_current_station", lambda: calls.append(('up', app._schedule_week_offset)))
    monkeypatch.setattr(app, "load_timefree_schedule_for_current_station", lambda: calls.append(('tf', None)))
    for view in ('week1', 'timefree', 'week0'):
        app.schedule_view_var.set(view)
        app._on_schedule_view_changed()
    assert calls == [('up', 1), ('tf', None), ('up', 0)]
    assert app.schedule_mode_var.get() == 'upcoming'


def test_search_opens_in_place_of_the_guide_and_jumps_back(app, monkeypatch):
    station = app.schedule_station_var.get()
    later = datetime.now().date() + timedelta(days=9)
    program = _guide_program(later, '21:00', '22:00', 'クラシックの時間')
    app.manager.save_schedule_cache(station, [program])
    for name, var in app.search_station_vars.items():
        var.set(name == station)

    app.guide_search_entry.focus_set()
    app.root.update()
    app.guide_search_var.set("クラシック")
    app._search_placeholder_shown = False
    app._on_guide_search_enter()
    assert app._search_panel_visible
    assert app.search_panel.winfo_manager() == "pack" and app._grid_container.winfo_manager() == ""
    rows = app.search_results_tree.get_children()
    assert len(rows) == 1

    app.search_results_tree.selection_set(rows[0])
    app.root.update()
    assert not app._search_panel_visible
    assert app._grid_container.winfo_manager() == "pack"
    assert app.schedule_view_var.get() == 'week1'  # 9日後の番組なので次の週


def test_search_placeholder_is_not_searched(app):
    app.root.focus_force()
    app.schedule_canvas.focus_set()
    app.root.update()
    assert app.guide_search_var.get() == app.SEARCH_PLACEHOLDER
    app._on_guide_search_enter()
    assert not app._search_panel_visible


def test_font_size_menu_updates_the_saved_setting(app, monkeypatch):
    monkeypatch.setattr(app, "display_schedule", lambda *a, **k: None)
    app.schedule_font_label_var.set("大")
    app._on_font_label_selected()
    assert app.schedule_font_size_var.get() == 'large'
    assert app.manager.load_settings()['schedule_font_size'] == 'large'


def test_tooltip_stays_on_screen(app):
    program = _guide_program(datetime.now().date(), '05:00', '06:00', '番組', desc='説明<br>二行目')

    class Corner:
        x_root = app.root.winfo_screenwidth() - 5
        y_root = app.root.winfo_screenheight() - 5

    app._show_tooltip(Corner, program)
    app.root.update()
    tip = app._tooltip
    assert tip.winfo_rootx() + tip.winfo_width() <= app.root.winfo_screenwidth()
    assert tip.winfo_rooty() + tip.winfo_height() <= app.root.winfo_screenheight()
    app._hide_tooltip()


def test_tooltip_does_not_wait_for_image_download(app, monkeypatch):
    """画像がまだ無い番組でも、通信を待たずにすぐツールチップを出し、届いたら画像付きで出し直す"""
    import io
    import threading
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (40, 30), "red").save(buf, format="PNG")
    released = threading.Event()
    fetched = []

    def slow_get_image(url):
        released.wait(5)
        fetched.append(url)
        return buf.getvalue()

    monkeypatch.setattr(app.manager, "get_image", slow_get_image)
    monkeypatch.setattr(app.manager, "has_cached_image", lambda url: False)
    app._image_cache.clear()
    program = _guide_program(datetime.now().date(), '05:00', '06:00', '番組')
    program['img'] = "https://example.invalid/slow.png"

    class Pointer:
        x_root = 100
        y_root = 100

    app._show_tooltip(Pointer, program)  # 通信の完了を待たずに戻る
    assert fetched == []
    first = app._tooltip
    assert first is not None
    # 同じ画像を取得中に出し直しても、取りに行くのは1回だけ
    app._show_tooltip(Pointer, program)
    assert len(app._image_loading) == 1

    # テストではmainloopが回っていないので、裏のスレッドからのafterは受け取って、ここで実行する
    queued = []
    real_after = app.root.after
    monkeypatch.setattr(
        app.root, "after",
        lambda ms, func=None, *args: queued.append((func, args)) if threading.current_thread()
        is not threading.main_thread() else real_after(ms, func, *args)
    )
    released.set()
    for _ in range(250):
        if queued:
            break
        time.sleep(0.02)
    for func, args in queued:
        func(*args)
    app.root.update()
    assert fetched == [program['img']]
    assert app._image_cache[program['img']] is not None
    labels = [w for w in app._tooltip.winfo_children()[0].winfo_children() if w.cget('image')]
    assert labels, "画像が届いたらツールチップに画像が入る"
    app._hide_tooltip()


def test_reservation_dates_read_today_and_tomorrow_and_disabled_rows_are_dimmed(app, monkeypatch):
    today = datetime.now().date()
    reservations = [
        {'id': 't', 'station': 'A', 'repeat': 'once', 'date_iso': today.isoformat(),
         'start': '23:00', 'end': '23:50', 'title': 'Ｔｏｄａｙ', 'enabled': True},
        {'id': 'm', 'station': 'A', 'repeat': 'once', 'date_iso': (today + timedelta(days=1)).isoformat(),
         'start': '18:00', 'end': '18:50', 'title': 'b', 'enabled': False},
        {'id': 'w', 'station': 'A', 'repeat': 'weekly', 'weekday': 2,
         'start': '22:00', 'end': '23:00', 'title': 'c', 'enabled': True},
    ]
    monkeypatch.setattr(app.manager, "load_reservations", lambda: reservations)
    app._refresh_reservation_list()
    tree = app.reservation_tree
    rows = {app._reservation_row_map[i]: (tree.set(i), tree.item(i, "tags")) for i in tree.get_children("")}
    assert rows['t'][0]['schedule'] == "今日 23:00–23:50"
    assert rows['t'][0]['title'] == "Today"
    assert rows['m'][0]['schedule'] == "明日 18:00–18:50"
    assert rows['m'][0]['status'] == "無効" and "disabled" in rows['m'][1]
    assert rows['w'][0]['schedule'] == "毎週水曜 22:00–23:00"
    assert app.reservation_count_label.cget("text") == "3件"


def test_delete_buttons_work_only_with_a_selection(app, monkeypatch):
    reservations = [{'id': 'x', 'station': 'A', 'repeat': 'once', 'date_iso': '2099-01-01',
                     'start': '10:00', 'end': '11:00', 'title': 't', 'enabled': True}]
    monkeypatch.setattr(app.manager, "load_reservations", lambda: reservations)
    app._refresh_reservation_list()
    tree = app.reservation_tree
    assert app.reservation_delete_button.instate(["disabled"])
    tree.selection_set(tree.get_children("")[0])
    app.root.update()
    assert not app.reservation_delete_button.instate(["disabled"])
    assert app.freeword_delete_button.instate(["disabled"])


def test_freeword_list_shows_on_off_and_dash_for_no_conditions(app):
    app.manager.add_freeword({"keyword": "あ", "stations": ["A"]})
    app.manager.add_freeword({"keyword": "い", "stations": ["A"], "enabled": False, "exclude_rerun": True})
    app._refresh_freeword_list()
    tree = app.freeword_tree
    rows = {tree.set(i, "keyword"): (tree.set(i), tree.item(i, "tags")) for i in tree.get_children("")}
    assert rows["あ"][0]["enabled"] == "オン" and rows["あ"][0]["conditions"] == "—"
    assert rows["い"][0]["enabled"] == "オフ" and "disabled" in rows["い"][1]


def test_files_list_reads_station_title_and_time_from_tags_and_name(app, tmp_path):
    from mutagen.id3 import ID3, TALB, TIT3
    app.manager.output_dir = tmp_path
    tagged = tmp_path / "TBSラジオ_20261207_210500.mp3"
    tagged.write_bytes(b"\0" * 2048)
    tags = ID3()
    tags.add(TALB(encoding=3, text=["TBSラジオ"]))
    tags.add(TIT3(encoding=3, text=["番組の名前"]))
    tags.save(tagged, v2_version=3)
    plain = tmp_path / "memo.mp3"
    plain.write_bytes(b"\0" * 1024)
    app._refresh_files_list()
    tree = app.files_tree
    rows = {tree.set(i, "title"): tree.set(i) for i in tree.get_children("")}
    assert rows["番組の名前"]["station"] == "TBSラジオ"
    assert rows["番組の名前"]["datetime"] == "12/07(月) 21:05"
    assert rows["memo.mp3"]["station"] == ""
    assert app.files_count_label.cget("text") == "2件の録音"


def test_notice_badge_shows_until_the_tab_is_opened(app):
    app.select_tab("schedule")
    app._set_notice_text("## Ver9.99 リリース\n\n- 新しい機能")
    assert app._tab_badges["notice"].winfo_manager() == "place"
    app.select_tab("notice")
    assert app._tab_badges["notice"].winfo_manager() == ""
    assert app.manager.load_settings()["notice_seen_hash"] == app._notice_hash
    app.select_tab("schedule")
    app._set_notice_text("## Ver9.99 リリース\n\n- 新しい機能")
    assert app._tab_badges["notice"].winfo_manager() == ""
    # 取得に失敗した文面では印を付けない
    app._set_notice_text("お知らせを取得できませんでした。", status="取得失敗")
    assert app._tab_badges["notice"].winfo_manager() == ""


def test_notice_ad_slot_is_hidden_while_there_are_no_ads(app):
    assert app.notice_ad_frame.winfo_manager() == ""
    app._set_notice_ad_visible(True)
    assert app.notice_ad_frame.winfo_manager() == "pack"
    app._set_notice_ad_visible(False)


def _latest_toplevel(app):
    """一番新しいダイアログ（後ろを暗くする幕は除く）"""
    return [w for w in app.root.winfo_children()
            if isinstance(w, tk.Toplevel) and not w.wm_overrideredirect()][-1]


def _walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from _walk(child)


def test_dialog_uses_panel_styles_and_buttons_at_bottom_right(app):
    app._open_reservation_dialog()
    dialog = _latest_toplevel(app)
    try:
        labels = [w for w in _walk(dialog) if isinstance(w, ttk.Label)]
        assert labels[0].cget("text") == "新規予約"
        assert labels[0].cget("style") == "DialogHead.TLabel"
        # 既定の見た目の部品は、パネル色のダイアログ用に置き換わっている
        assert not [w for w in labels if str(w.cget("style")) in ("", "TLabel")]
        radios = [w for w in _walk(dialog) if isinstance(w, ttk.Radiobutton)]
        assert radios and all(w.cget("style") == "Dialog.TRadiobutton" for w in radios)
        # 主ボタンは右端でアクセント色、その左に「キャンセル」
        buttons = [w for w in _walk(dialog) if isinstance(w, ttk.Button)
                   and w.cget("text") in ("保存", "キャンセル")]
        save = next(b for b in buttons if b.cget("text") == "保存")
        cancel = next(b for b in buttons if b.cget("text") == "キャンセル")
        assert save.cget("style") == "Accent.TButton"
        assert save.master is cancel.master
        assert save.master.pack_slaves() == [save, cancel]  # side=RIGHT で右から並ぶ
    finally:
        dialog.destroy()


def test_dialog_scrim_closes_with_the_dialog(app):
    dialog, body, buttons = app._create_dialog("テスト", "テスト")
    dialog.deiconify()
    app.root.deiconify()
    app.root.update()
    scrim = app._show_dialog_scrim(dialog)
    try:
        assert scrim is not None and scrim.winfo_exists()
        assert scrim.wm_overrideredirect()
        dialog.destroy()
        app.root.update()
        assert not scrim.winfo_exists()
    finally:
        if scrim is not None and scrim.winfo_exists():
            scrim.destroy()
        if dialog.winfo_exists():
            dialog.destroy()


def test_calendar_belongs_to_the_dialog_and_marks_the_chosen_day(app):
    app._open_reservation_dialog(prefill={"repeat": "once", "date_iso": "2030-03-14"})
    dialog = _latest_toplevel(app)
    try:
        button = next(w for w in _walk(dialog)
                      if isinstance(w, ttk.Button) and w.cget("text") == "カレンダー")
        button.invoke()
        popup = next(w for w in dialog.winfo_children() if isinstance(w, tk.Toplevel))
        days = {w.cget("text"): w for w in _walk(popup) if isinstance(w, ttk.Button)}
        assert days["14"].cget("style") == "Calendar.Accent.TButton"
        assert days["15"].cget("style") == "Calendar.TButton"
        days["20"].invoke()
        assert not popup.winfo_exists()
        entry = next(w for w in _walk(dialog) if w.winfo_class() == "TEntry")
        assert entry.get() == "2030-03-20"
    finally:
        dialog.destroy()


def _settings_widgets(dialog):
    """設定画面の部品を、左のラベル名で引けるようにする"""
    found = {}
    for widget in _walk(dialog):
        if isinstance(widget, ttk.Label) and widget.winfo_manager() == "grid":
            info = widget.grid_info()
            if int(info["column"]) == 0:
                for other in widget.master.grid_slaves(row=int(info["row"]), column=1):
                    found[widget.cget("text")] = other
    return found


def _press(dialog, text):
    next(w for w in _walk(dialog) if isinstance(w, ttk.Button) and w.cget("text") == text).invoke()


def test_settings_dialog_applies_only_on_save(app, monkeypatch):
    monkeypatch.setattr(app, "_run_missed_reservation_recovery", lambda: None)
    dialog = app._open_settings_dialog()
    fields = _settings_widgets(dialog)
    # 取得日数の入力欄（数字の欄は Frame の中の Entry）
    fetch_entry = next(w for w in _walk(fields["取得日数"]) if w.winfo_class() == "TEntry")
    fetch_entry.delete(0, tk.END)
    fetch_entry.insert(0, "5")
    fields["ファイル名の形式"].set("番組名_日付")
    fields["ファイル名の形式"].event_generate("<<ComboboxSelected>>")
    app.root.update()
    # キャンセルなら何も変わらない
    _press(dialog, "キャンセル")
    assert not dialog.winfo_exists()
    assert app.SCHEDULE_FETCH_DAYS != 5
    assert app.filename_pattern_var.get() == "station_datetime"

    dialog = app._open_settings_dialog()
    fields = _settings_widgets(dialog)
    fetch_entry = next(w for w in _walk(fields["取得日数"]) if w.winfo_class() == "TEntry")
    fetch_entry.delete(0, tk.END)
    fetch_entry.insert(0, "5")
    fields["ファイル名の形式"].set("番組名_日付")
    eq_radio = next(w for w in _walk(fields["イコライザー表示"])
                    if isinstance(w, ttk.Radiobutton) and w.cget("text") == "スペクトラム")
    eq_radio.invoke()
    _press(dialog, "保存")
    assert not dialog.winfo_exists()
    assert app.SCHEDULE_FETCH_DAYS == 5
    assert app.filename_pattern_var.get() == "title_date"
    assert app.eq_mode_var.get() == "spectrum"
    saved = app.manager.load_settings()
    assert saved["schedule_fetch_days"] == 5
    assert saved["recording_filename_pattern"] == "title_date"
    assert saved["eq_mode"] == "spectrum"


def test_settings_dialog_keeps_open_on_a_bad_number(app, monkeypatch):
    errors = []
    monkeypatch.setattr(messagebox, "showerror", lambda title, message, **k: errors.append(message))
    dialog = app._open_settings_dialog()
    try:
        fields = _settings_widgets(dialog)
        entry = next(w for w in _walk(fields["タイムフリー同時DL"]) if w.winfo_class() == "TEntry")
        entry.delete(0, tk.END)
        entry.insert(0, "11")
        _press(dialog, "保存")
        assert dialog.winfo_exists()
        assert errors == ["「タイムフリー同時DL」は1〜10の範囲で入力してください。"]
        assert "max_concurrent_timefree_downloads" not in app.manager.load_settings()
    finally:
        if dialog.winfo_exists():
            dialog.destroy()


def test_settings_dialog_changes_output_dir_on_save(app, monkeypatch, tmp_path):
    chosen = tmp_path / "新しい保存先"
    monkeypatch.setattr("gui.settings_dialog.filedialog.askdirectory", lambda **k: str(chosen))
    dialog = app._open_settings_dialog()
    _press(dialog, "変更")
    assert app.manager.output_dir != chosen  # 選んだだけでは変わらない
    _press(dialog, "保存")
    assert app.manager.output_dir == chosen and chosen.is_dir()
    assert app.manager.load_settings()["output_dir"] == str(chosen)


def test_cm_dialog_from_settings_returns_to_settings(app):
    dialog = app._open_settings_dialog()
    try:
        _press(dialog, "CMフィンガープリント…")
        cm = next(w for w in dialog.winfo_children()
                  if isinstance(w, tk.Toplevel) and w.title() == "CMフィンガープリント取得")
        assert cm.grab_current() is cm
        _press(cm, "閉じる")
        app.root.update()
        assert not cm.winfo_exists()
        assert dialog.grab_current() is dialog
    finally:
        dialog.destroy()


def test_settings_menu_opens_the_settings_screen(app):
    labels = [app._menus[0].entrycget(i, "label") for i in range(app._menus[0].index("end") + 1)]
    assert "表示" not in labels and "設定" in labels


def _strip_rows(app):
    rows = {}
    for widget in app.active_recordings_frame.grid_slaves():
        info = widget.grid_info()
        rows.setdefault(int(info["row"]), {})[int(info["column"])] = widget
    return rows


def test_strip_puts_each_task_on_its_own_aligned_row(app):
    long_title = "とても長い番組名" * 10
    for i, station in enumerate(("TBS", "QRR")):
        app._register_active_download(f"{station}|2026121510000{i}", station, f"2026121510000{i}", long_title)
    app._update_active_download_progress("QRR|20261215100001", 21, 50)
    rows = _strip_rows(app)
    assert sorted(rows) == [0, 1]
    # どの行も、見出し・局・番組名・進み具合・バー・停止が同じ列に並ぶ
    for row in rows.values():
        assert sorted(row) == [0, 1, 2, 3, 4, 5]
        assert row[5].cget("text") == "■ 停止"
    assert rows[0][1].cget("text") == "QRR"  # 局の名前順
    assert rows[0][2].cget("text").endswith("…") and len(rows[0][2].cget("text")) <= 36
    assert rows[0][3].cget("text").startswith("42%")
    for station, i in (("TBS", 0), ("QRR", 1)):
        app._unregister_active_download(f"{station}|2026121510000{i}")
    assert app.active_strip.winfo_manager() == ""


def test_strip_folds_three_or_more_tasks_into_a_more_button(app):
    keys = [f"{station}|2026121510000{i}" for i, station in enumerate(("TBS", "QRR", "LFR", "INT"))]
    for key in keys:
        station, ft = key.split("|")
        app._register_active_download(key, station, ft, "番組")
    rows = _strip_rows(app)
    assert sorted(rows) == [0, 1]
    more = rows[1][6]
    assert more.cget("text") == "ほか2件 ▼"
    more.invoke()
    rows = _strip_rows(app)
    assert sorted(rows) == [0, 1, 2, 3]
    assert rows[3][6].cget("text") == "閉じる ▲"
    # 開いたまま件数が変わっても開いたまま。2件以下になったら閉じた状態に戻る
    app._unregister_active_download(keys[3])
    assert sorted(_strip_rows(app)) == [0, 1, 2]
    app._unregister_active_download(keys[2])
    rows = _strip_rows(app)
    assert sorted(rows) == [0, 1] and 6 not in rows[1]
    app._register_active_download(keys[2], "LFR", "20261215100002", "番組")
    assert _strip_rows(app)[1][6].cget("text") == "ほか1件 ▼"
    for key in keys[:3]:
        app._unregister_active_download(key)


def test_guide_legend_shows_only_on_the_guide_tab(app):
    app.select_tab("schedule")
    app._schedule_display_mode = "timefree"
    app._update_schedule_legend("timefree")
    assert app.legend_label.cget("text")
    app.select_tab("notice")
    assert app.legend_label.cget("text") == ""
    app.select_tab("schedule")
    assert app.legend_label.cget("text")


def test_start_in_tray_hides_window_and_shows_tray_icon(app, monkeypatch):
    """ログイン時の自動起動（--tray）: ウィンドウを出さずトレイに入れ、トレイから戻せる"""
    shown = []
    monkeypatch.setattr(app, "_show_tray_icon", lambda: shown.append(True))
    monkeypatch.setattr(app, "_hide_tray_icon", lambda: None)
    app.root.deiconify()
    app.start_in_tray()
    assert shown == [True]
    assert app.root.state() == "withdrawn"
    app._restore_window()
    assert app.root.state() == "normal"
    app.root.withdraw()


def _add_reservation_starting_in(app, minutes, title, station="NHK-FM"):
    start = datetime.now().replace(second=0, microsecond=0) + timedelta(minutes=minutes)
    end = start + timedelta(minutes=30)
    return app.manager.add_reservation({
        'station': station, 'date_iso': start.strftime("%Y-%m-%d"),
        'start': start.strftime("%H:%M"), 'end': end.strftime("%H:%M"),
        'title': title, 'repeat': 'once',
    })


def test_quit_warns_about_reservation_starting_soon(app, monkeypatch):
    """2時間以内に始まる予約があれば、終了する前に確かめる（いいえなら終了しない）"""
    _add_reservation_starting_in(app, 30, "もうすぐの番組")
    asked = []
    monkeypatch.setattr(messagebox, "askyesno", lambda title, message, **k: asked.append(message) or False)
    app.quit_app()
    assert len(asked) == 1
    assert "もうすぐの番組" in asked[0] and "録音されません" in asked[0]
    assert app._program_guide_refresh_job is not None


def test_quit_does_not_ask_when_next_reservation_is_far(app, monkeypatch):
    _add_reservation_starting_in(app, 3 * 60, "まだ先の番組")
    asked = []
    monkeypatch.setattr(messagebox, "askyesno", lambda *a, **k: asked.append(a) or False)
    app.quit_app()
    assert asked == []
    assert app._program_guide_refresh_job is None


def test_tray_icon_uses_app_icon_and_marks_recording(app, monkeypatch):
    """トレイにはアプリのアイコンを出し、録音中は右下に赤い丸を重ねる"""
    from gui.theme import TRAY
    from utils.paths import get_icon_path

    assert get_icon_path().is_file()
    red = tuple(int(TRAY["recording"][i:i + 2], 16) for i in (1, 3, 5)) + (255,)
    monkeypatch.setattr(app, "_active_recordings", {})
    idle = app._create_tray_image()
    monkeypatch.setattr(app, "_active_recordings", {"a.aac": {'station': "NHK-FM", 'title': '番組'}})
    recording = app._create_tray_image()
    assert idle.size == recording.size == (64, 64)
    assert idle.getpixel((44, 44)) != red
    assert recording.getpixel((44, 44)) == red
    # 左上はどちらもアプリのアイコンのまま
    assert idle.crop((0, 0, 24, 24)).tobytes() == recording.crop((0, 0, 24, 24)).tobytes()


def test_tray_shows_next_reservation_and_recording_stop_items(app, monkeypatch):
    """トレイのツールチップとメニューに次の予約を出し、録音中ならその停止を出す"""
    assert app._next_reservation_text() == "次の予約はありません"
    _add_reservation_starting_in(app, 90, "R&Bの時間")
    _add_reservation_starting_in(app, 300, "後の番組")
    assert app._next_reservation_text().startswith("次：")
    assert "NHK-FM「R&Bの時間」" in app._tray_title()

    app._active_recordings["a.aac"] = {
        'station': "TBSラジオ", 'title': "録音中の番組", 'start_dt': datetime.now(), 'end_dt': datetime.now(),
    }
    labels = [item.text for item in app._build_tray_menu().items]
    assert labels[0].startswith("次：") and "R&&Bの時間" in labels[0]
    assert "録音を停止：TBSラジオ「録音中の番組」" in labels
    assert labels[-4:] == ["表示する", "録音保存先フォルダを開く", pystray.Menu.SEPARATOR.text, "終了する"]

    stopped = []
    monkeypatch.setattr(app, "_stop_recording_by_id", lambda recording_id: stopped.append(recording_id))
    stop_item = next(i for i in app._build_tray_menu().items if i.text.startswith("録音を停止"))
    stop_item(None)
    app.root.update()
    assert stopped == ["a.aac"]
    app._active_recordings.clear()


def test_tray_title_fits_windows_limit(app):
    _add_reservation_starting_in(app, 60, "とても長い番組名" * 20)
    app._active_recordings.update({f"{i}.aac": {'station': f"局{i}", 'title': ""} for i in range(30)})
    assert len(app._tray_title()) <= 127
    app._active_recordings.clear()


def test_window_size_position_and_tab_survive_restart(app, monkeypatch):
    """ウィンドウの大きさ・位置・最大化・最後のタブを保存し、次の起動で戻す"""
    monkeypatch.setattr("gui.tray._title_bar_visible", lambda x, y, width: True)
    app.select_tab("reservation")
    # monkeypatch.undo() はアプリの差し替え（設定ファイルの場所など）まで戻してしまうので使わない
    with monkeypatch.context() as m:
        m.setattr(app.root, "state", lambda *a: "normal")
        m.setattr(app.root, "wm_geometry", lambda *a: "1200x700+40+30")
        app._save_window_state()
    saved = app.manager.load_settings()
    assert saved['window_geometry'] == "1200x700+40+30" and saved['last_tab'] == "reservation"
    app.manager.save_settings({'window_zoomed': True})

    # テストのrootは隠したままで実際の大きさが変わらないため、指定した値を記録して確かめる
    applied = []
    monkeypatch.setattr(app.root, "geometry", lambda value=None: applied.append(value), raising=False)
    restarted = _restart_app(app)
    assert restarted._current_tab == "reservation"
    assert applied[-1] == "1200x700+40+30"
    # テストのrootは隠したままなので、最大化は最初に表示したときに行う
    assert restarted._pending_zoom is True


def test_off_screen_window_position_is_not_restored(app, monkeypatch):
    monkeypatch.setattr("gui.tray._title_bar_visible", lambda x, y, width: False)
    applied = []
    monkeypatch.setattr(app.root, "geometry", lambda value=None: applied.append(value), raising=False)
    app._restore_window_state({'window_geometry': "1000x650+5000+5000"})
    assert applied == ["1000x650"]


def _import_file(app, monkeypatch, tmp_path, data, answers):
    """data を設定ファイルとして取り込む。確認画面には answers の順に答え、出た文を返す"""
    import json
    from tkinter import filedialog

    src = tmp_path / "import.json"
    src.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(filedialog, "askopenfilename", lambda **k: str(src))
    asked = []

    def askyesno(title, message, **kwargs):
        asked.append(message)
        return answers[len(asked) - 1]
    monkeypatch.setattr(messagebox, "askyesno", askyesno)
    return app._import_settings(), asked


def test_import_skips_broken_items_and_says_so(app, monkeypatch, tmp_path):
    ok, asked = _import_file(app, monkeypatch, tmp_path, {
        'settings': {'schedule_fetch_days': 'x', 'prevent_sleep': False}, 'reservations': ["x"],
    }, [True])
    assert ok and len(asked) == 1
    assert "schedule_fetch_days" in asked[0] and "予約 1件" in asked[0]
    assert app.manager.load_settings()['prevent_sleep'] is False
    assert 'schedule_fetch_days' not in app.manager.load_settings()
    assert app.manager.load_reservations() == []


@pytest.mark.parametrize("accept", [True, False])
def test_import_asks_before_using_a_network_output_dir(app, monkeypatch, tmp_path, accept):
    folder = r"\\server.invalid\share"
    ok, asked = _import_file(app, monkeypatch, tmp_path, {
        'settings': {'output_dir': folder, 'prevent_sleep': False},
    }, [True, accept])
    assert ok and len(asked) == 2 and folder in asked[1]
    settings = app.manager.load_settings()
    assert settings['prevent_sleep'] is False
    assert settings.get('output_dir') == (folder if accept else None)


def _checkbuttons(dialog):
    return [w for w in _walk(dialog) if isinstance(w, ttk.Checkbutton)]


def test_nhk_stations_dialog_adds_stations(app):
    app.manager.station_mapping = {"NHK AM（東京）": "JOAK", "TBSラジオ": "TBS"}

    dialog = app._open_nhk_stations_dialog()
    boxes = _checkbuttons(dialog)
    assert len(boxes) == 16
    assert [str(b.cget("state")) for b in boxes].count("disabled") == 1  # radikoにある東京のAM
    next(b for b in boxes if b.grid_info()["row"] == 8 and b.grid_info()["column"] == 2).invoke()  # 福岡のFM
    _press(dialog, "保存")

    assert app.manager.load_settings()['nhk_live_stations'] == ["NHK FM（福岡）"]
    assert list(app.station_combo.cget("values")) == ["NHK AM（東京）", "TBSラジオ", "NHK FM（福岡）"]


def test_nhk_stations_dialog_cancel_changes_nothing(app):
    dialog = app._open_nhk_stations_dialog()
    _checkbuttons(dialog)[-1].invoke()
    _press(dialog, "キャンセル")

    assert 'nhk_live_stations' not in app.manager.load_settings()


def test_new_freeword_does_not_select_added_nhk_stations(app):
    app.manager.station_mapping = {"TBSラジオ": "TBS"}
    app.manager.save_settings({'nhk_live_stations': ["NHK FM（福岡）"]})

    app._open_freeword_dialog()
    dialog = _latest_toplevel(app)
    try:
        checked = {
            str(b.cget("text")): bool(int(app.root.getvar(str(b.cget("variable")))))
            for b in _checkbuttons(dialog)
        }
        assert checked["TBSラジオ"] is True
        assert checked["NHK FM（福岡）"] is False
    finally:
        dialog.destroy()
