"""最小FFmpegで作ったPyAVに、RecRが使う部品がそろっているかを確かめる。

    python tools/minimal-ffmpeg/check_av.py

足りない部品があれば一覧を出して終了コード1で終わる。
"""
import sys
from pathlib import Path

import av

REQUIRED_CODECS = ["aac", "libmp3lame"]
REQUIRED_FORMATS = ["aac", "adts", "ipod", "mp3", "hls", "mov", "mp4"]

print("PyAV", av.__version__, "/ FFmpeg", av.ffmpeg_version_info)
missing = [c for c in REQUIRED_CODECS if c not in av.codecs_available]
missing += [f"format:{f}" for f in REQUIRED_FORMATS if f not in av.formats_available]
print("codecs:", sorted(av.codecs_available))
print("formats:", sorted(av.formats_available))

libs = Path(av.__file__).resolve().parent.parent / "av.libs"
total = 0
for dll in sorted(libs.glob("*.dll")):
    size = dll.stat().st_size
    total += size
    print(f"{size / 1024 / 1024:8.2f} MB  {dll.name}")
print(f"{total / 1024 / 1024:8.2f} MB  合計（av.libs）")

if missing:
    print("足りない部品:", missing)
    sys.exit(1)
print("OK")
