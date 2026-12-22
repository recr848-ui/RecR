"""録音ファイルのタグから一覧の表示を読み取る"""

from gui.recording_info import read_recording_info


def test_m4a_subtitle_written_by_recr_is_read_back(tmp_path):
    from mutagen.mp4 import MP4
    from tests.test_cm_detect import _make_m4a
    from utils.radiko_manager import RadikoManager

    path = tmp_path / "NHK FM_20261211_180000.m4a"
    _make_m4a(path, seconds=1)
    tags = MP4(path)
    tags["\xa9alb"] = ["NHK FM"]
    tags.save()
    RadikoManager._write_mp4_subtitle(path, "マイ・フェイバリット・アルバム")
    info = read_recording_info(path)
    assert info["station"] == "NHK FM"
    assert info["title"] == "マイ・フェイバリット・アルバム"
    assert info["datetime"].strftime("%Y%m%d%H%M") == "202612111800"


def test_unreadable_file_falls_back_to_name_and_mtime(tmp_path):
    path = tmp_path / "broken.m4a"
    path.write_bytes(b"not an mp4")
    info = read_recording_info(path)
    assert info["title"] == "broken.m4a" and info["station"] == "" and not info["tagged"]


def test_untagged_file_uses_the_date_in_its_name(tmp_path):
    path = tmp_path / "interfm_20261213_200000.mp3"
    path.write_bytes(b"\0" * 1024)
    info = read_recording_info(path)
    assert info["datetime"].strftime("%Y%m%d%H%M") == "202612132000" and info["has_time"]
    assert info["title"] == "interfm_20261213_200000.mp3"
