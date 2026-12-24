# KaiProof v0.1: casos de aceptación P01–P20

Complementa DICTAMEN.md. No sustituye las decisiones ya aprobadas.

| ID | Prueba | Criterio de aceptación |
| --- | --- | --- |
| P01 | La misma imagen guardada con distinta compresión | 0 diferencias |
| P02 | 1 píxel cambiado en 1 en un canal | Exactamente 1 píxel en modo exacto |
| P03 | Píxeles a ambos lados del borde de una zona, en los cuatro lados | Clasificación correcta en el 100 % |
| P04 | Cambio en esquinas y última fila o columna | Detectado |
| P05 | Solo cambia el alfa | Detectado |
| P06 | Solo cambia RGB con alfa 0 en ambas | 0 visibles y aviso de datos ocultos |
| P07 | Sin zonas, fondo completo desplazado en 2, con T = 3 | Todo en amarillo, estado "Cambios tenues fuera de zona" |
| P08 | Dimensiones distintas por 1 px | Se detiene y muestra ambos tamaños |
| P09 | Perfiles de color distintos con valores iguales | "No concluyente" |
| P10 | 16 bits, APNG, truncado, JPEG renombrado a .png | Rechazo claro, sin cierre del programa |
| P11 | 10 000 cambios aislados | Ningún píxel perdido al agrupar, interfaz usable |
| P12 | Importar, comparar, guardar y exportar | SHA-256 de los originales sin cambios |
| P13 | Exportar sobre la ruta de un original | Bloqueado |
| P14 | Guardar, cerrar y reabrir | Mismos conteos, zonas y revisiones |
| P15 | Proyecto corrupto o con rutas maliciosas dentro del ZIP | Rechazado sin escribir fuera de la carpeta |
| P16 | Nombres con tildes, ñ y rutas largas | Funciona |
| P17 | Escalado de Windows al 100, 125 y 150 % | Las zonas coinciden píxel por píxel |
| P18 | 24 MP en un equipo de 8 GB sin GPU | Comparación en 3 s o menos, pico menor de 1,5 GB |
| P19 | 80 MP | Termina sin bloquear la interfaz, pico menor de 4 GB |
| P20 | Sin conexión de red | Todo funciona y no hay intentos de conexión |

P18 y P19 son objetivos por validar, no rendimiento garantizado.

## Cómo verificar

1. No añadas funciones.
2. Entrega una tabla P01–P20 con: prueba que lo cubre, resultado (pasa, falla, sin verificar) y qué comprueba exactamente. Una cobertura parcial no cuenta como "pasa".
3. Escribe las pruebas que falten, sobre todo P08 y P13. Si una falla, corrige el código, no la prueba.
4. En P18 y P19 mide tiempo y pico de RAM con la interfaz, e indica el equipo usado.
5. Comprueba que el .exe arranca y completa una auditoría.
6. Añade THIRD_PARTY_NOTICES según los binarios empaquetados.
7. Muestra la salida real y detente.
