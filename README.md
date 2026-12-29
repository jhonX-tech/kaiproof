<p align="center"><img src="assets/kaiproof_logo.png" alt="KaiProof" width="112"></p>

<h1 align="center">KaiProof v0.2.1</h1>

[Español](README.md) · [English](README.en.md) · [日本語](README.ja.md)

**Edita texto en una imagen y comprueba qué píxeles cambiaron.**

[**Descargar para Windows x64**](https://github.com/jhonX-tech/kaiproof/releases/download/v0.2.1/KaiProof-v0.2.1-windows-x64.zip) · [SHA-256](https://github.com/jhonX-tech/kaiproof/releases/download/v0.2.1/KaiProof-v0.2.1-windows-x64.zip.sha256) · [Release v0.2.1](https://github.com/jhonX-tech/kaiproof/releases/tag/v0.2.1)

[![Descargar demo de 40 s (MP4)](docs/media/audit-es.png)](https://raw.githubusercontent.com/jhonX-tech/kaiproof/main/docs/media/KaiProof-40s.mp4)

[**↓ Descargar demo de 40 s (MP4)**](https://raw.githubusercontent.com/jhonX-tech/kaiproof/main/docs/media/KaiProof-40s.mp4) · Voz en español · [SRT](docs/subtitles/KaiProof-es.srt)

## Cómo cambiar un precio sin tocar el original

### 1. Selecciona el precio

Abre el diseño, pulsa **Editar texto**, dibuja un rectángulo alrededor de **$15** y pulsa **Escanear caja**. El reconocimiento de texto se ejecuta en tu equipo.

![Selecciona el precio](docs/media/scan-es.png)

### 2. Edita la copia

Escribe **$20** en **Texto en vivo**. KaiProof estima la fuente, el color y el grosor. Puedes ajustarlos antes de pulsar **Aplicar y auditar copia**.

![Edita la copia](docs/media/edit-es.png)

### 3. Comprueba el resultado

Compara el original, la copia y el mapa. El verde marca cambios dentro de la zona permitida y el rojo, fuera de ella. El amarillo indica diferencias dentro de la tolerancia. También puedes superponer las imágenes o alternarlas con parpadeo.

## Primeros pasos

Descomprime el ZIP completo en Windows 10 u 11 de 64 bits y abre `KaiProof/KaiProof.exe`. Mantén el ejecutable junto a sus carpetas. Puedes cambiar el idioma y el tema en la barra superior.

## Formatos y límites

Admite PNG, JPEG, PDF, PSD y AI con compatibilidad PDF. Las exportaciones PDF, PSD y AI contienen una imagen plana. Las capas y el texto editable no se conservan.

La auditoría y el OCR funcionan sin conexión. La búsqueda y la instalación opcionales de Google Fonts requieren internet. Guarda la revisión como proyecto `.kaiproof` o exporta un informe HTML con el mapa de diferencias.

En la versión 0.2.1 se corrigieron las etiquetas de los botones de OCR en EN/JA y se redujeron los picos de memoria procesando por bandas; algunos mensajes internos siguen en español. Consulta [CHANGELOG.md](CHANGELOG.md) para ver los cambios.

## Ejecutar desde el código fuente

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

[Referencia técnica](docs/REFERENCIA.md) · [Casos de prueba](docs/CASOS_P01-P20.md)

---

**jhonX-tech** · Licencia del proyecto [Apache-2.0](LICENSE) · [Avisos de terceros](THIRD_PARTY_NOTICES.txt) (PyMuPDF AGPL-3.0)
