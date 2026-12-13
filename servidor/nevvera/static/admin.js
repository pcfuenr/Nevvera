// Administración del local, personas con acceso y verificación en dos pasos.
function cambioLocalHtml(y) {
  if (!y.locales || y.locales.length < 2) return '';
  return '<section class="card"><label class="mut" for="elegir-local">Local que estás viendo</label><select class="campo" id="elegir-local" onchange="cambiarLocal(+this.value)">' +
    y.locales.map(l => '<option value="' + l.id + '"' + (l.id === y.local_id ? ' selected' : '') + '>' + esc(l.nombre) + ' (' + esc(l.rol_texto) + ')</option>').join('') + '</select></section>';
}
async function cambiarLocal(id) { try { await api('/auth/local', {method:'POST', body:JSON.stringify({local_id:id})}); S.yo = await api('/yo'); await refrescar(); render(); toast('Local cambiado'); } catch(e){ toast(e.message); } }
async function personasHtml() {
  const lista = S.miembros = await api('/miembros').catch(() => []);
  const solicitudes = S.solicitudesPendientes = await api('/derechos/pendientes');
  const horario = m => m.horario_desde ? ' · ' + m.horario_desde + ' a ' + m.horario_hasta + (m.de_turno ? ' · de turno ahora' : '') : '';
  const fila = m => '<div class="row" style="padding:4px 0"><span>' + esc(m.nombre) + ' <span class="mut">' + esc(m.rol_texto) + horario(m) + (m.telefono ? ' · ' + esc(m.telefono) : ' · sin teléfono') + '</span></span>' +
    '<span style="display:flex;gap:6px">' + (m.activa ? '<button class="btn sm sec" onclick="editarTelefonoMiembro(' + m.id + ')">Teléfono</button>' : '') +
    (m.activa ? (m.rol === 'dueno' ? '' : '<button class="btn sm sec" onclick="revocarMiembro(' + m.id + ')">Quitar acceso</button>') : '<span class="mut">Sin acceso</span>') + '</span></div>' +
    (m.activa && m.rol === 'encargado' ? '<details class="technical"><summary>Cambiar horario de ' + esc(m.nombre) + '</summary>' +
      camposHorario('hr-' + m.id, m.horario_desde, m.horario_hasta) + '<button class="btn sm" onclick="guardarHorario(' + m.id + ')">Guardar horario</button></details>' : '');
  const solicitud = solicitudBandejaHtml;
  return '<details class="card"><summary>Personas con acceso al local</summary>' + lista.map(fila).join('') +
    '<p class="mut">Quitar el acceso no borra a la persona de la bitácora: sus acciones pasadas siguen registradas con su nombre.</p>' +
    '<div class="subsec"><h2 class="titulo">Dar acceso a otra persona</h2><label class="mut field-lbl" for="mb-nombre">Nombre</label><input class="campo" id="mb-nombre" maxlength="60">' +
    '<label class="mut field-lbl" for="mb-rol">Rol</label><select class="campo" id="mb-rol" onchange="document.getElementById(\'mb-turno-c\').hidden=this.value!==\'encargado\'"><option value="encargado">Encargado (confirma alertas)</option><option value="lectura">Lectura (solo mira)</option></select>' +
    '<div id="mb-turno-c">' + camposHorario('mb', '08:00', '20:00') + '</div>' +
    '<label class="mut field-lbl" for="mb-correo">Correo para los avisos (opcional)</label><input class="campo" id="mb-correo" type="email" maxlength="120">' +
    '<label class="mut field-lbl" for="mb-telefono">Teléfono para WhatsApp y SMS (opcional)</label><input class="campo" id="mb-telefono" inputmode="tel" maxlength="32" placeholder="+56912345678">' +
    '<button class="btn" onclick="agregarMiembro()">Crear acceso</button></div></details>' +
    '<details class="card"><summary>Solicitudes de datos (' + solicitudes.length + ' pendientes)</summary>' +
    (solicitudes.length ? solicitudes.map(solicitud).join('') : '<p class="mut">No hay solicitudes pendientes.</p>') + '</details>' +
    (S.nuevaClave ? '<section class="card"><h2 class="titulo">Clave de ' + esc(S.nuevaClave.nombre) + '</h2><p class="mut">Entrégala en persona. Solo se muestra una vez.</p><input class="campo" readonly aria-label="Clave de acceso nueva" value="' + esc(S.nuevaClave.clave) + '"><button class="btn sm sec" onclick="S.nuevaClave=null;render()">Ya la entregué</button></section>' : '');
}
// Horario de un encargado: recibe los avisos en su horario y los escalamientos fuera de él. Puede cruzar la medianoche.
function camposHorario(id, desde, hasta) {
  return '<div class="row" style="justify-content:flex-start;gap:8px"><span><label class="mut" for="' + id + '-desde">Horario desde</label><input class="campo" type="time" id="' + id + '-desde" value="' + esc(desde || '') + '"></span>' +
    '<span><label class="mut" for="' + id + '-hasta">hasta</label><input class="campo" type="time" id="' + id + '-hasta" value="' + esc(hasta || '') + '"></span></div>' +
    '<p class="mut" style="margin-top:0">Recibe los avisos en este horario. También recibe las alertas que comenzaron fuera de su horario y nadie confirmó a tiempo. Si termina antes de empezar, cruza la medianoche (por ejemplo 20:00 a 08:00).</p>';
}
const valorHorario = id => ({horario_desde: document.getElementById(id + '-desde').value || null, horario_hasta: document.getElementById(id + '-hasta').value || null});
async function guardarHorario(id) {
  try { await api('/miembros/' + id + '/horario', {method:'PUT', body:JSON.stringify(valorHorario('hr-' + id))}); render(); toast('Horario guardado'); }
  catch(e){ toast(e.message); }
}
async function agregarMiembro() {
  const rol = document.getElementById('mb-rol').value;
  try { S.nuevaClave = await api('/miembros', {method:'POST', body:JSON.stringify({nombre:document.getElementById('mb-nombre').value, rol,
      ...(rol === 'encargado' ? valorHorario('mb') : {}), correo: document.getElementById('mb-correo').value || null,
      telefono: document.getElementById('mb-telefono').value || null})});
    render(); toast('Acceso creado');
  } catch(e){ toast(e.message); }
}
async function revocarMiembro(id) {
  const m = (S.miembros || []).find(x => x.id === id);
  if (!m || !confirm('¿Quitar el acceso de ' + m.nombre + ' a este local?')) return;
  try { await api('/miembros/' + id + '/revocar', {method:'POST'}); render(); toast('Acceso quitado'); } catch(e){ toast(e.message); }
}
// Bandeja de solicitudes de datos del local. Solo llegan las del personal: las del dueño las atiende Nevvera.
// Resolver ejecuta lo pedido (o exige describir la corrección); el servidor valida todo (nevvera/derechos.py).
function solicitudBandejaHtml(q) {
  const aviso = q.plazo_vencido ? '<p class="c-bad">Plazo de 30 días vencido: requiere atención.</p>'
    : q.aviso_plazo ? '<p class="c-warn">Quedan ' + Math.max(0, 30 - q.dias_abierta) + ' días del plazo de 30 días.</p>' : '';
  const r = q.datos_relevantes || {}, abierta = q.estado === 'recibida' || q.estado === 'en_revision';
  const sinDatos = q.tipo === 'rectificacion' && q.seudonimizada;
  let contexto = '';
  if (q.tipo === 'supresion') contexto = 'Hoy tiene ' + (r.tiene_telefono ? 'teléfono' : 'sin teléfono') + ' y ' + (r.tiene_correo ? 'correo' : 'sin correo') + ' registrados.';
  if (q.tipo === 'oposicion') contexto = 'Hoy recibe: ' + ([r.whatsapp && 'WhatsApp', r.sms && 'SMS', r.correo && 'correo'].filter(Boolean).join(', ') || 'ningún aviso') + '.';
  let accion = '';
  if (q.estado === 'antecedentes') accion = '<p class="mut">Esperando antecedentes del titular: «' + esc(q.antecedentes_pedidos || '') + '». Puede rechazarla si no llegan.</p>';
  else if (sinDatos) accion = '<p class="mut">Los datos de esta persona ya se borraron tras su baja, así que no se pueden corregir. Rechace la solicitud indicando ese motivo.</p>';
  else if (q.tipo === 'rectificacion' && q.campo === 'nombre') accion =
    '<label class="mut field-lbl" for="derecho-nombre-' + q.id + '">Nombre a registrar</label><input class="campo" id="derecho-nombre-' + q.id + '" maxlength="60" value="' + esc(q.detalle.valor_correcto || '') + '">' +
    areaTexto('derecho-res-' + q.id, 'Nota para el titular (opcional)', 850) + '<button class="btn sm" onclick="resolverDerecho(' + q.id + ')">Aplicar corrección y resolver</button>';
  else if (q.tipo === 'rectificacion') accion =
    '<p class="mut">Haga la corrección donde corresponda (por ejemplo, el horario en Personas con acceso) y descríbala aquí.</p>' +
    '<label class="mut field-lbl" for="derecho-nombre-' + q.id + '">Nombre corregido (solo si corresponde)</label><input class="campo" id="derecho-nombre-' + q.id + '" maxlength="60">' +
    areaTexto('derecho-res-' + q.id, 'Corrección realizada (obligatorio)', 850) + '<button class="btn sm" onclick="resolverDerecho(' + q.id + ')">Registrar corrección y resolver</button>';
  else {
    const lista = q.tipo === 'supresion' ? q.detalle.alcances || [] : q.detalle.tratamientos || [];
    const ayuda = Object.fromEntries((q.tipo === 'supresion' ? ALCANCES : TRATAMIENTOS).map(x => [x[0], x]));
    accion = '<p class="mut">Marque lo que acoge. Se ejecuta al resolver; si no acoge todo, explique por qué.</p>' +
      lista.map(k => casilla('acoger-' + q.id, k, esc(ayuda[k] ? ayuda[k][1] : k), esc(ayuda[k] ? ayuda[k][2] : ''), true)).join('') +
      areaTexto('derecho-res-' + q.id, 'Resolución para el titular (obligatoria si no acoge todo)', 850) +
      '<button class="btn sm" onclick="resolverDerecho(' + q.id + ')">Ejecutar y resolver</button>';
  }
  const botones = (q.estado === 'recibida' ? '<button class="btn sm sec" onclick="moverDerecho(' + q.id + ',\'revisar\')">Tomar en revisión</button>' : '') +
    (abierta ? '<button class="btn sm sec" onclick="pedirAntecedentes(' + q.id + ')">Pedir antecedentes</button>' : '') +
    '<button class="btn sm sec" onclick="rechazarDerecho(' + q.id + ')">Rechazar con fundamento</button>';
  return '<div class="card"><div class="row"><b>' + esc(q.tipo_texto) + ' · N.º ' + q.id + '</b>' + estadoPill(q) + '</div>' +
    '<p class="mut">' + esc(q.nombre) + ' · ' + esc(q.rol_texto) + ' · ' + (q.activa ? 'acceso activo' : 'sin acceso activo') + ' · recibida el ' + fecha(q.ts) + '</p>' +
    aviso + resumenDetalle(q) + (contexto ? '<p class="mut">' + contexto + '</p>' : '') + accion +
    '<div class="row" style="justify-content:flex-start;gap:8px;flex-wrap:wrap;margin-top:12px">' + botones + '</div>' + historialHtml(q) + '</div>';
}
async function moverDerecho(id, accion, cuerpo) {
  try {
    await api('/derechos/' + id + '/' + accion, {method: 'POST', body: JSON.stringify(cuerpo || {})});
    await render(true, true);
    toast({revisar: 'Solicitud en revisión', antecedentes: 'Antecedentes pedidos al titular', resolver: 'Solicitud resuelta', rechazar: 'Solicitud rechazada'}[accion]);
  } catch (e) { toast(e.message); }
}
function resolverDerecho(id) {
  const q = (S.solicitudesPendientes || []).find(x => x.id === id);
  const datos = {resolucion: valor('derecho-res-' + id) || null};
  if (q && q.tipo === 'rectificacion') datos.nombre = valor('derecho-nombre-' + id) || null;
  else {
    datos.acoger = marcados('acoger-' + id);
    if (!datos.acoger.length) { toast('Si no acoge nada, rechace la solicitud con su fundamento'); return; }
    if (datos.acoger.includes('acceso_local') && !confirm('Se quitará el acceso de esta persona a este local. ¿Continuar?')) return;
  }
  moverDerecho(id, 'resolver', datos);
}
function pedirAntecedentes(id) {
  const texto = prompt('¿Qué antecedentes necesita del titular? (máximo 500 caracteres)');
  if (texto === null) return;
  if (!texto.trim()) { toast('Indique qué antecedentes necesita'); return; }
  if (texto.trim().length > 500) { toast('El texto no puede superar 500 caracteres'); return; }
  moverDerecho(id, 'antecedentes', {texto: texto.trim()});
}
function rechazarDerecho(id) {
  const motivo = prompt('Fundamento del rechazo (obligatorio, máximo 500 caracteres). El titular lo verá:');
  if (motivo === null) return;
  if (!motivo.trim()) { toast('El fundamento del rechazo es obligatorio'); return; }
  if (motivo.trim().length > 500) { toast('El fundamento no puede superar 500 caracteres'); return; }
  moverDerecho(id, 'rechazar', {motivo: motivo.trim()});
}
function seguridadHtml(y) {
  return '<section class="card"><h2 class="titulo">Seguridad de la cuenta</h2>' + (y.dos_pasos ? '<p class="mut">Verificación en dos pasos activada.</p>' :
    '<p class="mut">Protege tu acceso con una aplicación de autenticación.</p><button class="btn sm sec" onclick="prepararDosPasos()">Configurar verificación</button>' +
    (S.totp ? '<p class="mut">Escanea este código con tu aplicación de autenticación (Google o Microsoft Authenticator). Luego escribe el código de 6 dígitos que muestra. La configuración vence en 10 minutos.</p>' +
      (S.totp.qr_svg ? '<div class="qr">' + S.totp.qr_svg + '</div>' : '') +
      '<p class="mut">¿No puedes escanearlo? Ingresa esta clave a mano:</p><p><code class="hash">' + esc(S.totp.secreto) + '</code></p><label class="mut" for="codigo-activar">Código de 6 dígitos</label><input class="campo" id="codigo-activar" inputmode="numeric" maxlength="6" autocomplete="one-time-code"><button class="btn" onclick="activarDosPasos()">Activar</button>' : '')) + '</section>';
}
async function prepararDosPasos() { try { S.totp = await api('/auth/totp/preparar',{method:'POST'}); render(true); } catch(e){toast(e.message);} }
async function activarDosPasos() {
  try { const r = await fetch('/api/auth/totp/activar',{method:'POST',headers:{'content-type':'application/json','x-api-key':localStorage.getItem(CLAVE)},body:JSON.stringify({codigo:document.getElementById('codigo-activar').value})});
    const d=await r.json(); if(!r.ok) throw new Error(d.detail); localStorage.setItem(CLAVE,d.token); S.totp=null; S.yo=await api('/yo'); await refrescar(); render(); toast('Verificación activada');
  } catch(e){toast(e.message);}
}
function camposRegla(id,tipo,limite,tolerancia) {
  const recomendado=tipo==='congelador'?-18:5;
  return '<div class="rule-fields"><label>Límite máximo (°C)<input class="campo" type="number" id="'+id+'-lim" min="-30" max="40" step="0.1" required value="'+limite+'"></label><label>Tolerancia (min)<input class="campo" type="number" id="'+id+'-tol" min="1" max="60" required value="'+tolerancia+'"></label></div><p class="mut">Referencia para este tipo: '+recomendado+' °C. La tolerancia evita alertar por aperturas breves.</p><label class="sw"><span>Acepto un límite menos exigente que la referencia, si lo elijo.</span><input type="checkbox" id="'+id+'-aceptar"></label>';
}
function reglaForm(id) { return {limite_c:+document.getElementById(id+'-lim').value,tolerancia_min:+document.getElementById(id+'-tol').value,aceptar_menos_exigente:document.getElementById(id+'-aceptar').checked}; }
// Señala en el formulario el campo vacío o fuera de rango antes de enviarlo.
const camposValidos = (...ids) => ids.every(id => document.getElementById(id).reportValidity());
function datosOperacionHtml(datos) {
  if (!datos || datos.local_id !== S.yo?.local_id) return '<p class="mut">Esperando datos del local.</p>';
  const latencia = datos.latencia_media_ms === null ? 'Sin lotes exitosos' : fmt(datos.latencia_media_ms, 1) + 'ms';
  return '<p class="mut">Últimos ' + fmt(datos.ventana_s, 0) + 's. La latencia corresponde a los lotes exitosos.</p>' +
    '<div class="row"><span>Lecturas por segundo</span><b class="num">' + fmt(datos.lecturas_por_s, 2) + '</b></div>' +
    '<div class="row"><span>Latencia media</span><b class="num">' + latencia + '</b></div>' +
    '<div class="row"><span>Lotes con error</span><b class="num">' + fmt(datos.errores, 0) + '</b></div>';
}
function operacionHtml(datos) {
  return '<section class="card" aria-labelledby="titulo-operacion"><h2 class="titulo" id="titulo-operacion">Operación de ingesta</h2>' +
    '<div id="datos-operacion">' + datosOperacionHtml(datos) + '</div></section>';
}
function actualizarOperacion() {
  const bloque = document.getElementById('datos-operacion');
  if (bloque && S.yo?.rol === 'dueno') bloque.innerHTML = datosOperacionHtml(S.estado?.operacion);
}
function administracionHtml(e) {
  return '<details class="card"><summary>Nombre de este local</summary>' +
    '<p class="mut">Cambia el nombre visible de este local en el panel y los reportes.</p>' +
    '<label for="nombre-local" class="mut field-lbl">Nombre actual</label><div class="inline-form"><input id="nombre-local" class="campo" maxlength="80" value="' + esc(e.local) + '"><button class="btn sm" onclick="guardarLocal()">Guardar nombre</button></div></details>' +
    '<details class="card"><summary>Agregar equipo y sensor</summary>' +
    '<p class="mut">Se agregará a <b>' + esc(e.local) + '</b>. Al crearlo se generará la clave para configurar su sensor.</p>' +
    '<label for="nuevo-nombre" class="mut field-lbl">Nombre del equipo</label><input id="nuevo-nombre" class="campo" maxlength="80" required placeholder="Ej. Congelador de bodega">' +
    '<label for="nuevo-tipo" class="mut field-lbl">Tipo</label><select id="nuevo-tipo" class="campo" onchange="document.getElementById(\'nueva-regla\').innerHTML=camposRegla(\'nuevo\',this.value,this.value===\'congelador\'?-18:5,15)"><option value="camara">Cámara refrigerada</option><option value="vitrina">Vitrina refrigerada</option><option value="congelador">Congelador</option></select>' +
    '<div id="nueva-regla">' + camposRegla('nuevo','camara',5,15) + '</div>' +
    '<button class="btn" onclick="crearEquipo()">Agregar equipo y generar clave del sensor</button></details>' +
    '<details class="card"><summary>Crear otro local</summary>' +
    '<p class="mut">Crea un local aparte, con sus propios equipos, personas y alertas. Usted queda como dueño.</p>' +
    '<label for="nuevo-local-nombre" class="mut field-lbl">Nombre del nuevo local</label><div class="inline-form"><input id="nuevo-local-nombre" class="campo" maxlength="80" required placeholder="Ej. Carnicería Centro"><button class="btn sm sec" onclick="crearLocal()">Crear local</button></div></details>' +
    (S.nuevoNodo ? '<section id="credencial-nodo" class="card"><h2 class="titulo">Configurar el sensor de ' + esc(S.nuevoNodo.nombre || ('equipo #' + S.nuevoNodo.id)) + '</h2><p class="mut">Copia esta clave en TOKEN_NODO del firmware del sensor. Solo se muestra una vez: al cerrar sesión deja de estar visible.</p><input class="campo" type="password" readonly aria-label="Clave del sensor" value="'+esc(S.nuevoNodo.token_nodo)+'"><button class="btn sm sec" onclick="copiarTokenNodo()">Copiar clave</button><button class="btn sm sec" onclick="S.nuevoNodo=null;render()">Ya la guardé</button></section>' : '');
}
async function copiarTokenNodo(){try{await navigator.clipboard.writeText(S.nuevoNodo.token_nodo);toast('Clave copiada');}catch(e){toast('Selecciona y copia la clave desde el campo.');}}
async function guardarLocal(){try{await api('/local',{method:'PUT',body:JSON.stringify({nombre:document.getElementById('nombre-local').value})});await refrescar();render();toast('Nombre actualizado');}catch(e){toast(e.message);}}
async function crearLocal(){if(!camposValidos('nuevo-local-nombre'))return;try{await api('/locales',{method:'POST',body:JSON.stringify({nombre:document.getElementById('nuevo-local-nombre').value})});S.yo=await api('/yo');await refrescar();render();toast('Local creado y seleccionado');}catch(e){toast(e.message);}}
async function crearEquipo(){if(!camposValidos('nuevo-nombre','nuevo-lim','nuevo-tol'))return;try{S.nuevoNodo=await api('/equipos',{method:'POST',body:JSON.stringify({...reglaForm('nuevo'),nombre:document.getElementById('nuevo-nombre').value,tipo:document.getElementById('nuevo-tipo').value})});await refrescar();render();toast('Equipo creado. Configura su sensor con la clave.');}catch(e){toast(e.message);}}
async function renombrarEquipo(id){if(!camposValidos('eq-'+id+'-nombre'))return;try{await api('/equipos/'+id+'/nombre',{method:'PUT',body:JSON.stringify({nombre:document.getElementById('eq-'+id+'-nombre').value})});await refrescar();render();toast('Nombre del equipo guardado');}catch(e){toast(e.message);}}
async function guardarRegla(id){if(!camposValidos('eq-'+id+'-lim','eq-'+id+'-tol'))return;try{await api('/equipos/'+id+'/regla',{method:'PUT',body:JSON.stringify(reglaForm('eq-'+id))});await refrescar();render();toast('Regla guardada');}catch(e){toast(e.message);}}
// Dueño y encargado pueden pausar y reanudar; rotar token, eliminar y cambiar la regla son solo del dueño.
const botonPausa = q => q.pausado ? '<button class="btn sm sec" onclick="cambiarEquipo(' + q.id + ',\'reanudar\')">Reanudar</button>'
  : '<button class="btn sm sec" onclick="cambiarEquipo(' + q.id + ',\'pausar\')">Pausar</button>';
