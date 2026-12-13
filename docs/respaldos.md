# Respaldos cifrados

Avanza el pendiente A3 y el requisito RNF-S-3 (AES-256 en reposo). Código en `servidor/nevvera/respaldo.py`, pruebas en `servidor/tests/test_respaldo.py` y medición en `mediciones/respaldo/`.

## Qué hace

- Respalda la base completa: `pg_dump` en formato comprimido para PostgreSQL, o una copia consistente en memoria para SQLite.
- Cifra con AES-256-GCM en bloques de 1 MiB mientras lee. El respaldo nunca queda en claro en el disco.
- Cada bloque autentica su número y si es el último. Se detecta un byte cambiado, un archivo cortado (aunque sea justo entre bloques) y bloques cambiados de orden.
- Escribe primero un `.parcial` y lo renombra al terminar, así un respaldo a medias nunca parece completo.
- Conserva los últimos N respaldos (14 por defecto) y borra los anteriores.
- Antes de restaurar en PostgreSQL verifica el archivo completo. Si está alterado, la base no se toca. La restauración corre en una sola transacción.

La clave es un archivo aparte de 32 bytes. Si se pierde la clave se pierden los respaldos, y si se guarda junto a los respaldos el cifrado no protege nada.

## Puesta en marcha

```bash
cd servidor
# 1. Crear la clave una sola vez (no pisa una existente)
python -m nevvera.respaldo clave secretos/respaldo.key
# 2. Guardar una copia de la clave FUERA del servidor: gestor de contraseñas del dueño o del proveedor,
#    o impresa en sobre cerrado. Nunca en el repositorio (secretos/ está en .gitignore).
# 3. Levantar el servicio de respaldo diario junto al resto
docker compose --profile respaldo up -d --build
```

El servicio `respaldo` de `docker-compose.yml` usa la imagen de PostgreSQL 16 (pg_dump de la misma versión que la base), respalda una vez al día y guarda los archivos en el volumen `respaldos`. Se configura con `NEVVERA_BACKUP_CADA_S` y `NEVVERA_BACKUP_CONSERVAR`. Sin `--profile respaldo` no se levanta, así el `docker compose up` de desarrollo sigue igual que antes.

## Operación

```bash
# Respaldo manual, por ejemplo antes de migrar
python -m nevvera.respaldo crear --url "$DATABASE_URL" --clave secretos/respaldo.key --dir respaldos

# Comprobar que un respaldo se puede abrir (no escribe nada)
python -m nevvera.respaldo verificar --archivo respaldos/nevvera-20261115T030000Z.enc --clave secretos/respaldo.key

# Restaurar: detener la aplicación, restaurar y revisar la bitácora en el panel
docker compose stop app
python -m nevvera.respaldo restaurar --archivo respaldos/nevvera-....enc --clave secretos/respaldo.key --url "$DATABASE_URL"
docker compose start app
```

`verificar` sale con código 2 si el archivo no es íntegro o la clave no corresponde, así se puede usar en un monitoreo.

## Simulacro de restauración

Se recomienda hacerlo una vez al mes y anotarlo en el plan de continuidad: restaurar el último respaldo en una base de prueba, abrir el panel contra esa base y comprobar en Historial que la bitácora es íntegra. Un respaldo que nunca se restauró no está probado.

Las pruebas automáticas hacen este simulacro en cada push: crean datos con una excursión confirmada, respaldan, borran la base, restauran y comparan el número de lecturas y la cadena de la bitácora (SQLite siempre, PostgreSQL en el job de CI que tiene `pg_dump`).

## Medición (datos sintéticos)

`mediciones/respaldo/medir_respaldo.py` llena PostgreSQL con 30 días de 120 nodos (10.368.000 lecturas, la meta de diseño) y cronometra. Resultado en un PC de 12 núcleos con PostgreSQL 17 y disco local, sin red:

| Medición | Valor |
|---|---|
| Tamaño de la base | 1.288 MB |
| Respaldo cifrado | 64 MB |
| Crear respaldo | 15,6 s |
| Verificar | 0,07 s |
| Restaurar tras borrar la base | 42,3 s |
| Lecturas restauradas | 10.368.000 de 10.368.000 |

La extrapolación lineal a 12 meses da unos 3 min para respaldar y 9 min para restaurar. Es un supuesto, no una medición, y en un VPS de 2 GiB será más lento. Sirve como orden de magnitud para el MTTR del modelo de disponibilidad (A6), que supone que la aplicación se recupera en 3,6 h o menos.

Dos hallazgos para el informe:

