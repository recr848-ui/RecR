import pytest

from utils.radiko_manager import RadikoManager
from utils.settings_import import SETTING_CHECKS, clean_import, is_network_path


def _reservation(**overrides):
    return {
        'id': 'r1', 'station': 'TBS', 'repeat': 'once', 'date_iso': '2026-12-24',
        'start': '09:00', 'end': '10:00', 'title': '番組', 'enabled': True, 'last_run_date': None,
        **overrides,
    }


def _freeword(**overrides):
    return {
        'id': 'f1', 'keyword': 'ジャズ', 'stations': ['TBS'], 'enabled': True,
        'exclude_rerun': True, 'weekdays': None, 'time_from': '', 'time_to': '', **overrides,
    }


def test_valid_export_is_kept_as_is():
    weekly = _reservation(id='r2', repeat='weekly', weekday=3,
                          auto_recovery={'occurrence': '2026-12-24', 'attempts': 1})
    data = {
        'settings': {'recording_format': 'm4a', 'recording_margin_before_seconds': 15, 'output_dir': r'D:\録音'},
        'reservations': [_reservation(), weekly],
        'freeword_keywords': [_freeword(), _freeword(id='f2', weekdays=[0, 6], time_from='22:00', time_to='24:00')],
    }
    result = clean_import(data)
    assert result['settings'] == data['settings']
    assert result['reservations'] == data['reservations']
    assert result['freewords'] == data['freeword_keywords']
    assert result['skipped'] == []


def test_shared_margin_of_old_export_becomes_both_sides():
    settings = clean_import({'settings': {'recording_margin_seconds': 45}})['settings']
    assert settings['recording_margin_before_seconds'] == 45
    assert settings['recording_margin_after_seconds'] == 45


def test_flat_old_format_leaves_reservations_alone():
    result = clean_import({'mp3_bitrate': 256, 'theme': 'dark'})
    assert result['settings'] == {'mp3_bitrate': '256'}
    assert result['reservations'] is None and result['freewords'] is None


@pytest.mark.parametrize("bad", [
    [], "abc", {'settings': [1]}, {'reservations': {'a': 1}}, {'freeword_keywords': "x"},
])
def test_wrong_structure_is_rejected(bad):
    with pytest.raises(ValueError):
        clean_import(bad)


@pytest.mark.parametrize("bad", [
    "x", None, _reservation(start=5), _reservation(end='25:00'), _reservation(station=''),
    _reservation(repeat='weekly'), _reservation(repeat='weekly', weekday=7),
    _reservation(date_iso='2026/12/24'), _reservation(auto_recovery=[1]), _reservation(title=1),
])
def test_broken_reservation_is_skipped_and_the_rest_still_runs(manager, bad):
    result = clean_import({'reservations': [bad, _reservation()]})
    assert result['reservations'] == [_reservation()]
    assert result['skipped'] == ["予約 1件"]
    manager.replace_reservations(result['reservations'])
    manager.get_due_reservations()


@pytest.mark.parametrize("bad", [
    1, _freeword(keyword=''), _freeword(stations='TBS'), _freeword(stations=[1]),
    _freeword(weekdays=[7]), _freeword(time_from=5),
])
def test_broken_freeword_is_skipped(bad):
    result = clean_import({'freeword_keywords': [bad, _freeword()]})
    assert result['freewords'] == [_freeword()]
    assert result['skipped'] == ["フリーワード 1件"]


@pytest.mark.parametrize("key,value", [
    ('schedule_fetch_days', '10'), ('schedule_fetch_days', 1000), ('schedule_fetch_days', True),
    ('full_schedule_refresh_time', 'x'), ('schedule_font_size', 'huge'), ('output_dir', 'relative'),
    ('output_dir', 'C:\\a\0b'), ('last_radiru_index_fetch', '2026-12-24T00:00:00+09:00'),
    ('launch_at_login', 'yes'), ('eq_mode', ['peak']),
])
def test_bad_setting_is_skipped(key, value):
    result = clean_import({'settings': {key: value, 'prevent_sleep': False}})
    assert result['settings'] == {'prevent_sleep': False}
    assert result['skipped'] == [f"設定「{key}」"]


def test_missing_or_duplicate_ids_are_replaced():
    no_id = _reservation()
    del no_id['id']
    result = clean_import({'reservations': [_reservation(), _reservation(), no_id]})
    ids = [r['id'] for r in result['reservations']]
    assert ids[0] == 'r1' and len(set(ids)) == 3 and all(ids)


def test_choices_match_the_ones_the_app_offers():
    for fmt in RadikoManager.RECORDING_FORMATS:
        assert SETTING_CHECKS['recording_format'](fmt)
    for pattern in RadikoManager.RECORDING_FILENAME_PATTERNS:
        assert SETTING_CHECKS['recording_filename_pattern'](pattern)
    for bitrate in RadikoManager.MP3_BITRATE_CHOICES:
        assert SETTING_CHECKS['mp3_bitrate'](str(bitrate))


@pytest.mark.parametrize("path,expected", [
    (r'\\server\share', True), ('//server/share', True), (r'\\?\UNC\server\share', True),
    (r'\/server\share', True), (r'C:\Users\a\Music', False), ('D:/録音', False),
])
def test_is_network_path(path, expected):
    assert is_network_path(path) is expected


def test_nhk_live_stations_are_imported_only_when_known():
    ok = clean_import({"settings": {"nhk_live_stations": ["NHK FM（福岡）"]}})
    bad = clean_import({"settings": {"nhk_live_stations": ["NHK FM（福岡）", "不明な局"]}})

    assert ok['settings'] == {"nhk_live_stations": ["NHK FM（福岡）"]}
    assert bad['settings'] == {} and bad['skipped'] == ["設定「nhk_live_stations」"]
