# Registro de defectos

Defectos encontrados al construir y probar el MVP. D1 a D5 son del MVP anterior al repositorio (4/11/2026) y su corrección ya venía incluida en el primer commit. Desde D6 cada corrección tiene su commit.

Severidad: alta si impide avisar o pierde un requisito, media si da un resultado falso o impide operar, baja si solo afecta a las pruebas.

## Corregidos

| N | Severidad | Defecto | Cómo se encontró | Corrección | Prueba que lo cubre | Commit |
|---|---|---|---|---|---|---|
| D1 | Media | El vigilante medía el silencio con la hora de la lectura. Al cargar historial creaba una alerta falsa de "sin datos" de hace 2760min. | Ejecutando el simulador con el panel. Las pruebas no lo veían. | El silencio se mide con el último contacto del nodo. | `test_vaciar_el_historial_tras_un_corte_no_cuenta_como_silencio` | MVP anterior |
| D2 | Media | Con Docker Compose la aplicación arrancaba antes que PostgreSQL y se caía. | Probando el despliegue. | Healthcheck de la base y `depends_on` con `service_healthy`. | Manual: `docker compose up` desde cero. | MVP anterior |
| D3 | Media | Al reiniciar, el simulador repetía números de secuencia y el servidor descartaba lecturas nuevas como repetidas. | Probando el panel. | La secuencia sale de la hora (seq = ts / 30), igual en el firmware. | `test_seq_es_estable_ante_reinicios` (firmware) | MVP anterior |
| D4 | Baja | Error de borde de 30s en una prueba de la alarma local del firmware. | Corriendo las pruebas. | Corregido en el MVP anterior, sin más detalle registrado. | `test_alarma_suena_a_los_15min_y_se_apaga_al_bajar` (firmware) | MVP anterior |
| D5 | Media | Una base de una versión anterior daba errores 500 porque faltaban columnas nuevas. | Levantando Docker Compose con el volumen de la versión anterior. | `migrar()` agrega las columnas nuevas que admiten nulos al arrancar. | `test_migrar_agrega_columnas_nuevas_a_una_base_vieja` | Primer commit |
| D6 | Baja | 14 pruebas fallaban en PostgreSQL con "too many clients": las fixtures no cerraban las conexiones. | Corriendo las pruebas en PostgreSQL (14/11). | Las fixtures cierran el engine al terminar cada prueba. | Las 88 pruebas pasan en PostgreSQL en el CI. | 650217f |
| D7 | Alta | Si el reloj del nodo iba adelantado aunque fuera 1s, el servidor no evaluaba sus lecturas y no avisaba la excursión. | Investigando por qué fallaba la prueba de carga (14/11). | Se tolera hasta 300s de adelanto. Más adelanto se rechaza y termina en alerta de silencio, así la falla se ve. | `test_nodo_con_reloj_adelantado_igual_alerta`, `test_lectura_con_mas_adelanto_del_tolerado_se_rechaza` | ad9fb75 |
| D8 | Media | La parte C de la prueba de carga enviaba lecturas con hora futura y se caía. Los resultados guardados eran del MVP anterior. | Volviendo a correr las mediciones (14/11). | La parte C usa 40 nodos propios con horas reales. Se volvió a medir en SQLite y PostgreSQL. | `mediciones/carga/prueba_carga.py` | e86995a |
| D9 | Alta | Al reorganizar el repositorio se perdieron funciones del MVP anterior: derechos de los titulares, historial de consentimiento, verificador de reportes, retención de 12 meses, plantilla de WhatsApp y proxy HTTPS. | Comparando el repositorio con el MVP anterior (14/11). | Se portaron las funciones y sus pruebas, y se agregó la tarjeta "Mis datos personales" al panel. | `tests/test_datos_personales.py`, `tests/test_canales.py` | 31e2c32, 6a0218b, e6e16bd |
| D10 | Media | Al activar la verificación en dos pasos el panel solo mostraba la clave secreta en texto (32 caracteres) y la etiqueta "Código" quedaba pegada a ella. Un dueño sin conocimientos técnicos difícilmente la tipea bien (restricción de usabilidad, §2.6 del E1). | Activando el TOTP del dueño en el VPS de Azure (15/11). | El servidor genera el código QR como SVG (segno) a partir de la URI otpauth. La clave en texto queda como alternativa, en su propia línea. | `test_dos_pasos_sesion_cierre_replay_y_secreto_cifrado` (el QR lleva la misma URI que el secreto activado) | "Agrega el código QR para activar la verificación en dos pasos" |
| D11 | Media | El panel no enviaba Cache-Control: tras un despliegue el navegador seguía usando app.js y admin.js anteriores, así que una corrección no llegaba a los usuarios. Las tarjetas de Local tenían además un espacio vacío arriba del título y la pantalla de verificación ocupaba todo el ancho. | Desplegando D10 en el VPS: el servidor entregaba la versión nueva y el navegador mostraba la vieja (15/11). | Los archivos del panel salen con "Cache-Control: no-cache" (revalidan con ETag, 304 si no cambian), el service worker pasa a nevvera-v5, y se corrigieron el margen del título y el ancho de esa pantalla. | `test_el_panel_se_revalida_en_cada_carga` | "Hace que el panel revalide sus archivos tras cada despliegue" |

## Abiertos

| N | Pendiente | Estado |
|---|---|---|
| A1 | El firmware no está compilado ni probado en un ESP32 real. Ya valida el certificado del servidor (b7b6c29). | Abierto |
| A2 | Canales probados solo contra servidores locales que imitan a Gmail y a Meta. WhatsApp Business exige verificar la empresa y aprobar una plantilla. | Abierto |
| A3 | Faltan respaldos cifrados y cifrado de disco. El certificado HTTPS de Caddy es de desarrollo. | Parcial: respaldos cifrados AES-256-GCM con restauración probada en SQLite y PostgreSQL (`docs/respaldos.md`). Falta la copia fuera del servidor, el cifrado del disco del VPS y el certificado real. |
| A4 | El repositorio no tenía integración continua. | Cerrado: el CI corre en cada push desde e86995a |
| A5 | Deriva: con k 0,5 y h 4,77 solo 62,7% de las derivas simuladas se avisan con 24h o más (meta 95%). Ninguna combinación de k y h simulada cumple a la vez recall y falsas alarmas. Ver `mediciones/poc1_deteccion`. | Abierto, falta la decisión del equipo |
| A6 | Disponibilidad: el promedio da 99,79%, pero en la simulación ~15% de los meses quedan bajo 99,5%. Ver `mediciones/confiabilidad`. | Abierto |
| A7 | Migraciones con Alembic (D5 solo cubre columnas que admiten nulos) y entidad Membresía. | Cerrado: migraciones 0001 a 0003 y Membresía con alta y baja de personas (`docs/migraciones.md`). |
| A8 | Volumen: 30 días de 120 nodos ocupan 1,29 GB en PostgreSQL (~15 GB al año). El E1 estimó 8 a 10 GB al año. Ver `mediciones/respaldo`. | Abierto, corregir la cifra o el índice |
| A9 | Brechas de datos personales B1 a B10: resolver solicitudes de derechos, aviso de privacidad, borrado a los 12 meses frente a la bitácora inmutable, entre otras. Ver `docs/cumplimiento_ley_21719.md`. | Abierto, B5 necesita una decisión del equipo |
