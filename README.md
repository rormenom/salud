# salud

Datos cifrados (AES-GCM, clave derivada con PBKDF2) para la página "Mi salud" en https://www2.udec.cl/~rormeno/salud/.
`datos.enc.json` se regenera cada semana con `build.py` a partir de la exportación de Health Connect. Sin la clave, el archivo no se puede leer.

`analisis.py` imprime el resumen de la última semana frente a lo habitual (solo en la consola, nunca se guarda sin cifrar).
Las recomendaciones semanales se pasan a `build.py` con `SALUD_RECO=<archivo.json>` y quedan solo dentro del archivo cifrado, junto con su historial.
