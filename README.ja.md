<p align="center"><img src="assets/kaiproof_logo.png" alt="KaiProof" width="112"></p>

<h1 align="center">KaiProof v0.2.1</h1>

[Español](README.md) · [English](README.en.md) · [日本語](README.ja.md)

**画像内の文字を編集し、変更箇所をピクセル単位で確認できます。**

[**Windows x64 版をダウンロード**](https://github.com/jhonX-tech/kaiproof/releases/download/v0.2.1/KaiProof-v0.2.1-windows-x64.zip) · [SHA-256](https://github.com/jhonX-tech/kaiproof/releases/download/v0.2.1/KaiProof-v0.2.1-windows-x64.zip.sha256) · [Release v0.2.1](https://github.com/jhonX-tech/kaiproof/releases/tag/v0.2.1)

[![40 秒のデモをダウンロード（MP4）](docs/media/audit-ja.png)](https://raw.githubusercontent.com/jhonX-tech/kaiproof/main/docs/media/KaiProof-40s-ja.mp4)

[**↓ 40 秒のデモをダウンロード（MP4）**](https://raw.githubusercontent.com/jhonX-tech/kaiproof/main/docs/media/KaiProof-40s-ja.mp4) · スペイン語音声・日本語字幕 · [SRT](docs/subtitles/KaiProof-ja.srt)

## 元の画像を残したまま価格を変更する

### 1. 価格を選択

画像を開き、**「文字編集」** を選びます。**$15** の部分だけを枠で囲み、**「枠内スキャン」** をクリックします。文字認識はパソコン上で行われます。

![価格を選択](docs/media/scan-ja.png)

### 2. コピーを編集

「テキスト」に **$20** と入力します。元のフォント、色、線の太さに近づくように自動調整されます。必要に応じて微調整し、**「適用して差分監査」** をクリックします。

![コピーを編集](docs/media/edit-ja.png)

### 3. 変更箇所を確認

元の画像、編集後の画像、差分マップを見比べます。変更を許可した範囲内の差分は緑、範囲外は赤、許容値以内の差分は黄色で表示されます。重ね合わせや点滅表示も使えます。

## 使い始めるには

64 ビット版の Windows 10 または 11 で ZIP ファイルをすべて展開し、`KaiProof/KaiProof.exe` を起動します。実行ファイルと付属フォルダーは同じ場所に置いてください。上部のツールバーで言語とテーマを切り替えられます。

## 対応形式と制限事項

PNG、JPEG、PDF、PSD、PDF 互換の AI ファイルを開けます。PDF、PSD、AI への書き出しでは、画像は 1 枚に統合され、レイヤーや編集可能なテキストは保持されません。

画像の比較と文字認識はオフラインで動作します。Google Fonts の検索とインストールにはインターネット接続が必要です。作業内容は `.kaiproof` 形式で保存でき、差分マップ付きの HTML レポートも出力できます。

v0.2.1 では英語・日本語の OCR ボタン表示を修正し、帯状処理によりメモリピークを低減しました。一部の内部メッセージはスペイン語で表示されます。詳細は [CHANGELOG.md](CHANGELOG.md) を参照してください。

## ソースコードから実行

Windows x64 · Python 3.12

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe main.py
```

### pytest & PyInstaller

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\pyinstaller.exe --noconfirm kaiproof.spec
```

[技術資料（スペイン語）](docs/REFERENCIA.md) · [テスト項目（スペイン語）](docs/CASOS_P01-P20.md)

---

**jhonX-tech** · ライセンス [Apache-2.0](LICENSE) · [サードパーティーに関する通知](THIRD_PARTY_NOTICES.txt) (PyMuPDF AGPL-3.0)