1. 30 días ocupan 1,29 GB en PostgreSQL, unos 15 GB al año. El E1 estimó 8 a 10 GB al año (60 a 80 B por fila). La diferencia viene del índice `(nodo_id, ts)` y de la clave primaria. Hay que corregir la cifra o reducir el índice.
2. El respaldo es 20 veces más chico que la base porque `pg_dump` comprime y no copia índices. Guardar 14 respaldos diarios de un año completo pediría unos 11 GB de disco.

## Copia fuera del servidor

Con `NEVVERA_BACKUP_SUBIR_URL` en `servidor/.env`, el servicio `respaldo` sube cada respaldo recién creado a un contenedor de Azure Blob Storage. Así, si se pierde el VPS, los respaldos siguen afuera. Van cifrados, así que Azure no puede leerlos, y la clave nunca sale del VPS.

- La URL lleva un token SAS que solo permite **crear y escribir** (`sp=cw`): quien la robe desde el VPS no puede leer, listar ni borrar los respaldos que ya están afuera.
- Se manda el MD5 de cada archivo y Azure rechaza uno que llegue distinto. Ante un error de red o del servidor se reintenta 3 veces; si igual falla, queda en el log (`Copia externa fallida (el respaldo local ... sí quedó): no se pudo subir ...`) y el respaldo local se conserva. El token nunca aparece en el log.

Puesta en marcha, una sola vez (Azure CLI, con una cuenta de almacenamiento en **otra región** que la del VPS):

```bash
az storage account create -n CUENTA -g GRUPO -l REGION --sku Standard_LRS --min-tls-version TLS1_2 --allow-blob-public-access false
az storage container create --account-name CUENTA -n respaldos --auth-mode login
az storage container generate-sas --account-name CUENTA -n respaldos --permissions cw --https-only --expiry 2027-12-31 -o tsv
# En servidor/.env del VPS:
#   NEVVERA_BACKUP_SUBIR_URL=https://CUENTA.blob.core.windows.net/respaldos?<token de la línea anterior>
docker compose -f docker-compose.yml -f docker-compose.produccion.yml --profile respaldo up -d respaldo
```

En la cuenta de almacenamiento, agregar una regla de *Lifecycle management* que borre los blobs de más de 30 días. El token vence en la fecha de `--expiry`: antes de esa fecha hay que generar otro y cambiarlo en `.env`.

Para subir a mano un respaldo que ya existe: `python -m nevvera.respaldo subir --archivo respaldos/nevvera-....enc --destino "$NEVVERA_BACKUP_SUBIR_URL"`. Para recuperar uno, se descarga desde el portal de Azure (o con `az storage blob download`) con una cuenta que sí pueda leer, y se restaura como cualquier otro.

## Cifrado del disco del VPS

Los discos administrados de Azure van cifrados en reposo con AES-256 por defecto (cifrado del lado del servidor con claves de la plataforma), así que la base queda cifrada sin configurar nada. Se comprueba con:

```bash
az disk list -g GRUPO --query "[].{disco:name, cifrado:encryption.type}" -o table
# Debe decir EncryptionAtRestWithPlatformKey (o EncryptionAtRestWithCustomerKey) en el disco del sistema operativo y en los de datos.
```

Ese cifrado protege los discos fuera de la VM (copias, robo físico), no a alguien que entre a la VM con sesión.

## Qué falta

- Aviso si un respaldo falla. Hoy solo queda en el log del contenedor.

## Verificado en Docker (15/11/2026)

Con `docker compose --profile respaldo up -d --build` (PostgreSQL 16, pg_dump 16.16):

- La aplicación migra una base vacía a 0003 y el servicio `respaldo` crea un respaldo al arrancar.
- Simulacro: datos cargados por la API (excursión confirmada y un acceso otorgado), respaldo manual, `DROP SCHEMA public CASCADE`, restauración desde el contenedor en 1,9 s. Volvieron las 40 lecturas, los 5 eventos y las 5 membresías, la bitácora quedó íntegra y la aplicación arrancó sin errores.
- El archivo no contiene nombres ni la firma `PGDMP` de pg_dump. Un respaldo con un byte cambiado se rechaza con código 2 y la base no se toca.
- El proxy HTTPS de Caddy sigue respondiendo.
- Actualización sobre un volumen existente: se levantó la versión de `main` anterior a Alembic, se cargaron lecturas y una alerta confirmada, y luego se levantó esta versión sobre el mismo volumen. La base pasó sola a 0003, cada rol y turno quedó en su membresía, las columnas viejas desaparecieron, no se perdieron lecturas ni alertas y la bitácora siguió íntegra. Quien ya tenga un volumen de una versión anterior puede actualizar con `docker compose up -d --build` sin borrar nada.
