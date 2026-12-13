# Derechos de los titulares: flujos y responsables

Cómo ejerce una persona sus derechos sobre sus datos personales en Nevvera (Ley 21.719) y quién recibe, evalúa y resuelve cada solicitud. El código está en `servidor/nevvera/derechos.py` y las pruebas en `servidor/tests/test_derechos.py`. Este documento no es asesoría jurídica.

## 1. Qué se hace sin solicitud y qué con solicitud

| Acción | Dónde | Solicitud formal |
|---|---|---|
| Ver todo lo que se guarda de uno (accesos, contacto, consentimientos, solicitudes) | Mi local › Mis datos personales › Mis datos (`GET /api/mis-datos`) | No. Es solo lectura y no deja registro |
| Cambiar o borrar el correo | Mis datos (`POST /api/perfil/correo`) | No. Queda en la bitácora sin el valor |
| Cambiar o borrar el teléfono | Mis datos (`POST /api/perfil/telefono`) | No. Queda en la bitácora sin el valor. Al borrarlo se retiran los consentimientos de WhatsApp y SMS |
| Volver a recibir avisos por correo tras una oposición acogida | Mis consentimientos (`POST /api/perfil/avisos-correo`) | No. Efecto inmediato y queda en la bitácora |
| Otorgar o retirar el consentimiento de WhatsApp o SMS | Mis consentimientos (`POST /api/consentimiento`) | No. Efecto inmediato y queda en el historial |
| Acceso formal, rectificación, supresión y oposición | Mis derechos (`POST /api/derechos`) | Sí |

El nombre no se edita directamente: identifica a la persona ante su local y en las alertas que atendió, así que se corrige con una rectificación que revisa el responsable.

## 2. Quién atiende cada solicitud

El inventario de `docs/cumplimiento_ley_21719.md` define al comercio como responsable del tratamiento y a Nevvera, que opera la plataforma, como encargado.

| Titular | Atiende | Dónde | Aviso por correo |
|---|---|---|---|
| Encargado o usuario de lectura | Los dueños del local en que hizo la solicitud | Bandeja "Solicitudes de datos" en Mi local | A los dueños del local |
| Dueño del local | El operador de Nevvera (`responsable = plataforma`) | `python -m nevvera.derechos` | A `NEVVERA_CORREO_OPERADOR`, si está definida |

- Un dueño nunca ve ni resuelve su propia solicitud, aunque el local tenga otros dueños.
- Un dueño solo ve las solicitudes de su local. Las de otro local o de la plataforma responden 404.
- El operador solo atiende las solicitudes de la plataforma. Las de un local las resuelve su dueño.
- El correo de aviso no nombra a nadie: indica el tipo y el número de la solicitud, y remite a la bandeja del panel o, si es para el operador, al comando del servidor.

**Pendiente de confirmar con la organización:**

1. Si los datos de la cuenta de un dueño (nombre, correo, teléfono) los trata Nevvera como responsable para prestar el servicio, o como encargado del comercio. El código los envía a la plataforma porque el dueño no puede resolver sobre sí mismo. La calificación jurídica la debe hacer la organización.
2. Si el operador de Nevvera puede ejecutar cambios en las solicitudes de un dueño sin una instrucción escrita del comercio.
3. Qué correo y qué persona atienden la bandeja de la plataforma.

## 3. Estados

```
recibida ──► en revisión ──► atendida
   │              │  ▲
   │              ▼  │ (el titular responde)
   └──────► antecedentes solicitados
cualquier estado abierto ──► rechazada (con fundamento)
```

- **Atendida** solo se alcanza ejecutando lo pedido (rectificar, borrar, terminar el acceso o desactivar un canal), o describiendo la corrección hecha cuando no hay un cambio automático. Marcar la solicitud no basta.
- **Rechazada** exige un fundamento, que el titular ve.
- Mientras espera antecedentes no se puede resolver, pero sí rechazar si no llegan.
- No puede haber dos solicitudes abiertas del mismo derecho, de la misma persona, en el mismo local.
- El plazo es de 30 días corridos. La bandeja avisa desde el día 20 y marca el vencimiento.
- Cada paso queda en `solicitud_evento` (quién, cuándo y con qué texto), visible para el titular y para quien atiende. También queda en la bitácora encadenada, que cita a las personas por número y nunca guarda los valores pedidos.
- El titular recibe un correo cuando le piden antecedentes y cuando su solicitud se atiende o se rechaza. El correo lo remite al panel. Si ya no tiene acceso a ningún local no puede entrar, así que el correo lleva la respuesta completa; si la solicitud borró su correo, esa respuesta sale una última vez a la dirección que tenía.
- No se piden antecedentes a quien ya no tiene acceso, porque no podría responder.

## 4. Flujo de cada derecho

### Acceso

- "Ver mis datos" es una consulta sin registro.
- "Solicitar acceso" queda registrada y se atiende al instante con un informe: los datos de la persona y, por cada tratamiento, la finalidad, la base, el origen, los destinatarios y el plazo de conservación. También indica quién responde en cada local y quién atiende sus solicitudes.
- El catálogo de tratamientos está en `TRATAMIENTOS` (`derechos.py`) y debe coincidir con el inventario de `cumplimiento_ley_21719.md`.

### Rectificación

