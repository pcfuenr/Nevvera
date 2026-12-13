# Protección de datos personales y control de acceso

Material para el capítulo legal del informe final (E4). Contrasta lo comprometido en el E1 (SRS §4.3 RNF-S-1 a S-4 y §5.3) con lo que hace el código al 14/11/2026. Responsable: Martín Fuentealba (líder de datos y seguridad). Este documento no es asesoría jurídica.

Marco: Ley 21.719, que modifica la Ley 19.628 y entra en vigencia el 1/12/2026 (hasta entonces rige la 19.628). Hay un proyecto para postergarla al 1/12/2027 (boletín 18.623-07). Rol de las partes: el comercio es el responsable del tratamiento y Nevvera (el proveedor que opera la plataforma) es el encargado.

## 1. Inventario de datos personales

Solo se tratan datos de las personas que operan el sistema. No hay datos de clientes finales, RUT, dirección, geolocalización, fotos ni datos de pago.

| Dato | Dónde se guarda | Para qué | Base de licitud (E1) | Cuánto se guarda (implementado) |
|---|---|---|---|---|
| Nombre | `usuario.nombre` | Atribuir acciones y avisar | Contrato (dueño) o interés legítimo (personal) | Hasta 30 días después de perder el acceso a todos sus locales, luego se reemplaza por "Persona retirada N.º X" |
| Correo | `usuario.correo` | Canal de aviso | Igual que el nombre | Igual que el nombre, luego se borra |
| Teléfono personal | `usuario.telefono` | Canal WhatsApp | Consentimiento expreso (Art. 12) | Igual que el nombre, luego se borra. Sin consentimiento no se usa |
| Consentimiento de WhatsApp y de SMS (uno por canal) | `usuario.consent_wa`, `usuario.consent_sms` y tabla `consentimiento` | Demostrar cuándo se otorgó y retiró | Obligación de demostrar el consentimiento | El historial no se borra (el E1 dice vigencia + 12 meses, ver brecha B6) |
| Rol, local y horario de cada encargado | `membresia` | Control de acceso y a quién avisar | Contrato o interés legítimo | Se conserva marcada inactiva al revocar el acceso, para que la bitácora siga atribuyendo las acciones |
| Credenciales | `usuario.key_hash`, `usuario.totp_*`, `sesion_acceso` | Autenticar | Seguridad (Art. 14 quinquies) | La clave solo como hash. El secreto TOTP cifrado con una clave guardada fuera de la base. Las sesiones vencidas se borran a diario |
| Intentos fallidos y bloqueo | `usuario.auth_fallos`, `usuario.auth_bloqueo` | Frenar adivinación de códigos | Seguridad | Se reinician al entrar bien |
| Quién recibió y confirmó cada alerta, cuándo y en cuánto tiempo | `alerta.recibida_uid`, `rol_conf`, `t_conf_s`, `notificacion` | Evidencia ante una fiscalización (RSA) | Interés legítimo de acreditar el control | Sin borrado implementado (brecha B5) |
| Nota de la acción correctiva | `alerta.nota` (máximo 140 caracteres) | Aclarar la acción | Igual que la anterior | Igual que la anterior. Es el único texto libre (brecha B7) |
| Bitácora | `evento` (actor como `usuario:N`) | Auditoría inmutable (RNF-S-4) | Seguridad e interés legítimo | Sin borrado (brecha B5). Desde este cambio no guarda nombres en el texto, solo números |
| Solicitudes de derechos | `solicitud_derecho` | Responder y demostrar la respuesta | Obligación legal | Sin borrado |
| Destino y texto de cada aviso | `outbox.jsonl` (solo modo simulado) y los registros de Meta y del correo | Enviar el aviso | Igual que el canal | El archivo simulado se rota a los 5 MB o 15 días y los rotados se borran a los 15 días: ningún aviso dura más de 30 días (B8 resuelta) |
| Respaldos cifrados | volumen `respaldos` | Continuidad | Seguridad | 14 días. Un dato seudonimizado sigue en los respaldos anteriores hasta que rotan |
| Copia externa de los respaldos cifrados | Azure Blob Storage, en una región distinta de la del VPS (`NEVVERA_BACKUP_SUBIR_URL`, ver `docs/respaldos.md`) | Continuidad si se pierde el VPS | Seguridad | 30 días (regla de *Lifecycle management*). Van cifrados y la clave no sale del VPS: Azure guarda los archivos pero no puede leerlos. Si la región está fuera de Chile, es transferencia internacional (ver B10) |

