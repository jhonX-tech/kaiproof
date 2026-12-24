# KaiProof v0.2.0

[Inicio](../README.md)

## Descripción

**KaiProof** compara una imagen original contra una versión corregida y clasifica cada píxel diferente dentro y fuera de las zonas autorizadas. Además, en la versión `0.2.0`, incorpora un editor asistido en vivo para detectar texto dentro de una caja, estimar el color dominante, el grosor de trazo y la tipografía más parecida, e instalar fuentes de Google Fonts si el usuario lo solicita.

Está disponible en **3 idiomas**: Español (`es`), Inglés (`en`) y Japonés (`ja`), con tema **oscuro** (por defecto) y **claro** persistentes.

## Funciones principales

### Auditoría visual (`core/`, `project/`, `report/`)
- **Reglas estrictas**: nunca modifica ni sobrescribe los originales, nunca reescala ni alinea en silencio y calcula siempre el conteo exacto aunque se use tolerancia.
- **Validación PNG estricta (8 bits, ≤ 80 MP)**: inspecciona `IHDR` y chunks antes de decodificar; rechaza 16 bits, APNG, archivos truncados, formatos disfrazados y chunk `cICP`.
- **Comparación por canal**: magnitud `max(|ΔR|, |ΔG|, |ΔB|, |ΔA|)`. Si ambos píxeles tienen alfa `0`, los cambios RGB se informan aparte y no alteran el estado.
- **Categorías excluyentes**:
  - Dentro de zona, `> T`: verde
  - Fuera de zona, `> T`: rojo
  - Fuera de zona, `1..T`: amarillo con rayas
  - Dentro de zona, `1..T`: amarillo con puntos
- **6 estados en orden de prioridad**: `No concluyente` → `Diferencias fuera de zona` → `Cambios tenues fuera de zona` → `Solo diferencias dentro de zona` → `Diferencias solo bajo la tolerancia` → `Sin diferencias detectadas`.
- **Metadatos de color**: precedencia `iCCP` (bytes descomprimidos) → `sRGB` (con aviso `"sin etiqueta: se asume sRGB"` cuando solo una imagen lo declara) → `gAMA`/`cHRM`, y `Orientation` en `eXIf` (por defecto `1`).
- **Zonas autorizadas**: rectángulos enteros semiabiertos `[x0, x1) × [y0, y1)`, porcentaje autorizado y aviso de zonas sin cambios o `100 %` (`No concluyente`).
- **Visor sincronizado**: vista paralela, superposición con opacidad, mapa de diferencias, parpadeo, zoom/desplazamiento sincronizados y lista navegable (`pendiente` / `revisada` / `corregir`).
- **Proyectos `.kaiproof` e informes**: archivo ZIP con escritura atómica, SHA-256 y protección contra Zip Slip; informe HTML autónomo + `<nombre>_mapa.png` con la frase obligatoria:
  > *"Este informe no aprueba el diseño. No revisa ortografía, contenido ni preparación para imprenta."*

### Editor asistido en vivo (`editor/`)
- **OCR local (`RapidOCR` / ONNX)** ejecutado fuera del hilo de interfaz, con escaneo acotado a la caja seleccionada (`Escanear caja`) o al documento completo (`Escanear todo`).
- **Medición de color y trazo**: color dominante cuantizado, estimación de fondo plano/texturado y grosor de trazo mediante transformada de distancia.
- **Coincidencia de fuentes**: comparación de glifos calibrada (`editor/calibration.json`, 24 fuentes del sistema, validación cruzada `Top-1: 94.79 %`, `Top-3: 100 %`).
- **Edición en vivo en un solo lienzo**: sin vista previa separada, con ajuste automático de tamaño y grosor extra, estrictamente recortado al rectángulo.
- **Google Fonts (opcional)**: búsqueda ordenada por popularidad, filtro por categoría (`Parecidas`) e instalación a nivel de usuario en Windows.

### Formatos admitidos (`io_formats/`)
Lectura y exportación en **PNG**, **JPG/JPEG**, **PDF**, **PSD** y **AI compatible con PDF** (los archivos AI PostScript heredados se rechazan).

> **Nota sobre exportación multiformato**: las exportaciones a `.psd`, `.pdf` y `.ai` guardan una imagen rasterizada compuesta (no conservan capas vectoriales ni texto editable).

## Transparencia y avisos importantes

- **OCR preentrenado**: el módulo `editor/` utiliza modelos ONNX preentrenados de `rapidocr-onnxruntime`; únicamente los pesos de similitud tipográfica (`editor/calibration.json`) se calibraron localmente mediante validación cruzada.
- **Conexión de red**: la auditoría visual (`core/`, `project/`, `report/`) funciona completamente sin conexión. Solo la búsqueda e instalación opcional de fuentes de Google Fonts realiza peticiones de red cuando el usuario la ejecuta.
- **Licencia de PyMuPDF (`AGPL-3.0`)**: `pymupdf==2.3` se distribuye bajo `AGPL-3.0`. Revisa `THIRD_PARTY_NOTICES.txt` antes de cualquier redistribución comercial.
- **Rendimiento y pruebas pendientes**: el objetivo de `80 MP` con pico `< 4 GB` (P19) alcanzó `4.49 GiB` de `peak_wset` en las mediciones actuales; P18 no se midió en un equipo físico de 8 GB y P17 se probó mediante zoom de vista y no con escalado nativo de DPI de Windows. Consulta `docs/CASOS_P01-P20.md`.

## Licencia

Distribuido bajo la licencia [Apache-2.0](../LICENSE). Consulta [THIRD_PARTY_NOTICES.txt](../THIRD_PARTY_NOTICES.txt) para las licencias de los componentes incluidos en el binario.

---
<sub>Hecho por <strong>jhonX-tech</strong></sub>
