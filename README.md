# RecR - Radiko Recording Application

RecR は radiko.jp のラジオ放送を Windows で録音するデスクトップアプリです。番組表から選ぶだけで、録音・予約・タイムフリー取得ができます。tkinter 製の GUI アプリです。

## 機能

- **ライブ再生**：radiko の全局に対応（エリアは自動判定）。グラフィックイコライザー表示（VUメーター／スペクトラム）付き
- **番組表**：ラテ欄風のグリッド表示（最大13日分、番組サムネイル付き）。局を横断して番組名・概要・出演者からキーワード検索
- **録音**：番組表のダブルクリックで、放送中の番組はその場で録音、これからの番組は予約、放送が終わった番組はタイムフリーで取得
- **予約録音**：1回のみ／毎週繰り返し。複数局の同時録音、有効/無効の切り替え、前後マージンの設定に対応
- **フリーワード録音**：キーワードに一致する番組を、番組表を取得するたびに探して自動で予約。再放送や、曜日・時間帯で対象外の番組は除ける
- **タイムフリー**：過去7日間の番組をダウンロード（同時ダウンロード数を設定可能）
- **NHK聴き逃し**：NHK は radiko のタイムフリーがないため、らじる★らじるの聴き逃し配信から取得。配信中の番組を一覧から選んでまとめて保存もできる
- **NHKの地域局**：札幌・仙台・東京・名古屋・大阪・広島・松山・福岡のAM・FMを局一覧に追加して、番組表・再生・録音・予約ができる（radiko にない局は、らじる★らじるの配信を使う）
- **取り逃しの自動リカバリー**：失敗した予約や、PCが止まっていて録音できなかった予約を、放送後にタイムフリー・聴き逃し配信から自動で取り直す
- **CMチャプター**：録音の中のCMの位置にチャプターを付ける（音声は削らない）。BookPlayer などで、CMを飛ばしながら聞ける
- **録音形式**：AAC／M4A（再エンコードなし）または MP3（ビットレート選択可）
- **常駐とスリープ対策**：ウィンドウを閉じてもシステムトレイに常駐。予約待機中・録音中はPCの自動スリープを抑止
- **エリアの変化に追従**：PCの持ち出しや VPN・テザリングで接続元のエリアが変わると、局一覧と番組表を自動で切り替え
- **設定のエクスポート／インポート**：設定・予約・フリーワードをまとめてバックアップ

## ダウンロード（実行ファイル）