Los textos que van a WhatsApp y al correo nombran al equipo y la temperatura, no a personas.

## 2. Matriz de roles (implementada)

El rol se toma de la membresía de la persona en el local de su sesión. Una persona puede tener roles distintos en locales distintos. Ningún rol ve otro local: un equipo o alerta ajena responde 404, como si no existiera.

| Acción | Ruta | Dueño | Encargado | Lectura | Prueba |
|---|---|---|---|---|---|
| Ver estado, equipos, gráficos y alertas | `GET /api/estado`, `/equipos/*`, `/alertas` | Sí | Sí | Sí | `test_panel.py`, `test_integridad_y_seguridad.py` |
| Recibir, abrir y confirmar una alerta | `POST /api/alertas/{id}/recibir`, `abrir`, `confirmar` | Sí | Sí | No (403) | `test_alertas.py`, `test_membresia.py` |
| Exportar el reporte para la Seremi | `GET /api/reporte.csv` | Sí | Sí | No (403) | `test_integridad_y_seguridad.py` |
| Ver y verificar la bitácora | `GET /api/bitacora`, `/bitacora/verificar` | Sí | Sí | Sí | `test_integridad_y_seguridad.py` |
| Cambiar límites y tolerancia | `PUT /api/equipos/{id}/regla` | Sí | No (403, queda en la bitácora) | No (403) | `test_integridad_y_seguridad.py` |
| Agregar equipos y nodos | `POST /api/equipos` | Sí | No (403) | No (403) | `test_coherencia_e1.py` |
| Pausar y reanudar un equipo (no avisa mientras está en pausa) | `POST /api/equipos/{id}/pausar`, `reanudar` | Sí | Sí, queda en la bitácora con su nombre. No puede pausar un equipo con una alerta abierta (409): pausar la cerraría antes de que escale al dueño | No (403, queda en la bitácora) | `test_pausa_y_baja.py` |
| Eliminar un equipo | `POST /api/equipos/{id}/eliminar` | Sí | No (403) | No (403) | `test_pausa_y_baja.py` |
| Renombrar el local | `PUT /api/local` | Sí | No (403) | No (403) | Sin prueba automática |
| Ver, dar y quitar acceso a personas | `GET/POST /api/miembros`, `POST /api/miembros/{id}/revocar` | Sí, solo encargados y lectura | No | No | `test_membresia.py` |
| Activar la verificación en dos pasos | `POST /api/auth/totp/*` | Sí (obligatoria fuera de demo) | No | No | `test_coherencia_e1.py` |
| Cambiar su consentimiento de WhatsApp | `POST /api/consentimiento` | Sí | Sí | Sí | `test_integridad_y_seguridad.py` |
| Ejercer sus derechos, ver sus solicitudes y responder antecedentes | `POST/GET /api/derechos`, `POST /api/derechos/{id}/responder` | Sí (la atiende la plataforma) | Sí | Sí | `test_derechos.py` |
| Atender las solicitudes del personal del local | `GET /api/derechos/pendientes`, `POST /api/derechos/{id}/revisar`, `antecedentes`, `resolver`, `rechazar` | Sí, salvo las propias | No (403) | No (403) | `test_derechos.py` |
| Cambiar su propio correo y teléfono, y volver a recibir avisos por correo, sin solicitud | `POST /api/perfil/correo`, `/api/perfil/telefono`, `/api/perfil/avisos-correo` | Sí | Sí | Sí | `test_derechos.py`, `test_membresia.py` |
| Ver sus datos ("Ver mis datos", sin crear una solicitud ni un registro en la bitácora) | `GET /api/mis-datos` | Sí | Sí | Sí | `test_datos_personales.py` |
| Cambiar de local | `POST /api/auth/local` | Si tiene membresía activa en ese local | Igual | Igual | `test_membresia.py` |

Decisiones:

- Un dueño no puede quitarse el acceso a sí mismo, y desde el panel no se crean dueños nuevos (se hace con `python -m nevvera.seed`). Así un local nunca queda sin dueño por error.
- Quitar el acceso no borra a la persona: la membresía queda inactiva con la fecha de término, se cierran sus sesiones en ese local y deja de recibir avisos. Sus acciones pasadas siguen atribuidas.
- Cada acceso otorgado o revocado queda en la bitácora.

