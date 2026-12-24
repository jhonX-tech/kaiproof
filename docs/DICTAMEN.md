Plan aprobado con las siguientes decisiones. El dictamen está en DICTAMEN.md;
si algo contradice este mensaje, manda este mensaje.

1. ALFA Y TOLERANCIA
La magnitud es max(|ΔR|, |ΔG|, |ΔB|, |ΔA|). El alfa no tiene regla aparte.
Si ambos píxeles tienen alfa 0, el RGB distinto se informa aparte y no afecta
el estado.

2. CATEGORÍAS DE PÍXEL (excluyentes)
- Dentro, > T: verde.
- Fuera, > T: rojo.
- Fuera, 1..T: amarillo con rayas.
- Dentro, 1..T: amarillo con puntos.
Con T = 0 solo existen las dos primeras.

3. ESTADOS (reemplaza la lista anterior, en orden de prioridad)
1. No concluyente
2. Diferencias fuera de zona (hay > T fuera)
3. Cambios tenues fuera de zona (hay 1..T fuera)
4. Solo diferencias dentro de zona (hay > T dentro y nada fuera)
5. Diferencias solo bajo la tolerancia (solo 1..T dentro)
6. Sin diferencias detectadas
Añade una prueba: cambio > T dentro y cambio 1..T fuera debe dar el estado 3.

4. AGRUPACIÓN
Conectividad de 8. Agrupar cada categoría por separado. Si hay demasiadas
regiones, unirlas por bloques solo para navegar, sin perder píxeles ni mezclar
categorías.

5. METADATOS
- iCCP: comparar los bytes del perfil descomprimido, no el chunk.
- eXIf: comparar solo Orientation; si falta, vale 1.
- Precedencia: iCCP, luego sRGB, luego gAMA/cHRM. Comparar el que aplique.
- sRGB en una imagen y ninguna etiqueta en la otra: comparar, con aviso visible
  "sin etiqueta: se asume sRGB".
- Cualquier otra discrepancia o presencia en una sola: No concluyente.
- Si hay chunk cICP: rechazar en v0.1.

6. MEMORIA
Exigir RAM disponible >= 40 bytes x píxeles + 1 GB de reserva. Dejar ambos
valores como constantes y ajustarlos tras medir P18 y P19.

7. ENTORNO
Sí: crea .venv en el proyecto e instala ahí las dependencias, con versiones
fijadas. pytest-qt solo como dependencia de desarrollo.

AJUSTES AL PLAN
- Quita "importar zonas": en v0.1 solo se dibujan rectángulos (o se recuperan
  al abrir un .kaiproof). Las máscaras importadas quedan fuera.
- La puerta de la Fase 1 es P01-P10 más la prueba nueva. El resto de casos se
  valida en la fase que corresponda.

Empieza por las Fases 0 y 1. Al terminar, detente y muéstrame la salida real de
pytest y lo que no pudiste verificar.