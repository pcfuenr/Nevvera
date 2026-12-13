# Migraciones de la base (Alembic)

Cierra el pendiente A7. Antes, `migrar()` solo agregaba columnas que admiten nulos (defecto D5) y `create_all` creaba las tablas que faltaban. No servía para borrar o renombrar columnas ni para mover datos, que es lo que pidió la entidad Membresía.

## Cómo funciona

- Las migraciones están en `servidor/nevvera/migraciones/versions/`. Cada una tiene un número y apunta a la anterior.
- La aplicación aplica sola las pendientes al arrancar (`nevvera/bd.py`, llamado desde `crear_app`). No hay que correr nada a mano para desplegar.
- Alembic anota en la tabla `alembic_version` en qué migración está la base.

| Migración | Qué hace |
|---|---|
| `0001_esquema_inicial` | Las 12 tablas tal como estaban en el commit 62391aa. Es idempotente: en una base creada antes de Alembic crea las tablas que faltan y agrega las columnas que admiten nulos (lo mismo que hacía D5), sin borrar datos. |
| `0002_membresia` | Crea `membresia` (usuario, local, rol, turno, activa, desde, hasta). Copia el rol y el turno de cada usuario a una membresía activa en su local y después borra `local_id`, `rol` y `turno` de `usuario`. Agrega `local_id` a `sesion_acceso`. |
| `0003_seudonimizacion` | Agrega `usuario.seudonimizado_ts`, la hora en que se quitaron los datos de una persona dada de baja. |
| `0006_pausa_y_baja_de_equipos` | Agrega a `equipo` las columnas `pausado_ts`, `vigilar_desde` y `baja_ts`, todas opcionales, para pausar y eliminar equipos sin perder su historia. |
| `0007_totp_aes256` | No cambia el esquema: vuelve a cifrar `usuario.totp_secret` y `totp_pending` de Fernet (AES-128) a AES-256-GCM. Necesita el archivo de clave (`NEVVERA_SECRET_KEY_FILE`); si hay secretos y no lo encuentra, falla sin cambiar nada. La bajada los deja otra vez en Fernet. |
| `0008_aviso_privacidad` | Agrega a `usuario` las columnas `privacidad_aceptada_ts` y `privacidad_version`, opcionales: quien no ha aceptado el aviso vigente lo ve al entrar y no puede usar el resto de la API. |
| `0009_consentimiento_sms` | Agrega `usuario.consent_sms`, inicialmente desactivado para cuentas existentes; el historial queda en `consentimiento` con `canal = 'sms'`. |
| `0010_reportes_emitidos` | Crea `reporte_emitido`: el SHA-256, el período y quién emitió cada reporte CSV, para que la verificación lo compare con lo emitido. |
| `0011_horario_por_persona` | Cambia el turno 1 o 2 de cada membresía por un horario propio (`horario_desde` y `horario_hasta`, en minutos desde la medianoche): turno 1 pasa a 08:00 a 20:00 y turno 2 a 20:00 a 08:00, las franjas fijas que usaba `config.py`. Borra `turno`. La bajada vuelve a turno 1 si el horario incluye el mediodía y a 2 si no. |
| `0012_flujo_de_derechos` | Agrega a `solicitud_derecho` las columnas `responsable` (local o plataforma), `detalle` y `resolucion`, crea `solicitud_evento` (historial de cada solicitud) y agrega `membresia.avisos_correo`. Las solicitudes existentes conservan su estado: reciben un detalle que describe el flujo anterior y un historial con su recepción y su cierre. Las de un dueño pasan a la plataforma. |

## Qué casos están probados

`servidor/tests/test_migraciones.py` corre en SQLite y en PostgreSQL (CI):

- El esquema que dejan las migraciones es exactamente el de `modelos.py`. Si alguien cambia un modelo y no agrega la migración, esta prueba falla.
- Migrar dos veces no cambia nada.
- Una base en 0001 con usuarios pasa a 0003 con el rol y el turno en su membresía, y la aplicación funciona con esa base.
- Bajar a 0001 y volver a subir conserva a las personas.
- `test_panel.py` prueba una base anterior a Alembic con una tabla `alerta` vieja: recibe las columnas nuevas y no pierde filas.

## Cómo agregar una migración

Desde `servidor/`, con el entorno de desarrollo instalado:

```bash
# 1. Cambiar el modelo en nevvera/modelos.py
# 2. Generar el borrador comparando el modelo con una base al día
DATABASE_URL=sqlite:///borrador.db alembic upgrade head
DATABASE_URL=sqlite:///borrador.db alembic revision --autogenerate -m "describe el cambio" --rev-id 0004
# 3. Revisar y corregir a mano el archivo nuevo en nevvera/migraciones/versions/
#    (autogenerate no detecta renombres y no mueve datos)
# 4. Comprobar que no quedan diferencias y correr las pruebas
DATABASE_URL=sqlite:///borrador.db alembic upgrade head && DATABASE_URL=sqlite:///borrador.db alembic check
pytest tests/test_migraciones.py
rm borrador.db
```

Reglas del equipo:

- No editar una migración que ya está en `main`: otra base puede haberla aplicado. Se corrige con una migración nueva.
- Las migraciones describen las tablas con su propia definición y no importan `modelos.py`, porque los modelos cambian y la migración tiene que seguir describiendo el esquema de su momento.
- En SQLite, borrar o cambiar una columna exige `op.batch_alter_table` (Alembic recrea la tabla). `env.py` ya activa `render_as_batch`.
- Antes de migrar una base con datos reales, sacar un respaldo (ver `respaldos.md`).

Otros comandos útiles: `alembic current` (en qué migración está la base), `alembic history` y `alembic downgrade -1` (deshace la última, solo en desarrollo).