## 3. Medidas de seguridad frente a RNF-S-1 a S-4

| Requisito | Comprometido en E1 | Estado | Evidencia |
|---|---|---|---|
| RNF-S-1 Autenticación | Credencial individual, 2FA del dueño, credencial única por nodo | Cumple | Claves aleatorias de 192 bits por persona, TOTP con bloqueo a los 5 intentos y sin reutilizar códigos, token por nodo |
| RNF-S-2 Autorización | Tres roles, mínimo privilegio, 0 accesos a locales ajenos | Cumple | Matriz de la sección 2, ahora por membresía |
| RNF-S-3 Protección en tránsito y en reposo | TLS 1.2 o más y AES-256 | Parcial | TLS con Caddy pero con certificado de desarrollo. Respaldos y secretos TOTP con AES-256-GCM. Falta cifrar el disco del servidor (ver `respaldos.md`) |
| RNF-S-4 Auditoría | 100% de las acciones críticas, solo agregar | Cumple | Bitácora encadenada SHA-256 con sesiones, accesos denegados, configuración, acciones, consentimientos, accesos otorgados y revocados, y seudonimizaciones |

Diferencias con el texto del E1 que hay que declarar en el informe:

1. El E1 dice "contraseñas con bcrypt o Argon2". El MVP no usa contraseñas elegidas por personas sino claves aleatorias de 192 bits generadas por el sistema, y las guarda con SHA-256. Para una clave aleatoria de ese largo SHA-256 es suficiente, porque no se puede adivinar por diccionario. Si en el futuro las personas eligen su contraseña, hay que pasar a Argon2.
2. Resuelto: el secreto TOTP se cifraba con Fernet (AES-128). Desde la migración 0007 se cifra con AES-256-GCM, con una clave derivada por HKDF-SHA256 del archivo de clave que está fuera de la base, y la migración volvió a cifrar los secretos existentes (`nevvera/seguridad.py`, `test_coherencia_e1.py`, `test_migraciones.py`).

## 4. Derechos de los titulares

| Derecho | Estado |
|---|---|
| Acceso | "Ver mis datos" es una consulta sin registro. La solicitud formal se responde al instante con un informe de finalidades, bases, origen, destinatarios y conservación de cada dato |
| Rectificación | Correo y teléfono los corrige el titular en su perfil, sin solicitud. El nombre y otros datos se piden con el valor correcto y los aplica o describe el responsable. Si la persona ya fue seudonimizada no se corrige nada y la solicitud se cierra con un rechazo (D16) |
| Supresión | El titular elige qué suprimir (teléfono, correo o acceso al local) y ve las consecuencias. No se borran alertas, bitácora ni historiales |
| Oposición | El titular elige los tratamientos (WhatsApp, SMS o correo del local). Solo se desactiva lo acogido. La oposición al correo exige fundamento |
| Responsable y estados | Las solicitudes del personal las atiende el dueño del local y las de un dueño el operador de Nevvera. Estados: recibida, en revisión, antecedentes solicitados, atendida y rechazada, con historial por solicitud. Detalle en `derechos_titulares.md` |
| Portabilidad y bloqueo | No implementados (brecha B2) |
| Plazo de 30 días corridos | La bandeja del dueño muestra aviso desde el día 20 y marca el vencimiento |

### Seudonimización tras la baja

Cumple lo que dice el E1: "Cuentas: hasta 30 días tras la baja, con su historial seudonimizado". La tarea diaria de retención (`servicio.retencion`) busca a quien no tiene ninguna membresía activa desde hace más de 30 días (`NEVVERA_BAJA_DIAS`) y:

- reemplaza su nombre por "Persona retirada N.º X" y borra correo y teléfono,
- retira el consentimiento de WhatsApp,
- invalida su clave y su TOTP y cierra sus sesiones,
- registra el hecho en la bitácora.

Alertas, notificaciones y bitácora citan a la persona por número (`usuario:N`) y el nombre se busca al mostrarla. Por eso la cadena de hashes no cambia y la verificación sigue íntegra. Para que esto funcione, **ningún texto de la bitácora debe incluir el nombre de una persona**: los textos de acceso otorgado y revocado dicen "la persona N.º X". Las pruebas de `test_membresia.py` comprueban que después de seudonimizar el nombre no aparece en la bitácora ni en el reporte y que la cadena sigue íntegra.