const textoPausa = q => '<p class="mut">' + (q.pausado ? 'En pausa: guarda las lecturas, pero no avisa.' : 'En pausa no avisa, aunque la temperatura suba o el sensor se desconecte.') + '</p>';
function accionesEquipo(q) {
  return ' ' + botonPausa(q) + ' <button class="btn sm sec" onclick="rotarTokenNodo(' + q.id + ')">Cambiar clave del sensor</button>' +
    ' <button class="btn sm sec" onclick="cambiarEquipo(' + q.id + ',\'eliminar\')">Eliminar</button>' + textoPausa(q);
}
function pausaEncargado(e) {
  return e.equipos.map(q => '<div class="row" style="padding:4px 0"><span>' + esc(q.nombre) + (q.pausado ? ' · <span class="mut">en pausa</span>' : '') + '</span>' + botonPausa(q) + '</div>').join('') +
    '<p class="mut">Pause un equipo durante una limpieza o una mantención: guarda las lecturas, pero no avisa hasta reanudarlo. Queda en la bitácora. Un equipo con una alerta abierta solo lo puede pausar el dueño.</p>';
}
async function rotarTokenNodo(id) {
  const q = eqDe(id);
  if (!q) { render(); toast('Ese equipo ya no está en el local'); return; }
  if (!confirm('¿Cambiar la clave del sensor de ' + q.nombre + '? La clave anterior dejará de funcionar de inmediato y deberá cargar la nueva en el sensor.')) return;
  try {
    S.nuevoNodo = await api('/equipos/' + id + '/rotar-token', {method: 'POST'});
    await refrescar(); await render();
    document.getElementById('credencial-nodo')?.scrollIntoView({behavior: 'smooth', block: 'nearest'});
    toast('Clave cambiada. Cargue la nueva en el sensor.');
  } catch (e) { toast(e.message); }
}
async function cambiarEquipo(id, accion) {
  const q = eqDe(id);
  if (!q) { render(); toast('Ese equipo ya no está en el local'); return; }
  if (accion === 'pausar' && !confirm('¿Pausar ' + q.nombre + '? No recibirá avisos de este equipo hasta reanudarlo y se cerrarán sus alertas abiertas.')) return;
  if (accion === 'eliminar' && !confirm('¿Eliminar ' + q.nombre + '? Su nodo dejará de funcionar y no se puede deshacer. El historial se conserva en los reportes.')) return;
  try {
    await api('/equipos/' + id + '/' + accion, {method: 'POST'});
    if (accion === 'eliminar' && S.nuevoNodo && S.nuevoNodo.id === id) S.nuevoNodo = null;
    await refrescar(); render();
    toast({pausar: 'Equipo pausado', reanudar: 'Equipo reanudado', eliminar: 'Equipo eliminado'}[accion]);
  } catch (e) { toast(e.message); }
}
async function editarTelefonoMiembro(id) {
  const m = (S.miembros || []).find(x => x.id === id);
  if (!m) return;
  const telefono = prompt('Teléfono para WhatsApp y SMS (+569...; vacío para retirar):', m.telefono || '');
  if (telefono === null) return;
  try {
    await api('/miembros/' + id + '/telefono', {method:'POST', body:JSON.stringify({telefono})});
    await render(); toast(telefono.trim() ? 'Teléfono actualizado' : 'Teléfono retirado');
  } catch(e) { toast(e.message); }
}
