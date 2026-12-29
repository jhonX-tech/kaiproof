# Cambios

## 0.2.1

- Guardar proyecto ya no puede sobrescribir los originales (protección en UI y en la API `save_kaiproof()` mediante `protected_paths`).
- El editor conserva las ediciones de varias cajas y sesiones, mantiene la fuente elegida si no hay coincidencias OCR y desactiva auto-tamaño al ajustar manualmente.
- Un cálculo cancelado o en curso descarta resultados viejos y limpia el worker activo.
- Los estados de revisión se conservan al editar zonas o tolerancia y la máscara de reclasificación se actualiza en cada cambio.
- Las búsquedas e instalaciones de Google Fonts se ejecutan en segundo plano sin bloquear la UI y guardan una sola copia en la carpeta de fuentes del usuario.
- PDF/AI se rasterizan sobre blanco; se comprueban contraseña y RAM; se extraen perfiles ICC de JPEG/PSD y se conservan chunks de color/orientación al editar PNG.
- Los proyectos `.kaiproof` validan entradas duplicadas, límites contra bombas ZIP, estructura de `project.json` (incluyendo `source_sha256`) y validez/dimensiones PNG; archivos dañados muestran error sin excepciones no controladas.
- Comparación y renderizado del mapa por bandas horizontales de 512 filas, superposición con `cv2.addWeighted` e `inpaint` por ROI con soporte de transparencia (sin silueta alfa fantasma).
- Botones de OCR traducidos correctamente en ES/EN/JA, contraste mejorado en tema claro, limpieza de banda elástica al salir del modo dibujo y corrección de `gAMA=0`.
- Versión unificada `0.2.1` (`APP_VERSION`), recurso de versión Windows (`version_info.txt`) en `kaiproof.spec` y aviso HTML cuando se recortan regiones a 500.
