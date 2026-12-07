#!/usr/bin/env bash
# RecRが使う音声機能だけを有効にしたFFmpeg（共有DLL）をビルドする。
# MSYS2 MINGW64 シェルで実行する（GitHub Actions の minimal-ffmpeg ワークフローから呼ばれる）。
#
#   tools/minimal-ffmpeg/build-ffmpeg.sh <インストール先>
#
# PyAV 18.1.0 は FFmpeg 8.1 系に合わせて作られているため、バージョンはそれに揃える。
set -euo pipefail

FFMPEG_VERSION=8.1.2
FFMPEG_SHA256=464beb5e7bf0c311e68b45ae2f04e9cc2af88851abb4082231742a74d97b524c

prefix=$(cygpath -u "$1")
work=$(mktemp -d)
cd "$work"

curl -fsSLO "https://ffmpeg.org/releases/ffmpeg-${FFMPEG_VERSION}.tar.xz"
echo "${FFMPEG_SHA256}  ffmpeg-${FFMPEG_VERSION}.tar.xz" | sha256sum -c -
tar xJf "ffmpeg-${FFMPEG_VERSION}.tar.xz"
cd "ffmpeg-${FFMPEG_VERSION}"

# RecRで使っているもの（utils/ 以下の av.open / AudioResampler / add_stream の呼び出し元）:
#   - radiko: ADTS AAC セグメントのデコード（再生・レベル表示・CM指紋）
#   - 保存: .aac（ADTSそのまま）/ .m4a（ipod へストリームコピー＋チャプター）/ .mp3（libmp3lame）
#   - らじる聴き逃し: https の HLS（m3u8）を開いてストリームコピー
#   - AudioResampler は内部で abuffer → aresample → aformat → abuffersink のフィルターを組む
# 映像コーデック・デバイス・ハードウェアアクセラレーションはすべて外す。
# avdevice / avfilter / swscale は PyAV が必ずリンクするのでライブラリ自体は残す（中身は空に近い）。
./configure \
  --prefix="$prefix" \
  --enable-shared --disable-static \
  --disable-programs --disable-doc --disable-debug \
  --disable-autodetect --enable-w32threads --enable-schannel \
  --disable-everything \
  --enable-libmp3lame \
  --enable-decoder=aac,aac_latm,mp3,mp3float,pcm_s16le \
  --enable-encoder=aac,libmp3lame \
  --enable-parser=aac,aac_latm,mpegaudio \
  --enable-demuxer=aac,mov,mp3,hls,mpegts,wav \
  --enable-muxer=adts,ipod,mp4,mov,mp3 \
  --enable-protocol=file,pipe,http,https,tcp,tls,crypto,hls \
  --enable-bsf=aac_adtstoasc \
  --enable-filter=abuffer,abuffersink,aformat,aresample,anull

make -j"$(nproc)"
make install

# MSVC でリンクするための .lib は bin に入るので lib に移す（PyAV は LIB 環境変数で探す）
mv "$prefix"/bin/*.lib "$prefix"/lib/
strip -s "$prefix"/bin/*.dll

echo "--- built DLLs ---"
ls -l "$prefix"/bin/*.dll