Quien sigue con acceso en otro local no se seudonimiza.

## 5. Brechas abiertas (para el informe y el registro de defectos)

| N | Brecha | Qué haría falta | Peso |
|---|---|---|---|
| B1 | Solicitudes antiguas sin local asociado no se pueden asignar automáticamente si la persona tenía más de una membresía | El dueño gestiona las solicitudes vinculadas al local; la bandeja muestra aviso desde el día 20 y el plazo de 30 días | M |
| B2 | Faltan portabilidad y bloqueo, que el E1 lista | Portabilidad: exportar en JSON lo mismo que el acceso. Bloqueo: suspender la membresía sin borrar | S |
| B3 | Aviso de privacidad al primer inicio de sesión (Art. 14 ter) | Resuelto: antes de usar las funciones del sistema, la aplicación muestra el aviso versión 1.0 y el servidor exige su aceptación. Guarda fecha y versión, solicita aceptación nuevamente si cambia la versión, e indica responsable, derechos y posibles transferencias internacionales a Meta, Vonage y Google | S |
| B4 | Procedimiento ante una vulneración (aviso al dueño en 24h o menos, Art. 14 sexies) | Procedimiento escrito en el plan de continuidad. No necesita código | S |
| B5 | Alertas, notificaciones y bitácora no se borran a los 12 meses, como dice el E1. La bitácora encadenada no se puede recortar sin romper la verificación | Decidir: o se cambia el texto del E1 (se conserva mientras dure el servicio, sin nombres), o se cierran tramos anuales con un hash de cierre firmado | Decisión del equipo |
| B6 | El historial de consentimientos no se borra a los 12 meses del fin de la cuenta | Agregarlo a la retención | S |
| B7 | La nota de 140 caracteres puede contener datos personales escritos por el usuario | Advertencia junto al campo o quitar la nota | S |
| B8 | `outbox.jsonl` (modo simulado) guarda destinos y textos sin rotación | Resuelta: se rota por tamaño (5 MB) y por antigüedad (15 días), se guardan 3 rotados y se borran a los 15 días (`canales.py`, `test_canales.py`). Se ajusta con `NEVVERA_OUTBOX_MAX_MB`, `_CONSERVAR` y `_DIAS` | S |
| B9 | Los registros de Caddy y uvicorn guardan direcciones IP sin plazo definido | Resuelta: Caddy rota sus accesos y los borra a los 30 días, uvicorn ya no registra accesos (`--no-access-log` en el `Dockerfile`) y los registros de cada contenedor tienen tope de 3 archivos de 10 MB (`docker-compose.yml`) | S |
| B10 | Transferencia internacional a Meta, Google y, si la copia de respaldos queda en una región fuera de Chile, Azure: el E1 exige cláusulas contractuales tipo | Trámite contractual, no código. Mencionarlo en la política de privacidad | Fuera del software |

## 6. Cambios hechos en esta entrega

- La bandeja del dueño muestra las solicitudes pendientes del local, permite resolver rectificación, supresión y oposición, y registra responsable y fecha en la bitácora. La rectificación modifica el perfil global; la supresión quita solo la membresía de ese local; la oposición retira el consentimiento global de WhatsApp de la cuenta.
- El dueño puede rechazar solicitudes de supresión u oposición indicando un motivo obligatorio; el estado y motivo quedan visibles para quien la solicitó y el rechazo se registra en la bitácora.
- La migración 0004 vincula las solicitudes anteriores al local cuando la persona tenía una sola membresía. Las solicitudes históricas de personas con más de una membresía quedan sin local asignado porque el sistema anterior no guardaba ese dato.
- La migración 0005 agrega el campo para conservar el motivo del rechazo.
- Entidad Membresía (Usuario N:1 Local con rol y turno), como en el modelo de datos de E1 y E2, con migración que traspasa los datos existentes.
- Migraciones con Alembic (`docs/migraciones.md`), que reemplazan el `migrar()` de D5.
- Alta y baja de personas desde el panel del dueño, con cierre de sesiones y registro en la bitácora.
- Seudonimización automática a los 30 días de la baja.
- Respaldos cifrados con AES-256-GCM, restauración probada y medición (`docs/respaldos.md`).
- Bitácora sin nombres de personas en sus textos.
