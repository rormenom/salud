# salud

Datos cifrados (AES-GCM, clave derivada con PBKDF2) para la página "Mi salud" en https://www2.udec.cl/~rormeno/salud/.
`datos.enc.json` se regenera cada semana con `build.py` a partir de la exportación de Health Connect. Sin la clave, el archivo no se puede leer.
