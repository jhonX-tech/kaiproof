<p align="center"><img src="assets/kaiproof_logo.png" alt="KaiProof" width="112"></p>

<h1 align="center">KaiProof v0.2.1</h1>

[Español](README.md) · [English](README.en.md) · [日本語](README.ja.md)

**Edit text in an image and see exactly which pixels changed.**

[**Download for Windows x64**](https://github.com/jhonX-tech/kaiproof/releases/download/v0.2.1/KaiProof-v0.2.1-windows-x64.zip) · [SHA-256](https://github.com/jhonX-tech/kaiproof/releases/download/v0.2.1/KaiProof-v0.2.1-windows-x64.zip.sha256) · [Release v0.2.1](https://github.com/jhonX-tech/kaiproof/releases/tag/v0.2.1)

[![Download the 40-second demo (MP4)](docs/media/audit-en.png)](https://raw.githubusercontent.com/jhonX-tech/kaiproof/main/docs/media/KaiProof-40s-en.mp4)

[**↓ Download the 40-second demo (MP4)**](https://raw.githubusercontent.com/jhonX-tech/kaiproof/main/docs/media/KaiProof-40s-en.mp4) · Spanish audio with English subtitles · [SRT](docs/subtitles/KaiProof-en.srt)

## Change a price while keeping the original intact

### 1. Select the price

Open the design, choose **Edit text**, draw a box around **$15** and click **Scan box**. Text recognition runs locally.

![Select the price](docs/media/scan-en.png)

### 2. Edit the copy

Enter **$20** in **Live text**. KaiProof estimates the font, color and stroke weight. Fine-tune them before clicking **Apply & audit copy**.

![Edit the copy](docs/media/edit-en.png)

### 3. Check the result

Compare the original, the copy and the difference map. Green marks changes inside the allowed area, red marks changes outside it and yellow shows differences within tolerance. You can also overlay the images or blink between them.

## Get started

Extract the entire ZIP on 64-bit Windows 10 or 11 and open `KaiProof/KaiProof.exe`. Keep the executable with its supporting folders. Use the top toolbar to switch languages and themes.

## Formats and limitations

Open PNG, JPEG, PDF, PSD and PDF-compatible AI files. PDF, PSD and AI exports are flattened raster images. Layers and editable text are lost on export.

Visual comparison and OCR run offline. Optional Google Fonts searches and installations require internet access. Save a `.kaiproof` project or export an HTML report with the difference map.

v0.2.1 fixes OCR button labels in EN/JA and lowers peak memory with strip-based processing; a few internal messages remain in Spanish. See [CHANGELOG.md](CHANGELOG.md) for details.

## Run from source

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

[Technical reference (Spanish)](docs/REFERENCIA.md) · [Test cases (Spanish)](docs/CASOS_P01-P20.md)

---

**jhonX-tech** · Project license [Apache-2.0](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.txt) (PyMuPDF AGPL-3.0)
