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
  const fila = m => '<div class="row" style="padding:4px 0"><span>' + esc(m.nombre) + ' <span class="mut">' + esc(m.rol_texto) + horario(m) + '</span></span>' +
    (m.activa ? (m.rol === 'dueno' ? '' : '<button class="btn sm sec" onclick="revocarMiembro(' + m.id + ')">Quitar acceso</button>') : '<span class="mut">Sin acceso</span>') + '</div>' +
    (m.activa && m.rol === 'encargado' ? '<details class="technical"><summary>Cambiar horario de ' + esc(m.nombre) + '</summary>' +
      camposHorario('hr-' + m.id, m.horario_desde, m.horario_hasta) + '<button class="btn sm" onclick="guardarHorario(' + m.id + ')">Guardar horario</button></details>' : '');
  const solicitud = q => {
    const aviso = q.plazo_vencido ? '<p class="mut">Plazo de 30 días vencido; requiere atención.</p>'
      : q.aviso_plazo ? '<p class="mut">Aviso: quedan ' + Math.max(0, 30 - q.dias_abierta) + ' días del plazo de 30 días.</p>' : '';
    const sinDatos = q.tipo === 'rectificacion' && q.seudonimizada;
    const accion = sinDatos ? '<p class="mut">Los datos de esta persona ya se borraron tras su baja, así que no se pueden corregir. Rechace la solicitud para cerrarla.</p>'
      : q.tipo === 'rectificacion'
      ? '<label class="mut" for="derecho-nombre-' + q.id + '">Nombre corregido</label><input class="campo" id="derecho-nombre-' + q.id + '" maxlength="60" value="' + esc(q.nombre) + '">' +
        '<label class="mut" for="derecho-correo-' + q.id + '">Correo corregido (vacío para quitarlo)</label><input class="campo" id="derecho-correo-' + q.id + '" type="email" maxlength="120" value="' + esc(q.correo || '') + '">' +
        '<button class="btn sm" onclick="resolverDerecho(' + q.id + ',\'rectificacion\')">Guardar rectificación</button>'
      : q.tipo === 'supresion'
        ? '<p class="mut">Se quitará el acceso a este local. El historial se conservará y la seudonimización seguirá el plazo de baja existente.</p>' +
          '<button class="btn sm sec" onclick="resolverDerecho(' + q.id + ',\'supresion\')">Revocar acceso y resolver</button>'
        : '<p class="mut">Se retirará el consentimiento para avisos de WhatsApp en todos los locales de esta cuenta.</p>' +
          '<button class="btn sm sec" onclick="resolverDerecho(' + q.id + ',\'oposicion\')">Retirar WhatsApp y resolver</button>';
    const rechazo = sinDatos || q.tipo === 'supresion' || q.tipo === 'oposicion'
      ? '<button class="btn sm sec" onclick="rechazarDerecho(' + q.id + ')">Rechazar solicitud</button>' : '';
    return '<div class="card"><div class="row"><b>' + esc(({rectificacion:'Rectificación',supresion:'Supresión',oposicion:'Oposición'})[q.tipo] || q.tipo) +
      '</b><span class="mut">' + fecha(q.ts) + '</span></div><p class="mut">Persona: ' + esc(q.nombre) + ' · ' +
      (q.activa ? 'acceso activo' : 'sin acceso activo') + '</p>' + aviso + accion + rechazo + '</div>';
  };
  return '<details class="card"><summary>Personas con acceso al local</summary>' + lista.map(fila).join('') +
    '<p class="mut">Quitar el acceso no borra a la persona de la bitácora: sus acciones pasadas siguen registradas con su nombre.</p>' +
    '<h2 class="titulo">Dar acceso</h2><label class="mut" for="mb-nombre">Nombre</label><input class="campo" id="mb-nombre" maxlength="60">' +
    '<label class="mut" for="mb-rol">Rol</label><select class="campo" id="mb-rol" onchange="document.getElementById(\'mb-turno-c\').hidden=this.value!==\'encargado\'"><option value="encargado">Encargado (confirma alertas)</option><option value="lectura">Lectura (solo mira)</option></select>' +
    '<div id="mb-turno-c">' + camposHorario('mb', '08:00', '20:00') + '</div>' +
    '<label class="mut" for="mb-correo">Correo para los avisos (opcional)</label><input class="campo" id="mb-correo" type="email" maxlength="120">' +
    '<button class="btn" onclick="agregarMiembro()">Crear acceso</button></details>' +
    '<details class="card"><summary>Solicitudes de datos (' + solicitudes.length + ' pendientes)</summary>' +
    (solicitudes.length ? solicitudes.map(solicitud).join('') : '<p class="mut">No hay solicitudes pendientes.</p>') + '</details>' +
    (S.nuevaClave ? '<section class="card"><h2 class="titulo">Clave de ' + esc(S.nuevaClave.nombre) + '</h2><p class="mut">Entrégala en persona. Solo se muestra una vez.</p><input class="campo" readonly aria-label="Clave de acceso nueva" value="' + esc(S.nuevaClave.clave) + '"><button class="btn sm sec" onclick="S.nuevaClave=null;render()">Ya la entregué</button></section>' : '');
}
// Horario de un encargado: recibe los avisos en su horario y los escalamientos fuera de él. Puede cruzar la medianoche.
function camposHorario(id, desde, hasta) {
  return '<div class="row" style="justify-content:flex-start;gap:8px"><span><label class="mut" for="' + id + '-desde">Horario desde</label><input class="campo" type="time" id="' + id + '-desde" value="' + esc(desde || '') + '"></span>' +
    '<span><label class="mut" for="' + id + '-hasta">hasta</label><input class="campo" type="time" id="' + id + '-hasta" value="' + esc(hasta || '') + '"></span></div>' +
    '<p class="mut" style="margin-top:0">Recibe los avisos en este horario. Fuera de él solo le llegan las alertas que nadie confirmó a tiempo. Si termina antes de empezar, cruza la medianoche (por ejemplo 20:00 a 08:00).</p>';
}
const valorHorario = id => ({horario_desde: document.getElementById(id + '-desde').value || null, horario_hasta: document.getElementById(id + '-hasta').value || null});
async function guardarHorario(id) {
  try { await api('/miembros/' + id + '/horario', {method:'PUT', body:JSON.stringify(valorHorario('hr-' + id))}); render(); toast('Horario guardado'); }
  catch(e){ toast(e.message); }
}
async function agregarMiembro() {
  const rol = document.getElementById('mb-rol').value;
  try { S.nuevaClave = await api('/miembros', {method:'POST', body:JSON.stringify({nombre:document.getElementById('mb-nombre').value, rol,
      ...(rol === 'encargado' ? valorHorario('mb') : {}), correo: document.getElementById('mb-correo').value || null})});
    render(); toast('Acceso creado');
  } catch(e){ toast(e.message); }
}
async function revocarMiembro(id) {
  const m = (S.miembros || []).find(x => x.id === id);
  if (!m || !confirm('¿Quitar el acceso de ' + m.nombre + ' a este local?')) return;
  try { await api('/miembros/' + id + '/revocar', {method:'POST'}); render(); toast('Acceso quitado'); } catch(e){ toast(e.message); }
}
async function resolverDerecho(id, tipo) {
  const datos = {};
  if (tipo === 'rectificacion') {
    datos.nombre = document.getElementById('derecho-nombre-' + id).value;
    datos.correo = document.getElementById('derecho-correo-' + id).value;
  } else if (tipo === 'supresion' && !confirm('Se revocará el acceso de esta persona a este local. ¿Continuar?')) return;
  try {
    await api('/derechos/' + id + '/resolver', {method:'POST', body:JSON.stringify(datos)});
    await render();
    toast('Solicitud de ' + tipo + ' resuelta');
  } catch(e) { toast(e.message); }
}
async function rechazarDerecho(id) {
  const motivo = prompt('Indique el motivo del rechazo (obligatorio, máximo 500 caracteres):');
  if (motivo === null) return;
  if (!motivo.trim()) { toast('El motivo del rechazo es obligatorio'); return; }
  if (motivo.trim().length > 500) { toast('El motivo no puede superar 500 caracteres'); return; }
  try {
    await api('/derechos/' + id + '/rechazar', {method:'POST', body:JSON.stringify({motivo})});
    await render();
    toast('Solicitud rechazada');
  } catch(e) { toast(e.message); }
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
function administracionHtml(e) {
  return '<details class="card"><summary>Administrar local y equipos</summary><label for="nombre-local" class="mut">Nombre del local</label><input id="nombre-local" class="campo" maxlength="80" value="'+esc(e.local)+'"><button class="btn sm sec" onclick="guardarLocal()">Guardar nombre</button><h2 class="titulo">Agregar equipo y nodo</h2><label for="nuevo-nombre" class="mut">Nombre del equipo</label><input id="nuevo-nombre" class="campo" maxlength="80" required placeholder="Ej. Congelador de bodega"><label for="nuevo-tipo" class="mut">Tipo</label><select id="nuevo-tipo" class="campo" onchange="document.getElementById(\'nueva-regla\').innerHTML=camposRegla(\'nuevo\',this.value,this.value===\'congelador\'?-18:5,15)"><option value="camara">Cámara refrigerada</option><option value="vitrina">Vitrina refrigerada</option><option value="congelador">Congelador</option></select><div id="nueva-regla">'+camposRegla('nuevo','camara',5,15)+'</div><button class="btn" onclick="crearEquipo()">Crear equipo y credencial del nodo</button></details>' +
    (S.nuevoNodo ? '<section class="card"><h2 class="titulo">Configurar el nodo del equipo #'+S.nuevoNodo.id+'</h2><p class="mut">Copia esta credencial en TOKEN_NODO del firmware. Solo se entrega una vez; al cerrar sesión deja de estar visible.</p><input class="campo" type="password" readonly aria-label="Credencial del nuevo nodo" value="'+esc(S.nuevoNodo.token_nodo)+'"><button class="btn sm sec" onclick="copiarTokenNodo()">Copiar credencial</button><button class="btn sm sec" onclick="S.nuevoNodo=null;render()">Ya la guardé</button></section>' : '');
}
async function copiarTokenNodo(){try{await navigator.clipboard.writeText(S.nuevoNodo.token_nodo);toast('Credencial copiada');}catch(e){toast('Selecciona y copia la credencial desde el campo.');}}
async function guardarLocal(){try{await api('/local',{method:'PUT',body:JSON.stringify({nombre:document.getElementById('nombre-local').value})});await refrescar();render();toast('Nombre actualizado');}catch(e){toast(e.message);}}
async function crearEquipo(){if(!camposValidos('nuevo-nombre','nuevo-lim','nuevo-tol'))return;try{S.nuevoNodo=await api('/equipos',{method:'POST',body:JSON.stringify({...reglaForm('nuevo'),nombre:document.getElementById('nuevo-nombre').value,tipo:document.getElementById('nuevo-tipo').value})});await refrescar();render();toast('Equipo creado. Configura su nodo con la credencial.');}catch(e){toast(e.message);}}
async function guardarRegla(id){if(!camposValidos('eq-'+id+'-lim','eq-'+id+'-tol'))return;try{await api('/equipos/'+id+'/regla',{method:'PUT',body:JSON.stringify(reglaForm('eq-'+id))});await refrescar();render();toast('Regla guardada');}catch(e){toast(e.message);}}
function accionesEquipo(q) {
  return ' ' + (q.pausado ? '<button class="btn sm sec" onclick="cambiarEquipo(' + q.id + ',\'reanudar\')">Reanudar</button>'
    : '<button class="btn sm sec" onclick="cambiarEquipo(' + q.id + ',\'pausar\')">Pausar</button>') +
    ' <button class="btn sm sec" onclick="cambiarEquipo(' + q.id + ',\'eliminar\')">Eliminar</button>' +
    '<p class="mut">' + (q.pausado ? 'En pausa: guarda las lecturas, pero no avisa.' : 'En pausa no avisa, aunque la temperatura suba o el nodo se desconecte.') + '</p>';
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
