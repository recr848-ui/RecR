"""RecR.exe に組み込んでいるソフトウェアのライセンスをまとめた THIRD-PARTY-NOTICES.txt を作る

リポジトリの直下で、ビルドに使う venv の Python から実行する:

    venv/Scripts/python.exe tools/make_third_party_notices.py

Python パッケージのライセンス文書は、インストール済みのパッケージ（dist-info）から読む。
Python 本体のものは、その Python に付いている LICENSE.txt を読む。
DLL として入っている FFmpeg・LAME・mpg123・PortAudio・winpthreads のものは licenses/ に置いてある。
依存ライブラリを足したり版を上げたりしたら、作り直してコミットする。
"""

import importlib.metadata as metadata
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LICENSES = ROOT / "licenses"
OUTPUT = ROOT / "THIRD-PARTY-NOTICES.txt"

# (パッケージ名, ライセンス, 使いみち)。PyInstaller が exe に入れるもの（build/RecR/PYZ-00.toc）
PACKAGES = [
    ("mutagen", "GPL-2.0-or-later", "録音ファイルのタグ・チャプターの読み書き"),
    ("pystray", "LGPL-3.0-only", "タスクトレイのアイコン"),
    ("av", "BSD-3-Clause", "PyAV: FFmpeg を Python から使う"),
    ("numpy", "BSD-3-Clause ほか", "CMフィンガープリント・メーターの計算（OpenBLAS を含む）"),
    ("pillow", "MIT-CMU", "トレイアイコンの画像"),
    ("sounddevice", "MIT", "音声の再生"),
    ("cffi", "MIT-0", "sounddevice が使う"),
    ("requests", "Apache-2.0", "通信"),
    ("urllib3", "MIT", "requests が使う"),
    ("certifi", "MPL-2.0", "requests が使う証明書"),
    ("idna", "BSD-3-Clause", "requests が使う"),
    ("charset-normalizer", "MIT", "requests が使う"),
    ("six", "MIT", "pystray が使う"),
    ("psutil", "BSD-3-Clause", "PyInstaller が組み込む"),
    ("packaging", "Apache-2.0 OR BSD-2-Clause", "PyInstaller が組み込む"),
    ("setuptools", "MIT", "PyInstaller が組み込む"),
    ("pyinstaller", "GPL-2.0-or-later（ブートローダーは例外条項付き）", "exe の起動部分"),
]

# (名前, ライセンス, 説明, licenses/ のファイル)
DLLS = [
    ("FFmpeg 8.1.2", "LGPL-2.1-or-later",
     "avcodec・avformat・avutil・avfilter・avdevice・swresample・swscale の DLL。"
     "RecR用の設定で作り直したもの（GPL の部品は含まない）。ソースは https://ffmpeg.org/releases/ffmpeg-8.1.2.tar.xz 、"
     "ビルド設定は https://github.com/recr848-ui/RecR/tree/master/tools/minimal-ffmpeg",
     "LGPL-2.1.txt"),
    ("LAME (libmp3lame)", "LGPL-2.0-or-later",
     "MP3 で保存するときに使う DLL。MSYS2 の mingw-w64-x86_64-lame パッケージのもの（https://lame.sourceforge.io/）",
     "LGPL-2.0.txt"),
    ("mpg123 (libmpg123)", "LGPL-2.1",
     "LAME が使う DLL。MSYS2 の mingw-w64-x86_64-mpg123 パッケージのもの（https://www.mpg123.de/）",
     "LGPL-2.1.txt"),
    ("winpthreads (libwinpthread)", "MIT ほか",
     "FFmpeg が使う DLL。MSYS2 の mingw-w64-x86_64-libwinpthread パッケージのもの",
     "winpthreads-COPYING.txt"),
    ("PortAudio", "MIT",
     "sounddevice が使う DLL。http://www.portaudio.com/",
     "PortAudio-LICENSE.txt"),
]

RULE = "=" * 78


def package_license_texts(name):
    dist = metadata.distribution(name)
    texts = []
    for file in dist.files or []:
        path = str(file).replace("\\", "/")
        if ".dist-info/" not in path:
            continue
        leaf = path.rsplit("/", 1)[-1].upper()
        if not leaf.startswith(("LICEN", "COPYING", "NOTICE")):
            continue
        texts.append((path.split(".dist-info/", 1)[1], Path(dist.locate_file(file)).read_text(encoding="utf-8")))
    if not texts:
        raise SystemExit(f"{name} のライセンス文書が見つかりません")
    return dist.version, texts


def main():
    out = []
    out.append("RecR.exe に組み込んでいるソフトウェアとライセンス")
    out.append(RULE)
    out.append("")
    out.append("RecR のソースコードは MIT License です（LICENSE.txt）。")
    out.append("RecR.exe は GPL-2.0-or-later の mutagen を組み込んでいるため、RecR.exe 全体としては")
    out.append("GNU General Public License バージョン2以降の条件で配布します。")
    out.append("ソースコードは https://github.com/recr848-ui/RecR で公開しています。")
    out.append("")
    out.append("LGPL の DLL は、RecR.exe の起動時に一時フォルダへ展開して読み込んでいます。")
    out.append("差し替える場合は、ソースからビルドし直してください（手順はリポジトリの README.md）。")
    out.append("")
    out.append("一覧")
    out.append("-" * 4)
    out.append(f"- Python {sys.version.split()[0]}（PSF-2.0。Tcl/Tk・OpenSSL・libffi・zlib など同梱の部品を含む）")
    versions = {}
    for name, license_name, purpose in PACKAGES:
        versions[name] = metadata.version(name)
        out.append(f"- {name} {versions[name]}（{license_name}）: {purpose}")
    for name, license_name, purpose, _ in DLLS:
        out.append(f"- {name}（{license_name}）: {purpose}")
    out.append("")

    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    out += [RULE, f"Python {sys.version.split()[0]}", RULE, "", python_license.read_text(encoding="utf-8"), ""]
    for name, _, _ in PACKAGES:
        version, texts = package_license_texts(name)
        for leaf, text in texts:
            out += [RULE, f"{name} {version} — {leaf}", RULE, "", text.rstrip(), ""]
    for name, _, _, file_name in DLLS:
        out += [RULE, f"{name} — {file_name}", RULE, "",
                (LICENSES / file_name).read_text(encoding="utf-8").rstrip(), ""]

    OUTPUT.write_text("\n".join(out) + "\n", encoding="utf-8", newline="\r\n")
    print(f"{OUTPUT.name} を作りました（{OUTPUT.stat().st_size // 1024} KB）")


if __name__ == "__main__":
    main()