[Releases](https://github.com/recr848-ui/RecR/releases/latest) の Assets から `RecR-vX.XX.zip` をダウンロードし、好きなフォルダに解凍して `RecR.exe` を起動してください。Python のインストールは不要です。

- 初めて起動すると「Windows によって PC が保護されました」と表示されることがあります（署名のないアプリのため）。「詳細情報」→「実行」で起動できます
- 新しい版に上げるときは、古い `RecR.exe` を入れ替えるだけで設定・予約・フリーワードは引き継がれます
- リリースノートに SHA256 を載せています。ダウンロードしたファイルが壊れていないか確かめるときは、PowerShell で `Get-FileHash RecR-vX.XX.zip` を実行して見比べてください

## 必要な環境（ソースから動かす場合）

- Python 3.10 以上（開発は 3.14 で確認）
- Windows 10 以降
- インターネット接続（radiko ストリーミング用）

## インストール（ソースから動かす場合）

1. このリポジトリをクローンまたはダウンロード
2. プロジェクトディレクトリに移動
3. 依存ライブラリをインストール:

```bash
pip install -r requirements.txt
```

## 使い方

1. アプリケーションを実行:

```bash
python src/main.py
```

2. 上部バーで局を選び、「● 録音」で手動録音（録音時間と形式は横の「▼」で変更）、または
3. 「番組表」タブで番組を確認・検索し、ダブルクリックで録音／予約／タイムフリー取得
4. 「予約」タブで登録済みの予約を一覧・編集・有効化/無効化・削除
5. 「キーワード」タブでキーワードを登録すると、一致する番組を自動で予約

録音ファイルは既定で `%USERPROFILE%\Music\RecR\` に保存されます（メニュー「設定」→「設定...」の「録音保存先」で変更可能）。

詳しい操作方法は [操作マニュアル](docs/MANUAL.md) を参照してください。

## プロジェクト構成

```
RecR/
├── src/
│   └── main.py                 # 起動処理とメインウィンドウ（RecRApp。gui/ の各機能を束ねる）
├── gui/                        # GUIの機能別モジュール（タブ・メニュー・予約実行・トレイなど）
│   ├── schedule_tab.py         #   例: 「番組表」タブ
│   ├── reservation_runner.py   #   例: 予約録音の定期チェック・開始・再開
│   └── ...
├── utils/
│   ├── radiko_manager/         # radiko 関連（RadikoManager。機能別のモジュールを束ねる）
│   │   ├── stream.py           #   ライブ・タイムフリーのストリーム取得
│   │   ├── recording.py        #   録音・タイムフリーダウンロード
│   │   ├── schedule.py         #   番組表の取得
│   │   ├── storage.py          #   設定・予約・フリーワードの保存
│   │   ├── nhk.py              #   NHKの地域局（らじる★らじるのライブ配信）
│   │   └── ...
│   ├── radiru_manager.py       # NHK聴き逃し（らじる★らじる）
│   ├── nhk_live.py             # NHKの地域局の一覧・配信URL・番組表
│   ├── aes_cbc.py              # 配信の復号（Windows 標準の暗号機能を使う）
│   ├── cm_fingerprint.py       # CM判定用フィンガープリント（音声の指紋）の取得
│   ├── cm_detect.py            # 録音のCMの位置を見つけてチャプターを付ける
│   └── reservation_logic.py    # 予約の状態判定ロジック（タイムフリーリカバリー要否など）
├── tests/                      # pytest によるユニットテスト
├── config/
│   ├── settings.json           # アプリ設定（テーマ、既定局など）
│   ├── reservations.json       # 予約録音データ
│   ├── schedule_cache.json     # 番組表キャッシュ
│   ├── images/                 # 番組表サムネイル画像のキャッシュ
│   ├── fingerprints/           # CM判定用の指紋データ
│   └── logs/                   # ログ（recr.log、fingerprint.log など）
├── RecR.spec                   # PyInstaller ビルド定義
├── requirements.txt            # Python 依存ライブラリ
├── requirements-dev.txt        # 開発用依存ライブラリ（pytest など）
└── README.md                   # このファイル
```

## 依存ライブラリ

- **requests**: HTTP リクエスト（radiko API・番組表取得）
- **av**: 音声ストリームの取得・デコード・エンコード（AAC/MP3）。RecRが使う音声機能だけの FFmpeg で作り直したものを `tools/minimal-ffmpeg/wheels/` に置いて使っています（公式版よりFFmpeg部分が約65MB→約6MB。作り方は [tools/minimal-ffmpeg/README.md](tools/minimal-ffmpeg/README.md)）
- **sounddevice**: ライブ再生・音声デバイス出力
- **numpy**: 音声データ処理、イコライザー表示、CMの判定
- **Pillow**: 番組表サムネイル画像の表示
- **mutagen**: 録音ファイルのタグ（局名・番組名など）の読み書き
- **pystray**: システムトレイへの常駐

## 開発環境セットアップ

```bash
# 仮想環境作成
python -m venv venv

# 仮想環境を有効化
venv\Scripts\activate

# 依存ライブラリをインストール
pip install -r requirements.txt

# アプリケーションを実行
python src/main.py
```

テストを実行する場合:

```bash
pip install -r requirements-dev.txt
pytest
```

## 実行ファイルのビルド

PyInstaller (`RecR.spec`) を使って単体の Windows 実行ファイルを作成できます。

```bash
venv/Scripts/python.exe -m PyInstaller RecR.spec --noconfirm
```

生成された `dist/RecR.exe`（1ファイル）を Python 環境なしで実行できます。

## ライセンス

RecR のソースコードは MIT License です。詳細は [LICENSE](LICENSE) を参照してください。

配布している `RecR.exe` には、GPL 2.0 以降の [mutagen](https://github.com/quodlibet/mutagen)（録音ファイルのタグ・チャプターの読み書き）を組み込んでいます。
そのため、`RecR.exe` 全体としては GNU General Public License バージョン2以降の条件で配布します。ソースコードはこのリポジトリで公開しています。

`RecR.exe` には、ほかに次のものを LGPL のもとで組み込んでいます。

- [pystray](https://github.com/moses-palmer/pystray) 0.19.5（LGPL 3.0。タスクトレイのアイコン）
- [FFmpeg](https://ffmpeg.org/) 8.1.2（LGPL 2.1 以降。GPL の部品は含みません）、[LAME](https://lame.sourceforge.io/)（LGPL 2.0 以降）、[mpg123](https://www.mpg123.de/)（LGPL 2.1）
  - いずれも DLL のまま `RecR.exe` に入れてあり、起動時に一時フォルダへ展開して読み込みます。差し替える場合は、[実行ファイルのビルド](#実行ファイルのビルド) の手順で作り直してください
  - FFmpeg のソースと、RecR用のビルド設定は [tools/minimal-ffmpeg/](tools/minimal-ffmpeg/) にあります

このほかの組み込んでいるもの（Python、NumPy、Pillow、PyAV、sounddevice・PortAudio、requests など）と、すべてのライセンスの本文は [THIRD-PARTY-NOTICES.txt](THIRD-PARTY-NOTICES.txt) にまとめています。配布している zip にも、`LICENSE.txt` と一緒に入れています。
`THIRD-PARTY-NOTICES.txt` は `venv/Scripts/python.exe tools/make_third_party_notices.py` で作り直せます（依存ライブラリを足したり版を上げたりしたとき）。

## 免責事項

本ソフトウェアは radiko.jp と NHK らじる★らじるの放送を個人の私的利用の範囲で録音するためのツールです。利用にあたっては radiko と NHK の利用規約を遵守してください。録音した音源の再配布・公衆送信・商用利用は行わないでください。本ソフトウェアの利用によって生じたいかなる損害についても、作者は責任を負いません。

RecR は radiko・NHK とは関係のない非公式のソフトウェアです。らじる★らじるの配信と番組表は、外部のアプリ向けに公開された仕組みではないため、予告なく使えなくなることがあります。

## 注記

現在の版は Ver1.38 です。変更点は [お知らせ（NOTICE.md）](NOTICE.md) を参照してください。
