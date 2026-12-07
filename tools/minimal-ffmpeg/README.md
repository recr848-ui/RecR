# 最小FFmpeg版 PyAV

RecR は PyAV（`av`）経由で FFmpeg を使います。公式の PyAV には映像コーデックなどを含む FFmpeg 一式（約65MB、GPL）が入っていますが、RecR が使うのは音声の一部だけです。そこで、使う部品だけを有効にした FFmpeg で PyAV を作り直し、`wheels/` に置いています（FFmpeg 部分は約6MB、LGPL）。

`requirements.txt` はこの wheel を指しています。

## 有効にしている部品

[build-ffmpeg.sh](build-ffmpeg.sh) の `./configure` を見てください。要点は次のとおりです。

- radiko: ADTS AAC のデコード（再生・レベル表示・CM指紋）
- 保存: `.aac`（ADTS）/ `.m4a`（ipod、チャプター付き）/ `.mp3`（libmp3lame）
- らじる聴き逃し: HTTPS の HLS（AES-128）
- `av.AudioResampler` が内部で使うフィルター（abuffer・aresample・aformat・abuffersink）

新しく FFmpeg の機能（別のコーデックや形式）を使うコードを書いたら、ここに足して作り直してください。足りないと `av.open` や `add_stream` が「見つからない」というエラーになります。

## 作り直し方

GitHub Actions の `minimal-ffmpeg` ワークフローで作ります（このPCにビルド環境は要りません）。

1. PyAV や FFmpeg の版を上げるときは、[build-ffmpeg.sh](build-ffmpeg.sh) の `FFMPEG_VERSION`・`FFMPEG_SHA256` と、[ワークフロー](../../.github/workflows/minimal-ffmpeg.yml) の `PYAV_VERSION` を合わせて変える（PyAV が対応している FFmpeg の版は、PyAV の `scripts/ffmpeg-*.json` で分かる）
2. GitHub の Actions から `minimal-ffmpeg` を実行する（`gh workflow run minimal-ffmpeg.yml --ref <ブランチ>`）。FFmpeg と PyAV のビルド、部品の確認（[check_av.py](check_av.py)）、RecR のテストまで行う
3. 成功したら、アーティファクト `av-minimal-ffmpeg` の `wheelhouse/*.whl` を `wheels/` に置き換え、`requirements.txt` のファイル名を合わせる
4. venv に入れ直して（`venv/Scripts/python.exe -m pip install --force-reinstall --no-deps <wheel>`）、`check_av.py` とテスト、実際の録音・再生・らじる取得を確かめる

Python の版を上げたとき（例: 3.15）も、その版用の wheel を作り直す必要があります（ワークフローの `python-version`）。