| Dato | Qué pasa |
|---|---|
| Correo o teléfono | El formulario lo remite a Mis datos. La API responde 422: no se crea una solicitud innecesaria |
| Nombre | El titular indica el valor correcto. Se guarda junto al valor registrado. Al resolver, el responsable aplica ese valor u otro que indique (por ejemplo, según un documento) |
| Otro dato (rol, horario, etc.) | El titular describe qué está mal y cuál es el valor correcto. El responsable hace la corrección donde corresponde y debe describirla al resolver |

Enviar la solicitud no cambia nada. Si la persona ya fue seudonimizada, sus datos no se vuelven a guardar y la solicitud se cierra con un rechazo.

### Supresión

El titular elige uno o más alcances, y el formulario muestra la consecuencia de cada uno:

| Alcance | Efecto al atenderla |
|---|---|
| Borrar el teléfono | Se borra y se retiran los consentimientos de WhatsApp y SMS. Deja de recibirlos en todos sus locales, aunque después se cargue otro número |
| Borrar el correo | Se borra. Deja de recibir avisos y resultados por correo |
| Terminar el acceso a este local | La membresía queda inactiva y se cierran sus sesiones ahí. Si no le queda acceso a ningún local, a los 30 días se seudonimiza (nombre reemplazado, correo y teléfono borrados) |

- El único dueño de un local no puede pedir terminar su propio acceso, porque el local quedaría sin dueño. Si hay otro dueño, sí puede.
- No se borran las alertas, la bitácora, el historial de consentimientos ni las solicitudes. Acreditan el control sanitario y la respuesta al titular, y citan a la persona por número.
- El responsable puede acoger solo una parte, pero debe explicar en la resolución por qué no acoge el resto.

### Oposición

El titular elige solo los tratamientos que hoy recibe:

| Tratamiento | Base | Efecto al acogerla |
|---|---|---|
| Avisos por WhatsApp | Consentimiento | Se retira ese consentimiento y queda en el historial. También se puede retirar al instante en Mis consentimientos |
| Avisos por SMS | Consentimiento | Igual que WhatsApp |
| Avisos por correo de este local | Interés legítimo del comercio o contrato | `membresia.avisos_correo` pasa a falso: deja de recibir alertas por correo solo en ese local. El correo no se borra y el titular puede reactivarlos en Mis consentimientos |

- La oposición al correo exige un fundamento, porque el responsable debe ponderarla frente a la protección de la cadena de frío.
- Solo se desactiva lo pedido y acogido: oponerse a WhatsApp no toca el SMS.
- Si el encargado de turno queda sin ningún canal activo, el aviso inicial de una alerta va directo al dueño, sin esperar el escalamiento.
- El registro de acciones en la bitácora no admite oposición y el formulario lo explica.

## 5. Bandeja de la plataforma

Desde `servidor/`, con las mismas variables de entorno del servicio:

```bash
python -m nevvera.derechos listar
python -m nevvera.derechos ver 12
python -m nevvera.derechos revisar 12
python -m nevvera.derechos antecedentes 12 "Indique su nombre completo, tal como debe quedar"
python -m nevvera.derechos resolver 12 "Corregido según su respuesta" --nombre "Nombre Correcto"
python -m nevvera.derechos resolver 13 "El correo es el canal de alertas del local" --acoger telefono
python -m nevvera.derechos rechazar 14 "Fundamento"
```

En la bitácora, las acciones del operador figuran como "Nevvera (operador de la plataforma)". No pedir copias del carnet ni el RUT: Nevvera no guarda esos datos.

## 6. Datos y privacidad

- `solicitud_derecho.detalle` guarda en JSON lo que pide el titular y `resolucion` el resultado.
- `solicitud_evento` guarda el historial.
- La bandeja del dueño recibe solo los datos del titular necesarios para decidir: nombre, rol, estado del acceso y, según el derecho, el nombre registrado, si hay teléfono o correo, o qué canales recibe hoy. No recibe el correo ni el teléfono.
- Al seudonimizar a una persona se borran de sus solicitudes los valores pedidos y los textos que ella escribió. Se conservan el tipo, el alcance, los estados y la respuesta.
- Los correos de aviso se envían en segundo plano. Si fallan, el registro del servidor no incluye el destino.
- Toda solicitud exige una sesión autenticada (con verificación en dos pasos para los dueños fuera de la demostración). No hay otra verificación de identidad.

## 7. Limitaciones conocidas

| Limitación | Qué decidir o hacer |
|---|---|
| Sin bandeja web para el operador: se usa la línea de comandos | Crear un rol de operador en el panel requiere definir quién lo ejerce y con qué controles |
| Portabilidad y bloqueo no implementados | Portabilidad: exportar el informe de acceso en JSON. Bloqueo: suspender la membresía sin terminarla |
| Supresión de la cuenta completa (todos los locales) | Hoy se pide local por local. Definir quién la atiende si la persona trabaja en locales de distintos comercios |
| La resolución escrita por el responsable puede contener datos personales y no se depura al seudonimizar | Advertirlo junto al campo o depurarla con revisión humana |
| Las solicitudes antiguas, anteriores al formulario detallado, no dicen qué dato corregir | La migración 0012 las marca como "Otro dato" para que el responsable pida antecedentes |
| Plazos legales de conservación de alertas y bitácora | Pendiente de la decisión descrita en la brecha B5 de `cumplimiento_ley_21719.md` |
| El cumplimiento no depende solo de estos formularios | La política de privacidad, los contratos con el comercio y los proveedores, y el procedimiento ante vulneraciones están fuera del software |
