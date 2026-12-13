const CLAVE = 'nevvera_clave';
const S = {yo: null, estado: null, solicitudes: [], solicitudesPendientes: [], misDatos: null, view: 'inicio', tab: 'inicio', off: 0, tras: 0, salud: null, conectado: true,
           alertaId: null, det: null, lect: null, serieA: null, abierta: null,
           eqSel: null, lectE: null, serie: null, rango: 24,
           cat: null, step: 1, causa: null, acc: [], nota: '', t0: null, conf: null, horasRep: 24, rangoRep: null, csv: ''};

// Utilidades
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const fmt = (n, d = 1) => Number(n).toFixed(d).replace('.', ',').replace(/^-/, '−');
const pad = n => String(n).padStart(2, '0');
const ahoraSrv = () => Date.now() / 1000 + S.off;
const hhmm = ts => { const d = new Date(ts * 1000); return pad(d.getHours()) + ':' + pad(d.getMinutes()); };
const fecha = ts => new Date(ts * 1000).toLocaleDateString('es-CL', {day: 'numeric', month: 'short'}) + ' · ' + hhmm(ts);
function dur(s) {
  s = Math.max(0, Math.round(s));
  if (s < 90) return s + ' s';
  const m = Math.round(s / 60); if (m < 90) return m + ' min';
  return Math.floor(m / 60) + ' h ' + (m % 60) + ' min';
}
const lista = a => a.length < 2 ? (a[0] || '') : a.slice(0, -1).join(', ') + ' y ' + a[a.length - 1];
const canales = cs => lista([...cs].sort((a, b) => (a === 'whatsapp' ? -1 : 1) - (b === 'whatsapp' ? -1 : 1)).map(c => c === 'whatsapp' ? 'WhatsApp' : c === 'sms' ? 'SMS' : 'correo'));
const iniciales = n => (n || '?').split(/\s+/).filter(Boolean).slice(0, 2).map(w => w[0].toUpperCase()).join('');
const eqDe = id => S.estado && S.estado.equipos.find(e => e.id === id);
const cargando = () => '<div class="vacio">Cargando…</div>';
const atras = (txt, fn) => '<button class="back" onclick="' + fn + '">‹ ' + txt + '</button>';
const ICONOS = {
  inicio: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  alertas: '<path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4"/>',
  historial: '<path d="M8 3h8l4 4v14H4V3h4M14 3v5h6M8 12h8M8 16h6"/>',
  local: '<path d="M3 10v11h18V10M2 10l2-7h16l2 7M2 10c0 3 5 3 5 0 0 3 5 3 5 0 0 3 5 3 5 0 0 3 5 3 5 0M9 21v-7h6v7"/>',
  sin_datos: '<path d="M3 3l18 18M2 8a16 16 0 0 1 3-2m4-2a16 16 0 0 1 13 4M5 12a11 11 0 0 1 4-2m5 0a11 11 0 0 1 5 2M8.5 16a6 6 0 0 1 7 0M12 20h.01"/>',
  excursion: '<path d="M9 14V5a3 3 0 0 1 6 0v9a5 5 0 1 1-6 0M12 8v10M18 5h3M18 9h3"/>',
  deriva: '<path d="M3 17l6-6 4 4 8-10M15 5h6v6"/>',
  arrow: '<path d="M5 12h14M14 7l5 5-5 5"/>'
};
const icono = nombre => '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + (ICONOS[nombre] || ICONOS.alertas) + '</svg>';

const ETQ = {excursion: 'ALERTA · FUERA DE RANGO', deriva: 'AVISO TEMPRANO · DERIVA', sin_datos: 'SIN DATOS'};
const CORTO = {excursion: 'Fuera de rango', deriva: 'Deriva', sin_datos: 'Sin datos'};
const TONO = {excursion: 'bad', deriva: 'warn', sin_datos: 'gray'};
const RANGO = {bad: 0, gray: 1, warn: 2, teal: 3, ok: 4};

async function api(ruta, op = {}) {
  const r = await fetch('/api' + ruta, {signal: AbortSignal.timeout(12000), ...op, headers: {'x-api-key': localStorage.getItem(CLAVE) || '', 'content-type': 'application/json', ...(op.headers || {})}});
  if (r.status === 401) { localStorage.removeItem(CLAVE); S.yo = null; render(); throw new Error('Sin acceso'); }
  if (!r.ok) { let d = ''; try { d = (await r.json()).detail; } catch (e) {} throw new Error(typeof d === 'string' && d ? d : 'Error ' + r.status); }
  return (r.headers.get('content-type') || '').includes('json') ? r.json() : r.text();
}
function toast(t) {
  const d = document.createElement('div'); d.className = 'toast'; d.setAttribute('role', 'status'); d.textContent = t;
  document.getElementById('app').appendChild(d); setTimeout(() => d.remove(), 3000);
}
const TABS = ['inicio', 'alertas', 'historial', 'local'];
let cuentaAbierta = false;
function go(v) {
  if (S.yo?.privacidad_requerida) v = 'privacidad';
  else if (S.yo?.requiere_dos_pasos) v = 'local';
  cuentaAbierta = false; S.view = v; if (TABS.includes(v)) S.tab = v; render(); document.getElementById('main').scrollTop = 0;
}

// Después de un cambio hay que pedir el estado de nuevo: si ya había una actualización en curso, trae datos viejos,
// así que se espera y se repite. La periódica simplemente se salta.
let actualizando = null;
async function refrescar(periodica) {
  if (periodica && actualizando) return;
  while (actualizando) await actualizando;
  if (S.yo?.privacidad_requerida || S.yo?.requiere_dos_pasos) return;   // el servidor respondería 403 a /estado
  let listo;
  actualizando = new Promise(r => { listo = r; });
  try { S.estado = await api('/estado'); S.off = S.estado.ahora - Date.now() / 1000; S.tras = Date.now(); S.conectado = true; }
  catch (e) { S.conectado = false; if (S.yo && ['inicio', 'equipo'].includes(S.view)) render(true); return; }
  finally { actualizando = null; listo(); pintarConexion(); }
  if (S.view === 'inicio' || S.view === 'equipo' || S.view === 'alertas') render(true);
  else {
    pintarNav();
    if (S.view === 'local') actualizarOperacion();
  }
}
function pintarConexion() {
  const aviso = document.getElementById('connection');
  const sinConexion = !navigator.onLine || !S.conectado || (S.tras && Date.now() - S.tras > 20000);
  aviso.hidden = !sinConexion || !S.yo;
  if (!aviso.hidden) aviso.textContent = (!navigator.onLine ? 'Sin conexión a internet.' : 'No se pudo actualizar el panel.') +
    (S.tras ? ' Mostrando los últimos datos recibidos a las ' + hhmm(S.tras / 1000) + '. Reintentando…' : ' Reintentando…');
}
window.addEventListener('offline', pintarConexion);
window.addEventListener('online', () => { if (S.yo) refrescar(true); });

// Estado de un equipo, tal como se muestra
function pillEq(q) {
  if (q.pausado) return ['gray', 'Pausado'];
  if (q.temp === null) return ['gray', 'Sin lecturas'];
  if (!vigente(q)) return ['gray', q.reportando ? 'Sin lectura reciente' : 'Sin datos'];
  if (q.temp > q.limite_c) return q.estado === 'excursion' ? ['bad', q.accion_ts ? 'Fuera de rango · acción registrada' : 'Fuera de rango'] : ['warn', 'Sobre el límite'];
  if (q.estado === 'sin_datos') return ['teal', 'Volvió a reportar'];
  if (q.estado === 'excursion') return ['warn', 'Verificando recuperación'];
  if (q.estado === 'deriva') return ['warn', 'Deriva'];
  return ['ok', 'Normal'];
}
const vigente = q => q.temp !== null && q.reportando && q.lectura_vigente !== false && q.ts <= ahoraSrv() && ahoraSrv() - q.ts < (q.vigencia_s || 300);
const tempTxt = q => vigente(q) ? fmt(q.temp) + ' °C' : '—';
const tempClase = q => q.pausado || !vigente(q) ? 'c-mut' : q.temp > q.limite_c ? (q.estado === 'excursion' ? 'c-bad' : 'c-warn') : '';
function subTxt(q) {
  if (q.pausado) return 'Sin avisos hasta reanudarlo';
  const lim = 'Límite ' + fmt(q.limite_c, 0) + ' °C';
  if (q.temp === null) return 'Aún no reporta';
  if (!vigente(q)) return 'Última lectura hace ' + dur(ahoraSrv() - q.ts) + (q.reportando ? ' · sincronizando historial' : ' · sin conexión');
  if (q.sobre_desde) return lim + ' · sobre el límite ' + dur(ahoraSrv() - q.sobre_desde);
  if (q.estado === 'deriva' && q.pendiente_c_dia) return lim + ' · sube ' + fmt(q.pendiente_c_dia) + ' °C por día';
  return lim + ' · hace ' + dur(q.ultima_hace_s + (Date.now() - S.tras) / 1000);
}
function tempGrande(q, extra) {
  if (!q) return '';
  const nota = vigente(q) ? 'límite ' + fmt(q.limite_c, 0) + ' °C · tolerancia ' + q.tolerancia_min + ' min'
    : q.temp === null ? 'sin lecturas todavía' : 'última lectura ' + fmt(q.temp) + ' °C a las ' + hhmm(q.ts);
  return '<div class="big"><span class="bt num ' + (extra || tempClase(q)) + '">' + tempTxt(q) + '</span><span class="bl">' + nota + '</span></div>';
}

// Ingreso
function vLogin() {
  let h = '<div class="login"><div class="brand">Nevvera</div><p class="mut">Monitoreo de la cadena de frío. Ingrese su clave de acceso.</p>' +
    '<label for="clave" class="mut">Clave de acceso</label><input class="campo" type="password" id="clave" autocomplete="off" onkeydown="if(event.key===\'Enter\')entrar(this.value)">' +
    '<label for="codigo-login" class="mut">Código de verificación (si está activado)</label><input id="codigo-login" class="campo" inputmode="numeric" autocomplete="one-time-code" maxlength="6" onkeydown="if(event.key===\'Enter\')entrar(document.getElementById(\'clave\').value)">' +
    '<button class="btn" onclick="entrar(document.getElementById(\'clave\').value)">Entrar</button>';
  if (S.salud && S.salud.demo) {
    h += '<h3 class="titulo" style="margin-top:28px">Modo demostración</h3><p class="mut">Claves de prueba. No usar en producción.</p>' +
      [['Dueño', 'dueno-demo'], ['Encargada de día', 'encargado1-demo'], ['Encargada de noche', 'encargado2-demo'], ['Solo lectura', 'lectura-demo']]
        .map(x => '<button class="btn sec" onclick="entrar(\'' + x[1] + '\')">' + x[0] + '</button>').join('');
  }
  return h + '</div>';
}
// Lo que se cargó de una persona no puede quedar en pantalla para la siguiente que entra en el mismo equipo (D17)
function olvidarDatosPersonales() { S.misDatos = null; S.solicitudes = []; S.solicitudesPendientes = []; S.miembros = []; S.informe = null; S.derecho = ''; }
async function entrar(clave) {
  try {
    const r = await fetch('/api/auth/sesion', {method:'POST', headers:{'content-type':'application/json'}, body:JSON.stringify({clave, codigo:document.getElementById('codigo-login')?.value || ''})});
    const d = await r.json(); if (!r.ok) throw new Error(d.detail || 'No se pudo ingresar');
    olvidarDatosPersonales(); localStorage.setItem(CLAVE,d.token); S.yo = await api('/yo');
    if (S.yo.requiere_dos_pasos) return go('local');
    await refrescar(); go('inicio');
  } catch (e) { toast(e.message); }
}
async function salir() { try { await api('/auth/salir',{method:'POST'}); } catch(e) {} cuentaAbierta = false; localStorage.removeItem(CLAVE); S.yo = null; S.estado = null; S.nuevoNodo = null; S.nuevaClave = null; S.totp = null; olvidarDatosPersonales(); render(); }

function pintarCuenta() {
  const boton = document.getElementById('account-toggle'), menu = document.getElementById('account-menu');
  if (boton) boton.setAttribute('aria-expanded', String(cuentaAbierta));
  if (menu) menu.hidden = !cuentaAbierta;
}
function alternarCuenta() { cuentaAbierta = !cuentaAbierta; pintarCuenta(); }
document.addEventListener('click', e => {
  if (cuentaAbierta && !e.target.closest('.account-wrap')) { cuentaAbierta = false; pintarCuenta(); }
});
document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && cuentaAbierta) {
    cuentaAbierta = false; pintarCuenta();
    document.getElementById('account-toggle')?.focus();
    e.preventDefault();
  }
});
document.addEventListener('focusin', e => {
  if (cuentaAbierta && !e.target.closest('.account-wrap')) { cuentaAbierta = false; pintarCuenta(); }
});

function hdr() {
  const [nom, ...resto] = S.estado ? S.estado.local.split(/,\s*/) : [''];
  return '<header class="hdr"><div class="location"><span class="location-icon">' + icono('local') + '</span><div class="loc"><span class="loc-n">' + esc(nom) + '</span>' +
    (resto.length ? '<span class="loc-c">' + esc(resto.join(', ')) + '</span>' : '') + '</div></div>' +
    '<div class="account-wrap"><button id="account-toggle" class="account" onclick="alternarCuenta()" aria-expanded="' + cuentaAbierta + '" aria-controls="account-menu" aria-label="Mi cuenta: ' + esc(S.yo.nombre) + '"><span class="account-text"><b>' + esc(S.yo.nombre) + '</b><span>' + esc(S.yo.rol_texto) + '</span></span><span class="avatar">' + esc(iniciales(S.yo.nombre)) + '</span></button>' +
    '<div id="account-menu" class="account-menu"' + (cuentaAbierta ? '' : ' hidden') + '><div class="account-menu-heading"><b>' + esc(S.yo.nombre) + '</b><span>' + esc(S.yo.rol_texto) + '</span></div>' +
    '<button id="account-local" onclick="go(\'local\')">' + icono('local') + 'Mi local</button>' +
    '<button id="account-logout" class="account-logout" onclick="salir()"><svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 4H4v16h5M10 12h11M17 8l4 4-4 4"/></svg>Cerrar sesión</button></div></div></header>';
}

const pagina = (t, sub) => '<div class="pg"><h1>' + esc(t) + '</h1>' + (sub ? '<div class="sub">' + esc(sub) + '</div>' : '') + '</div>';

// Panel
function resumen(a) {
  const q = eqDe(a.equipo_id), n = esc(a.equipo);
  let t = a.tipo === 'excursion' ? (q && q.sobre_desde ? n + ' lleva ' + dur(ahoraSrv() - q.sobre_desde) + ' sobre el límite' : n + ' estuvo sobre el límite')
    : a.tipo === 'deriva' ? n + (q && q.pendiente_c_dia ? ' sube ' + fmt(q.pendiente_c_dia) + ' °C por día' : ' sube de forma sostenida')
    : q && q.reportando ? n + ' volvió a reportar · alerta pendiente de atención'
    : n + ' no reporta' + (q && q.ts ? ' desde las ' + hhmm(q.ts) : '');
  return t + (a.accion_ts ? ' · acción registrada, esperando recuperación' : a.recibida_ts ? ' · recibida' : a.escalada ? ' · escalada' : '');
}
function vInicio() {
  const e = S.estado; if (!e) return hdr() + cargando();
  let h = hdr() + pagina('Panel de equipos', 'El estado de tu cadena de frío, en un solo lugar.');
  const ab = e.alertas_abiertas;
  if (ab.length) {
    const critica = ab.some(a => a.tipo === 'excursion'), pendientes = ab.filter(a => !a.accion_ts).length;
    const titulo = pendientes ? 'Hay equipos que necesitan atención' : 'La recuperación aún no está confirmada';
    const orden = {excursion: 0, sin_datos: 1, deriva: 2};
    h += '<section class="ban attention ' + (critica ? 'bad' : 'warn') + '" aria-labelledby="attention-title">' +
      '<div class="attention-head"><span class="attention-icon">' + icono('alertas') + '</span><div><span class="attention-label">' + (critica ? 'Alerta de temperatura' : 'Revisión necesaria') + '</span><h2 id="attention-title">' + titulo + '</h2><p>' +
      (pendientes ? 'Revisa el problema, confirma la recepción y registra qué hiciste.' : 'Las acciones están registradas. Las alertas seguirán abiertas hasta verificar la recuperación.') + '</p></div><span class="attention-count">' + ab.length + (ab.length === 1 ? ' pendiente' : ' pendientes') + '</span></div>' +
      [...ab].sort((a, b) => orden[a.tipo] - orden[b.tipo]).map(a => '<div class="ban-r attention-row ' + (a.tipo === 'excursion' ? 'bad' : 'warn') + '"><div class="attention-copy"><span class="attention-type">' + icono(a.tipo) + CORTO[a.tipo] + '</span><h3>' + esc(a.equipo) + '</h3><p>' + resumen(a) + '</p></div><button class="ver attention-action" onclick="verAlerta(' + a.id + ')" aria-label="' + (a.accion_ts ? 'Ver seguimiento de ' : 'Atender alerta de ') + esc(a.equipo) + '">' + (a.accion_ts ? 'Ver seguimiento' : 'Atender alerta') + icono('arrow') + '</button></div>').join('') + '</section>';
  }
  h += '<div class="secc"><h2>Mis equipos <span class="count">' + e.equipos.length + '</span></h2><span class="mut" id="act">Actualizado hace ' + dur((Date.now() - S.tras) / 1000) + '</span></div>';
  h += '<div class="eqg">';
  const orden = q => q.pausado ? 5 : RANGO[pillEq(q)[0]];          // los pausados van al final
  [...e.equipos].sort((a, b) => orden(a) - orden(b)).forEach(q => {
    const [c, t] = pillEq(q);
    h += '<button class="eqc' + (q.estado === 'excursion' ? ' alerta' : '') + '" onclick="' + (q.alerta_id ? 'verAlerta(' + q.alerta_id + ')' : 'verEq(' + q.id + ')') + '">' +
      '<span class="eq-head"><span class="equipment-icon">' + icono('excursion') + '</span><span class="eqn">' + esc(q.nombre) + '</span>' + icono('arrow') + '</span>' +
      '<span class="eq-reading"><span class="eqt num ' + tempClase(q) + '">' + tempTxt(q) + '</span><span class="pill ' + c + '">' + t + '</span></span>' +
      '<span class="eqs">' + subTxt(q) + '</span></button>';
  });
  return h + '</div>';
}

// Detalle de una alerta
async function verAlerta(id) {
  S.alertaId = id; S.det = null; S.lect = null; S.serieA = null; S.abierta = null; go('alerta');
  await cargarAlerta();
}
async function cargarAlerta() {
  const id = S.alertaId;
  try {
    const d = await api('/alertas/' + id);
    const [l, s] = await Promise.all([api('/equipos/' + d.equipo_id + '/lecturas?minutos=120'),
      d.tipo === 'deriva' ? api('/equipos/' + d.equipo_id + '/serie?horas=24') : null]);
    if (S.alertaId !== id) return;
    S.det = d; S.lect = l; S.serieA = s;
    if (S.abierta !== id && d.estado === 'abierta' && S.yo.rol !== 'lectura') {   // marca cuándo se abrió, para medir los 90 s
      S.abierta = id; S.abiertaMs = Date.now(); api('/alertas/' + id + '/abrir', {method: 'POST'}).catch(() => {});
    }
  } catch (e) { toast(e.message); }
  if (S.view === 'alerta') render(true);
}
function subAlerta(d, q) {
  if (d.estado !== 'abierta') return 'Alerta de las ' + hhmm(d.creada) + ' · cerrada a las ' + hhmm(d.resuelta_ts || d.confirmada_ts);
  if (d.tipo === 'excursion') return !q || !vigente(q) ? 'Sin datos recientes para verificar la recuperación.' : q.sobre_desde ? 'Sobre el límite desde las ' + hhmm(q.sobre_desde) + ' (' + dur(ahoraSrv() - q.sobre_desde) + ')' : 'Dentro del rango. Verificando ' + d.recuperacion_min + ' min de estabilidad.';
  if (d.tipo === 'deriva') return (q && q.pendiente_c_dia ? 'Sube ' + fmt(q.pendiente_c_dia) + ' °C por día · ' : '') + 'aviso de las ' + hhmm(d.creada);
  return q && q.ts && !q.reportando ? 'Sin datos desde las ' + hhmm(q.ts) + ' (' + dur(ahoraSrv() - q.ts) + ')' : 'El nodo volvió a reportar. Alerta de las ' + hhmm(d.creada);
}
const blk = (t, txt) => '<div class="blk"><b>' + t + '</b><div>' + txt + '</div></div>';
function avisosHtml(d) {
  const lin = a => esc(a.nombre) + ' (' + esc(a.rol) + ') · ' + (a.canales.length ? canales(a.canales) : 'no se pudo enviar') +
    (a.fallidos.length ? ' · falló ' + canales(a.fallidos) : '') + ' · ' + hhmm(a.ts);
  const ini = d.avisos.filter(a => a.tipo === 'inicial'), esca = d.avisos.filter(a => a.tipo === 'escalamiento');
  let h = blk('Aviso enviado', ini.length ? ini.map(lin).join('<br>') : 'No había responsables con un canal activo.');
  if (esca.length) h += blk('Escalada a los ' + Math.round((d.escala_ts - d.creada) / 60) + ' min', esca.map(lin).join('<br>'));
  const persistentes = d.avisos.filter(a => a.tipo === 'persistencia');
  if (persistentes.length) h += blk('Aviso por problema persistente', persistentes.map(lin).join('<br>'));
  if (d.estado === 'resuelta') h += blk('Recuperación verificada', 'Se verificaron ' + esc(d.recuperacion_texto) + '. Cierre automático a las ' + hhmm(d.resuelta_ts) + '.');
  if (d.estado === 'cerrada') h += blk('Cerrada sin verificar recuperación', 'El equipo se pausó o se eliminó a las ' + hhmm(d.resuelta_ts) + '.');
  if (d.estado === 'recuperada') h += blk('Cierre automático', 'El nodo volvió a enviar lecturas recientes. Cerrada por el sistema a las ' + hhmm(d.confirmada_ts) + '.');
  else if (d.accion_ts || (d.estado === 'confirmada')) h += blk('Acción registrada' + (d.estado === 'abierta' ? ' · esperando recuperación' : ''), 'Causa: ' + esc(d.causa) + '. ' + d.acciones.map(esc).join(', ') + '.' +
    (d.nota ? '<br>Nota: ' + esc(d.nota) : '') + '<br>' + hhmm(d.confirmada_ts) + (d.t_conf_s !== null ? ' · en ' + d.t_conf_s + ' s' : ''));
  else if (d.estado === 'resuelta') h += blk('Registro', 'La temperatura se recuperó sin una acción registrada.');
  else if (d.estado === 'cerrada') h += blk('Registro', 'Se cerró sin una acción registrada.');
  else if (d.recibida_ts) h += blk('Recepción confirmada', esc(d.recibida_por) + ' · ' + hhmm(d.recibida_ts) + '. Falta registrar la acción correctiva.');
  else if (d.escalada) h += blk('Sin confirmar', 'Ya se avisó a todos los responsables. Confirme la recepción.');
  else h += blk('Pendiente de confirmación', 'Si no confirma antes de las ' + hhmm(d.escala_ts) + ', se avisa a ' + esc(lista(d.escala_a)) +
    '. <span class="cd num" data-fin="' + d.escala_ts + '"></span>');
  return h;
}
function vAlerta() {
  const d = S.det; let h = atras('Volver al panel', "go('inicio')");
  if (!d) return h + cargando();
  const q = eqDe(d.equipo_id), abierta = d.estado === 'abierta';
  h += '<span class="tag ' + (abierta ? TONO[d.tipo] : 'ok') + '">' + (abierta ? ETQ[d.tipo] : 'CERRADA · ' + CORTO[d.tipo].toUpperCase()) + '</span>' +
    '<h1>' + esc(d.equipo) + '</h1><div class="sub">' + subAlerta(d, q) + '</div>';
  h += '<div class="det"><div>' + tempGrande(q, q && vigente(q) && abierta && d.tipo === 'deriva' ? 'c-warn' : null);
  h += '<div class="card"><div class="ct">' + (d.tipo === 'deriva' ? 'Últimas 24 horas, media por hora' : 'Últimas 2 horas') + '</div>' +
    (d.tipo === 'deriva' ? grafSerie(S.serieA, 'Temperatura media por hora de las últimas 24 horas') : graf2h(S.lect)) + '</div></div><div>';
  h += '<div class="card">' + avisosHtml(d) + '</div>';
  if (abierta && d.accion_ts) h += '<p class="mut">La acción quedó registrada. La alerta seguirá activa hasta verificar la recuperación de temperatura.</p>';
  else if (abierta && S.yo.rol !== 'lectura') {
    h += '<div class="acciones">' + (d.recibida_ts ? '' : '<button class="btn" onclick="recibirAlerta()">Confirmar recepción</button>') +
      '<button class="btn ' + (d.recibida_ts ? '' : 'sec') + '" onclick="iniciarAccion()">Registrar acción correctiva</button></div>' +
      (d.tipo === 'excursion' ? '<p class="mut">' + (d.recibida_ts ? 'El buzzer de la placa queda en silencio hasta que la temperatura vuelva al rango. El LED sigue encendido.'
        : 'Al confirmar la recepción también se apaga el buzzer de la placa en su próximo envío (hasta 30 s).') + '</p>' : '');
  } else if (abierta) h += '<p class="mut">Su rol permite ver las alertas, pero no confirmarlas.</p>';
  return h + '</div></div>';
}
async function recibirAlerta() {
  try { S.det = await api('/alertas/' + S.alertaId + '/recibir', {method: 'POST'}); toast('Recepción confirmada. Se detuvo el escalamiento.' + (S.det.tipo === 'excursion' ? ' El buzzer de la placa se apaga en su próximo envío.' : '')); await refrescar(); render(true); }
  catch (e) { toast(e.message); }
}

// Registro de la acción correctiva (catálogo cerrado + nota corta opcional)
async function iniciarAccion() {
  try { S.cat = S.cat || await api('/catalogo'); } catch (e) { return toast(e.message); }
  // El contador parte cuando se abrió la alerta, igual que el t_conf_s del servidor, y no al empezar el registro
  const apertura = S.det && S.det.t_apertura ? (S.det.t_apertura - S.off) * 1000 : S.abierta === S.alertaId && S.abiertaMs;
  S.step = 1; S.causa = null; S.acc = []; S.nota = ''; S.t0 = Math.min(Date.now(), apertura || Date.now()); go('accion');
}
function vAccion() {
  const d = S.det; if (!d) return atras('Volver al panel', "go('inicio')");
  const el = Math.floor((Date.now() - S.t0) / 1000);
  let h = atras('Volver a la alerta', "go('alerta')") +
    '<div class="paso"><span>Paso ' + S.step + ' de 3 · ' + esc(d.equipo) + '</span><span id="tl" class="mut num">' + el + ' s</span></div>' +
    '<div class="timer" aria-hidden="true"><i id="tb"></i></div>';
  if (S.step === 1) h += '<h2 class="q">¿Qué pasó?</h2>' + S.cat.causas.map((c, i) => '<button class="opt' + (S.causa === c ? ' sel' : '') + '" onclick="pickCausa(' + i + ')">' + esc(c) + '</button>').join('');
  else if (S.step === 2) h += '<h2 class="q">¿Qué hizo?</h2><p class="mut" style="margin-top:-6px">Puede elegir más de una.</p>' +
    S.cat.acciones.map((c, i) => '<button class="opt multi' + (S.acc.includes(c) ? ' sel' : '') + '" aria-pressed="' + S.acc.includes(c) + '" onclick="pickAcc(' + i + ')">' + esc(c) + '</button>').join('') +
    '<button class="btn" ' + (S.acc.length ? '' : 'disabled') + ' onclick="S.step=3;render()">Siguiente</button><button class="btn sec" onclick="S.step=1;render()">Atrás</button>';
  else h += '<h2 class="q">Revise y confirme</h2><div class="card">' + blk('Causa', esc(S.causa)) + blk('Acciones', S.acc.map(esc).join(', ')) + '</div>' +
    '<label for="nota" class="mut">Nota (opcional)</label><input id="nota" class="campo" maxlength="140" value="' + esc(S.nota) + '" oninput="S.nota=this.value" placeholder="Máximo 140 caracteres">' +
    '<p class="mut">Se guarda su rol, la hora, lo elegido y la nota. Sin fotos ni ubicación.</p>' +
    '<button class="btn" onclick="confirmarAccion()">Registrar acción</button><button class="btn sec" onclick="S.step=2;render()">Atrás</button>';
  return '<div class="angosto">' + h + '</div>';
}
function pickCausa(i) { S.causa = S.cat.causas[i]; S.step = 2; render(); }
function pickAcc(i) { const c = S.cat.acciones[i], k = S.acc.indexOf(c); if (k >= 0) S.acc.splice(k, 1); else S.acc.push(c); render(true); }
async function confirmarAccion() {
  try {
    S.conf = await api('/alertas/' + S.alertaId + '/confirmar', {method: 'POST', body: JSON.stringify({causa: S.causa, acciones: S.acc, nota: S.nota.trim() || null})});
    await refrescar(); go('listo');
  } catch (e) { toast(e.message); }
}
function vListo() {
  const t = S.conf.t_conf_s, ok = t !== null && t <= 90;
  return '<div class="angosto"><div class="card" style="text-align:center;margin-top:24px;padding:28px 18px"><div class="check" aria-hidden="true"><svg viewBox="0 0 24 24" width="30" height="30" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg></div><h1 style="margin-top:6px">Acción registrada</h1>' +
    (t !== null ? '<div class="bt num" style="font-size:38px;margin:10px 0">' + t + ' s</div><span class="pill ' + (ok ? 'ok' : 'bad') + '">' + (ok ? 'Dentro de la meta de 90 s' : 'Sobre la meta de 90 s') + '</span>' : '') +
    '<p class="mut">' + (S.conf.estado === 'abierta' ? 'La acción quedó en la bitácora. La alerta sigue activa hasta verificar ' + esc(S.conf.recuperacion_texto) + '.' : 'Se cerró la alerta y quedó en la bitácora.') + '</p></div>' +
    '<button class="btn" onclick="go(\'inicio\')">Volver al panel</button><button class="btn sec" onclick="go(\'historial\')">Ver el historial</button></div>';
}

// Detalle de un equipo sin alerta
async function verEq(id) { S.eqSel = id; S.lectE = null; S.serie = null; go('equipo'); await cargarEq(); }
async function cargarEq() {
  const id = S.eqSel;
  try {
    const [l, s] = await Promise.all([api('/equipos/' + id + '/lecturas?minutos=120'), api('/equipos/' + id + '/serie?horas=' + S.rango)]);
    if (S.eqSel !== id) return; S.lectE = l; S.serie = s;
  } catch (e) { toast(e.message); }
  if (S.view === 'equipo') render(true);
}
function rango(h) { S.rango = h; S.serie = null; render(true); cargarEq(); }
function vEquipo() {
  const q = eqDe(S.eqSel); let h = atras('Volver al panel', "go('inicio')");
  if (!q) return h + cargando();
  const [c, t] = pillEq(q), s = S.serie;
  h += '<span class="tag ' + c + '">' + t.toUpperCase() + '</span><h1>' + esc(q.nombre) + '</h1><div class="sub">' + subTxt(q) + '</div>' + tempGrande(q);
  h += '<div class="det"><div><div class="card"><div class="ct">Últimas 2 horas</div>' + graf2h(S.lectE) + '</div>';
  h += '<div class="card"><div class="row" style="margin-bottom:10px"><div class="ct" style="margin:0">Media por hora</div><div class="seg" role="group" aria-label="Período">' +
    '<button class="' + (S.rango === 24 ? 'on' : '') + '" aria-pressed="' + (S.rango === 24) + '" onclick="rango(24)">24 h</button>' +
    '<button class="' + (S.rango === 168 ? 'on' : '') + '" aria-pressed="' + (S.rango === 168) + '" onclick="rango(168)">7 días</button></div></div>' +
    grafSerie(s, 'Temperatura media por hora') + '</div></div><div>';
  if (s) {
    h += '<div class="card"><div class="ct">Tendencia de temperatura</div>';
    if (s.linea_base_lista) {
      const S1 = s.puntos.length ? s.puntos[s.puntos.length - 1].S : 0;
      h += '<p class="trend-title">' + (s.alarma ? 'La temperatura está subiendo' : 'Sin señales de subida sostenida') + '</p>' +
        '<p class="mut">' + (s.alarma && s.horas_al_limite ? 'Al ritmo actual llegaría al límite en unas ' + Math.round(s.horas_al_limite) + ' h. ' : '') +
        'Temperatura habitual: <strong>' + fmt(s.mu) + ' °C</strong>.</p>' +
        '<details class="technical"><summary>Ver detalle del análisis</summary><p class="mut">Detección temprana con CUSUM. Variación habitual: ± ' + fmt(s.sd, 2) + ' °C.</p>' +
        '<div class="row mut"><span>Suma acumulada</span><span class="num">' + fmt(S1, 2) + ' de ' + fmt(s.h, 2) + '</span></div>' +
        '<div class="barra"><i style="width:' + Math.min(100, S1 / s.h * 100) + '%;' + (s.alarma ? 'background:var(--warn)' : '') + '"></i></div>' +
        '</details>';
    } else {
      h += '<p class="mut" style="margin:0">Aprendiendo lo normal de este equipo: ' + s.horas_disponibles + ' de ' + s.horas_base + ' horas.</p>' +
        '<div class="barra"><i style="width:' + Math.min(100, s.horas_disponibles / s.horas_base * 100) + '%"></i></div>';
    }
    h += '</div>';
  }
  return h + '</div></div>';
}

// Alertas
const estadoAlerta = a => a.estado === 'recuperada' ? ['ok', 'Cierre automático · conexión restablecida']
  : a.estado === 'resuelta' ? ['ok', 'Resuelta · temperatura recuperada']
  : a.estado === 'cerrada' ? ['gray', 'Cerrada · equipo pausado o eliminado']
  : a.estado !== 'abierta' ? ['ok', 'Cerrada · ' + esc(a.causa) + (a.t_conf_s !== null ? ' · ' + a.t_conf_s + ' s' : '')]
  : a.accion_ts ? ['bad', a.persistencia_ts ? 'Problema persistente · responsables avisados' : 'Acción registrada · esperando recuperación']
  : a.recibida_ts ? ['warn', 'Recibida, falta la acción'] : a.escalada ? ['bad', 'Escalada, sin confirmar'] : ['bad', 'Sin confirmar'];
async function vAlertas() {
  const l = await api('/alertas'), act = l.filter(a => a.estado === 'abierta'), cer = l.filter(a => a.estado !== 'abierta');
  const item = a => {
    const [c, t] = estadoAlerta(a);
    return '<button class="card item ' + (a.estado === 'abierta' ? 'is-open' : 'is-closed') + '" onclick="verAlerta(' + a.id + ')">' +
      '<span class="alert-body"><span class="alert-meta"><span class="alert-type ' + (a.estado === 'abierta' ? TONO[a.tipo] : 'gray') + '">' + icono(a.tipo) + CORTO[a.tipo] + '</span><span class="alert-date num">' + fecha(a.creada) + '</span></span>' +
      '<span class="it-t">' + esc(a.equipo) + '</span><span class="alert-description">' + esc(a.mensaje) + '</span></span>' +
      '<span class="alert-footer"><span class="status-text ' + c + '"><span class="status-dot"></span>' + t + '</span><span class="alert-link">Ver detalle ' + icono('arrow') + '</span></span></button>';
  };
  return hdr() + pagina('Alertas', 'Revisa lo que necesita atención y el seguimiento de cada equipo.') +
    '<section class="alert-section"><div class="section-heading"><h2>Necesitan atención <span class="count">' + act.length + '</span></h2><p>Confirma la recepción y registra la acción realizada.</p></div>' +
    (act.length ? '<div class="lst">' + act.map(item).join('') + '</div>' : '<div class="card vacio">Todo al día. No hay alertas activas.</div>') + '</section>' +
    '<section class="alert-section"><div class="section-heading"><h2>Resueltas <span class="count">' + cer.length + '</span></h2><p>' + (cer.length > 30 ? 'Las 30 alertas cerradas más recientes.' : 'Acciones registradas y conexiones recuperadas automáticamente.') + '</p></div>' +
    (cer.length ? '<div class="lst">' + cer.slice(0, 30).map(item).join('') + '</div>' : '<div class="card vacio">Todavía no hay alertas cerradas.</div>') + '</section>';
}

// Local y cuenta
async function vLocal() {
  const y = S.yo = await api('/yo'), dueno = y.rol === 'dueno', e = S.estado;
  [S.solicitudes, S.misDatos] = await Promise.all([api('/derechos').catch(() => S.solicitudes || []),
    api('/mis-datos').catch(() => S.misDatos)]);     // consultar no crea una solicitud ni un registro
  if (y.requiere_dos_pasos) return '<div class="angosto">' + pagina('Protege tu cuenta', 'Activa la verificación en dos pasos para administrar tu local.') + seguridadHtml(y) + '<button class="btn sec" onclick="salir()">Cerrar sesión</button></div>';
  let h = hdr() + pagina('Mi local', 'Cuenta, reglas de monitoreo y preferencias de avisos.') + '<div class="col"><div class="card"><div class="row" style="justify-content:flex-start;gap:14px"><div class="avatar lg" aria-hidden="true">' + esc(iniciales(y.nombre)) + '</div>' +
    '<div><b>' + esc(y.nombre) + '</b><div class="mut">' + esc(y.rol_texto) + ' · ' + esc(y.local) + '</div></div></div>' +
    '<button class="btn sm sec" onclick="salir()">Cerrar sesión</button></div>';
  h += cambioLocalHtml(y);
  if (dueno) h += seguridadHtml(y) + operacionHtml(e.operacion) + administracionHtml(e) + await personasHtml();
  h += '<h2 class="titulo">Reglas por equipo</h2><div class="card">' + e.equipos.map(q => '<div class="row" style="padding:4px 0"><span>' + esc(q.nombre) + '</span><span class="mut num">' + fmt(q.limite_c, 0) + ' °C · ' + q.tolerancia_min + ' min' + (q.pausado ? ' · pausado' : '') + '</span></div>').join('') +
    (dueno ? e.equipos.map(q => '<details class="technical"><summary>Configurar ' + esc(q.nombre) + '</summary>' + '<label for="eq-' + q.id + '-nombre" class="mut field-lbl">Nombre del equipo</label><div class="inline-form"><input id="eq-' + q.id + '-nombre" class="campo" maxlength="80" required value="' + esc(q.nombre) + '"><button class="btn sm sec" onclick="renombrarEquipo(' + q.id + ')">Guardar nombre</button></div>' + camposRegla('eq-'+q.id,q.tipo,q.limite_c,q.tolerancia_min) + '<button class="btn sm" onclick="guardarRegla(' + q.id + ')">Guardar regla</button>' + accionesEquipo(q) + '</details>').join('')
      : (y.rol === 'encargado' ? pausaEncargado(e) : '') + '<p class="mut" style="margin-bottom:0">Solo el dueño puede cambiar las reglas.</p>') + '</div>';
  h += '<h2 class="titulo">Información</h2><div class="card">' + blk('Respaldo en cada nodo', 'Si se corta internet, cada nodo guarda 24 h de lecturas y su alarma local sigue sonando.') +
    blk('Mis datos', 'Nevvera no guarda RUT, dirección ni ubicación del personal.') + '</div>';
  h += misDatosHtml(y);
  if (S.salud && S.salud.demo) {
    const ob = await api('/dev/outbox').catch(() => []);
    h += '<h2 class="titulo">Mensajes enviados (demostración)</h2><div class="card"><p class="mut" style="margin-top:0">En demostración los avisos no salen: se guardan aquí.</p>' +
      (ob.length ? ob.slice(0, 8).map(m => '<div class="msg"><div class="row"><span class="pill ' + (m.canal === 'whatsapp' ? 'ok' : 'gray') + '" style="margin:0">' + (m.canal === 'whatsapp' ? 'WhatsApp' : m.canal === 'sms' ? 'SMS' : 'Correo') + '</span><span class="mut">' + esc(m.destino) + '</span></div><p>' + esc(m.texto) + '</p></div>').join('') : '<div class="vacio">Sin mensajes.</div>') + '</div>';
  }
  return h + '</div>';
}
async function guardarTol() {
  const t = +document.getElementById('tol').value;
  try { for (const q of S.estado.equipos) await api('/equipos/' + q.id + '/regla', {method: 'PUT', body: JSON.stringify({tolerancia_min: t, limite_c: q.limite_c})}); await refrescar(); toast('Tolerancia de ' + t + ' min guardada'); render(); }
  catch (e) { toast(e.message); }
}
// Mis datos personales (Ley 21.719): 1) mis datos, que el titular consulta y en parte edita sin una solicitud;
// 2) mis consentimientos; 3) mis derechos, con un formulario por derecho; 4) mis solicitudes y su seguimiento.
// Las reglas viven en el servidor (nevvera/derechos.py); aquí solo se piden los campos de cada derecho.
const DERECHOS = {acceso: 'Acceso', rectificacion: 'Rectificación', supresion: 'Supresión', oposicion: 'Oposición'};
const DERECHO_AYUDA = {acceso: 'Saber qué datos tratan, para qué, de dónde salen y a quién se comunican',
  rectificacion: 'Corregir un dato que está mal', supresion: 'Borrar datos o terminar mi acceso a este local',
  oposicion: 'Dejar de recibir ciertos avisos'};
const TONO_SOLICITUD = {recibida: 'gray', en_revision: 'teal', antecedentes: 'warn', atendida: 'ok', rechazada: 'bad'};
const ALCANCES = [
  ['telefono', 'Borrar mi teléfono personal', 'Dejará de recibir avisos por WhatsApp y SMS en todos sus locales, y se retiran esos consentimientos.'],
  ['correo', 'Borrar mi correo', 'Dejará de recibir avisos por correo, también el resultado de sus solicitudes.'],
  ['acceso_local', 'Terminar mi acceso a este local', 'No podrá entrar a este local ni recibirá sus avisos. Si no le queda acceso a ningún local, el resultado de esta solicitud le llegará por correo y a los 30 días su nombre se reemplaza por un número y se borran su correo y su teléfono.']];
const TRATAMIENTOS = [
  ['whatsapp', 'Avisos por WhatsApp', 'Se basan en su consentimiento: también puede retirarlo al instante en Mis consentimientos.'],
  ['sms', 'Avisos por SMS', 'Se basan en su consentimiento: también puede retirarlo al instante en Mis consentimientos.'],
  ['correo', 'Avisos por correo de este local', 'El comercio los usa para proteger la cadena de frío, así que el dueño evaluará sus motivos. Indíquelos en el fundamento.']];
const TXT_ALCANCE = Object.fromEntries(ALCANCES.map(a => [a[0], a[1]]));
const TXT_TRATAMIENTO = Object.fromEntries(TRATAMIENTOS.map(t => [t[0], t[1]]));
const areaTexto = (id, etiqueta, max) => '<label class="mut field-lbl" for="' + id + '">' + etiqueta + '</label><textarea class="campo" id="' + id + '" rows="3" maxlength="' + max + '"></textarea>';
const casilla = (nombre, valor, titulo, ayuda, marcada) => '<label class="opt multi' + (marcada ? ' sel' : '') + '" style="align-items:flex-start"><input type="checkbox" name="' + nombre + '" value="' + valor + '"' + (marcada ? ' checked' : '') + ' style="position:absolute;opacity:0" onchange="this.parentElement.classList.toggle(\'sel\',this.checked)"><span><b>' + titulo + '</b><br><span class="mut">' + ayuda + '</span></span></label>';
const marcados = nombre => [...document.querySelectorAll('input[name="' + nombre + '"]:checked')].map(e => e.value);
const valor = id => (document.getElementById(id)?.value || '').trim();

function resumenDetalle(q) {
  const d = q.detalle || {}, partes = [];
  if (d.depurado) return '<p class="mut">El detalle se borró al dar de baja a la persona.</p>';
  if (q.tipo === 'rectificacion') partes.push(d.campo === 'nombre' ? 'Corregir el nombre «' + esc(d.valor_registrado) + '» por «' + esc(d.valor_correcto) + '»' : 'Corregir otro dato: ' + esc(d.descripcion || ''));
  if (q.tipo === 'supresion') partes.push('Pide: ' + (d.alcances || []).map(a => esc(TXT_ALCANCE[a] || a)).join(', '));
  if (q.tipo === 'oposicion') partes.push('Se opone a: ' + (d.tratamientos || []).map(t => esc(TXT_TRATAMIENTO[t] || t)).join(', '));
  if (d.fundamento) partes.push('Fundamento: ' + esc(d.fundamento));
  if (d.comentario) partes.push('Comentario: ' + esc(d.comentario));
  if (d.anterior) partes.push('Registrada antes del formulario detallado.');
  return partes.length ? '<p class="mut">' + partes.join('<br>') + '</p>' : '';
}
function historialHtml(q) {
  return '<details class="technical"><summary>Historial (' + q.historial.length + ')</summary>' + q.historial.map(e =>
    '<p class="mut" style="margin:8px 0 0">' + fecha(e.ts) + ' · <b>' + esc(e.estado_texto) + '</b> · ' + esc(e.actor) + (e.texto ? ': ' + esc(e.texto) : '') + '</p>').join('') + '</details>';
}
const estadoPill = q => '<span class="pill ' + (TONO_SOLICITUD[q.estado] || 'gray') + '">' + esc(q.estado_texto) + '</span>';

function misDatosHtml(y) {
  const d = S.misDatos, dueno = y.rol === 'dueno';
  const aqui = d && d.membresias.find(m => m.local_id === y.local_id);
  const quien = dueno ? 'Nevvera, el operador de la plataforma, porque usted no puede resolver sus propias solicitudes' : 'el dueño de ' + esc(y.local);
  let h = '<h2 class="titulo">Mis datos personales</h2>';
  h += '<section class="card"><h3 class="ct">Mis datos</h3>' +
    blk('Nombre', esc(y.nombre) + '. Para corregirlo, pida una rectificación en Mis derechos.') +
    '<label class="mut field-lbl" for="mi-correo">Correo</label><div class="inline-form"><input class="campo" id="mi-correo" type="email" autocomplete="email" maxlength="120" value="' + esc(y.correo || '') + '"><button class="btn sm sec" onclick="guardarMiCorreo()">Guardar correo</button></div>' +
    '<label class="mut field-lbl" for="mi-telefono">Teléfono para WhatsApp y SMS</label><div class="inline-form"><input class="campo" id="mi-telefono" inputmode="tel" autocomplete="tel" maxlength="32" placeholder="+56912345678" value="' + esc(y.telefono || '') + '"><button class="btn sm sec" onclick="guardarMiTelefono()">Guardar teléfono</button></div>' +
    '<p class="mut">El correo y el teléfono los cambia usted mismo, sin una solicitud. Vaciar el campo los borra. Cada cambio queda en la bitácora, sin el valor.</p>' +
    (d ? '<details class="technical"><summary>Todo lo que Nevvera guarda de usted</summary>' +
      blk('Accesos', d.membresias.map(m => esc(m.local) + ': ' + esc(m.rol) + (m.activa ? ', activo' : ', terminado') + (m.avisos_correo ? '' : ', sin avisos por correo')).join('. ') + '.') +
      blk('Qué no se guarda', 'RUT, dirección ni ubicación.') + '</details>' : '') + '</section>';

  h += '<section class="card"><h3 class="ct">Mis consentimientos</h3>' +
    '<label class="sw"><span>Recibir avisos por WhatsApp en mi teléfono personal</span><input type="checkbox" ' + (y.whatsapp ? 'checked' : '') + ' onchange="consent(\'whatsapp\',this.checked)"></label>' +
    '<label class="sw" style="margin-top:10px"><span>Recibir avisos por SMS en mi teléfono personal</span><input type="checkbox" ' + (y.sms ? 'checked' : '') + ' onchange="consent(\'sms\',this.checked)"></label>' +
    '<p class="mut">Cada canal tiene su propio consentimiento y puede retirarlo cuando quiera, con efecto inmediato. Los avisos por correo no dependen de un consentimiento: para dejar de recibirlos use Oposición.</p>' +
    (aqui && !aqui.avisos_correo ? '<p>En este local no recibe avisos por correo, porque se acogió su oposición.</p><button class="btn sm sec" onclick="reactivarAvisosCorreo()">Volver a recibirlos</button>' : '') +
    (d ? blk('Historial', d.consentimientos.length ? d.consentimientos.map(c => (c.otorgado ? 'Otorgado' : 'Retirado') + ' para ' + (c.canal === 'sms' ? 'SMS' : 'WhatsApp') + ' el ' + new Date(c.ts * 1000).toLocaleString('es-CL')).join('. ') + '.' : 'Sin registros.') : '') + '</section>';

  const t = S.derecho || '';
  h += '<section class="card"><h3 class="ct">Mis derechos</h3><p class="mut" style="margin-top:0">Según la Ley 21.719. Sus solicitudes las atiende ' + quien + ', en un plazo de 30 días corridos. Enviar una solicitud no cambia nada por sí sola: el cambio se hace cuando la atienden y usted ve el resultado en Mis solicitudes.</p>' +
    '<label class="mut field-lbl" for="derecho-tipo">¿Qué quiere hacer?</label><select class="campo" id="derecho-tipo" onchange="S.derecho=this.value;render(true,true)"><option value="">Elija un derecho</option>' +
    Object.keys(DERECHOS).map(k => '<option value="' + k + '"' + (k === t ? ' selected' : '') + '>' + DERECHOS[k] + ': ' + DERECHO_AYUDA[k].toLowerCase() + '</option>').join('') + '</select>' +
    formularioDerecho(t, y, aqui) + '</section>';
  if (S.informe) h += informeHtml(S.informe);

  const solicitudes = S.solicitudes || [];
  h += '<section class="card"><h3 class="ct">Mis solicitudes</h3>' + (solicitudes.length ? solicitudes.map(q => {
    const abierta = ['recibida', 'en_revision', 'antecedentes'].includes(q.estado);
    return '<div class="subsec"><div class="row"><b>' + esc(q.tipo_texto) + ' · N.º ' + q.id + '</b>' + estadoPill(q) + '</div>' +
      '<p class="mut">Enviada el ' + fecha(q.ts) + ' · la atiende ' + esc(q.responsable_texto) + (abierta ? ' · respuesta a más tardar el ' + fecha(q.vence_ts) : '') + '</p>' + resumenDetalle(q) +
      (q.estado === 'antecedentes' ? '<div class="ban warn" style="margin:12px 0"><div class="ban-t">Le piden antecedentes</div><p class="mut">' + esc(q.antecedentes_pedidos || '') + '</p>' +
        areaTexto('resp-' + q.id, 'Su respuesta', 1000) + '<button class="btn sm" onclick="responderAntecedentes(' + q.id + ')">Enviar antecedentes</button></div>' : '') +
      (q.estado === 'atendida' && q.resolucion ? '<p><b>Resultado:</b> ' + esc(q.resolucion) + '</p>' : '') +
      (q.estado === 'rechazada' ? '<p><b>Motivo del rechazo:</b> ' + esc(q.motivo_rechazo || '') + '</p>' : '') + historialHtml(q) + '</div>';
  }).join('') : '<p class="mut">No ha enviado solicitudes.</p>') + '</section>';
  return h;
}

function formularioDerecho(t, y, aqui) {
  const enviar = etiqueta => '<button class="btn" style="margin-top:14px" onclick="enviarDerecho(\'' + t + '\')">' + etiqueta + '</button>';
  if (t === 'acceso') return '<p class="mut">Arriba puede ver sus datos cuando quiera, sin dejar registro. La solicitud formal de acceso sí queda registrada y le entrega al instante un informe con cada dato que se trata, para qué, con qué base, de dónde sale, a quién se comunica y cuánto se guarda.</p>' + enviar('Solicitar acceso');
  if (t === 'rectificacion') return '<label class="mut field-lbl" for="rect-campo">¿Qué dato está mal?</label><select class="campo" id="rect-campo" onchange="mostrarRectificacion(this.value)"><option value="">Elija el dato</option><option value="nombre">Mi nombre</option><option value="correo">Mi correo</option><option value="telefono">Mi teléfono</option><option value="otro">Otro dato (por ejemplo, mi rol o mi horario)</option></select>' +
    '<div data-rect="auto" hidden><p class="mut">El correo y el teléfono los corrige usted mismo, al instante, en Mis datos. No necesita una solicitud.</p><button class="btn sm sec" onclick="document.getElementById(\'mi-correo\').focus()">Ir a Mis datos</button></div>' +
    '<div data-rect="nombre" hidden>' + blk('Valor registrado', esc(y.nombre)) + '<label class="mut field-lbl" for="rect-valor">Nombre correcto</label><input class="campo" id="rect-valor" maxlength="60"></div>' +
    '<div data-rect="otro" hidden>' + areaTexto('rect-descripcion', 'Qué dato está mal y cuál es el valor correcto', 500) + '</div>' +
    '<div data-rect="enviar" hidden>' + areaTexto('derecho-comentario', 'Información adicional (opcional)', 500) + enviar('Enviar solicitud de rectificación') + '</div>';
  if (t === 'supresion') return '<p class="mut">Elija qué quiere suprimir. Cada opción dice qué pasará.</p>' +
    ALCANCES.filter(a => !(y.unico_dueno && a[0] === 'acceso_local')).filter(a => a[0] !== 'telefono' || y.telefono).filter(a => a[0] !== 'correo' || y.correo).map(a => casilla('supr', a[0], a[1], a[2])).join('') +
    (y.unico_dueno ? '<p class="mut">Como único dueño no puede terminar su propio acceso: el local quedaría sin dueño. Para cerrar el local, contacte a Nevvera.</p>' : '') +
    blk('Lo que se conserva', 'Las alertas que atendió, la bitácora y el historial de consentimientos y de solicitudes se conservan, porque acreditan el control de la cadena de frío y la respuesta a sus solicitudes. Ahí se le cita por número, no por nombre.') +
    areaTexto('derecho-comentario', 'Información adicional (opcional)', 500) + enviar('Enviar solicitud de supresión');
  if (t === 'oposicion') {
    const activos = TRATAMIENTOS.filter(x => x[0] === 'whatsapp' ? y.whatsapp : x[0] === 'sms' ? y.sms : y.correo && (!aqui || aqui.avisos_correo));
    if (!activos.length) return '<p class="mut">Hoy no recibe avisos por ningún canal al que pueda oponerse.</p>';
    return '<p class="mut">Elija solo los avisos a los que se opone; los demás siguen igual. El registro de sus acciones en la bitácora no admite oposición, porque el comercio debe acreditar el control sanitario.</p>' +
      activos.map(x => casilla('opo', x[0], x[1], x[2])).join('') +
      areaTexto('opo-fundamento', 'Fundamento (obligatorio para los avisos por correo)', 500) + areaTexto('derecho-comentario', 'Información adicional (opcional)', 500) + enviar('Enviar solicitud de oposición');
  }
  return '';
}
function mostrarRectificacion(campo) {
  const auto = campo === 'correo' || campo === 'telefono';
  document.querySelectorAll('[data-rect]').forEach(e => {
    const k = e.dataset.rect;
    e.hidden = !(k === 'auto' ? auto : k === 'enviar' ? campo && !auto : k === campo);
  });
}
function informeHtml(inf) {
  return '<section class="card"><div class="row"><h3 class="ct" style="margin:0">Informe de acceso</h3><button class="btn sm sec" onclick="S.informe=null;render(true,true)">Cerrar</button></div>' +
    blk('Sus datos', esc(inf.datos.nombre) + '. Correo ' + esc(inf.datos.correo || 'sin correo') + '. Teléfono ' + esc(inf.datos.telefono || 'sin teléfono') + '.') +
    blk('Quién responde', esc(inf.encargado) + '. ' + inf.locales.map(l => esc(l.local) + ': responsable ' + esc(l.responsable).toLowerCase() + '; sus solicitudes las atiende ' + esc(l.atiende_sus_solicitudes).toLowerCase()).join('. ') + '.') +
    inf.tratamientos.map(x => blk(esc(x.dato), 'Para qué: ' + esc(x.finalidad) + '.<br>Base: ' + esc(x.base) + '.<br>Origen: ' + esc(x.origen) + '.<br>A quién se comunica: ' + esc(x.destinatarios) + '.<br>Cuánto se guarda: ' + esc(x.conservacion) + '.')).join('') + '</section>';
}
async function enviarDerecho(tipo) {
  const datos = {tipo, comentario: valor('derecho-comentario') || null};
  if (tipo === 'rectificacion') Object.assign(datos, {campo: valor('rect-campo'), valor_correcto: valor('rect-valor') || null, descripcion: valor('rect-descripcion') || null});
  if (tipo === 'supresion') {
    datos.alcances = marcados('supr');
    if (datos.alcances.includes('acceso_local') && !confirm('Perderá el acceso a este local cuando atiendan la solicitud. ¿Enviarla?')) return;
  }
  if (tipo === 'oposicion') Object.assign(datos, {tratamientos: marcados('opo'), fundamento: valor('opo-fundamento') || null});
  try {
    const r = await api('/derechos', {method: 'POST', body: JSON.stringify(datos)});
    S.derecho = '';
    if (r.informe) S.informe = r.informe;
    S.solicitudes = await api('/derechos').catch(() => [r, ...(S.solicitudes || [])]);
    toast(r.informe ? 'Solicitud de acceso atendida: este es su informe' : 'Solicitud N.º ' + r.id + ' registrada. La atiende ' + r.responsable_texto.toLowerCase());
    render(true, true);
  } catch (e) { toast(e.message); }
}
async function responderAntecedentes(id) {
  try {
    await api('/derechos/' + id + '/responder', {method: 'POST', body: JSON.stringify({texto: valor('resp-' + id)})});
    S.solicitudes = await api('/derechos');
    toast('Antecedentes enviados'); render(true, true);
  } catch (e) { toast(e.message); }
}
async function guardarMiCorreo() {
  if (!valor('mi-correo') && S.yo.correo && !confirm('Si borra su correo dejará de recibir ahí los avisos de temperatura y las respuestas a sus solicitudes. ¿Borrarlo?')) return;
  try {
    const r = await api('/perfil/correo', {method:'POST', body:JSON.stringify({correo: valor('mi-correo')})});
    S.yo.correo = r.correo;
    render(true, true); toast(r.correo ? 'Correo guardado' : 'Correo retirado');
  } catch(e) { toast(e.message); }
}
async function consent(canal, v) { try { await api('/consentimiento', {method: 'POST', body: JSON.stringify({[canal]: v})}); toast((canal === 'sms' ? 'SMS' : 'WhatsApp') + (v ? ' activado' : ' desactivado')); } catch (e) { toast(e.message); } }
async function reactivarAvisosCorreo() {
  try { await api('/perfil/avisos-correo', {method:'POST'}); render(true, true); toast('Volverá a recibir avisos por correo'); }
  catch(e) { toast(e.message); }
}
async function guardarMiTelefono() {
  try {
    const r = await api('/perfil/telefono', {method:'POST', body:JSON.stringify({telefono:document.getElementById('mi-telefono').value})});
    S.yo.telefono = r.telefono;
    render(); toast(r.telefono ? 'Teléfono guardado' : 'Teléfono retirado');
  } catch(e) { toast(e.message); }
}

// Navegación y dibujo
function pintarNav() {
  const n = S.estado ? S.estado.alertas_abiertas.length : 0;
  const html = !S.yo ? '' : '<div class="nav-brand"><div class="brand">Nevvera</div><span>CADENA DE FRÍO</span></div><div class="nav-label">MI LOCAL</div><div class="nav-items">' +
    [['inicio', 'Panel'], ['alertas', 'Alertas'], ['historial', 'Historial'], ['local', 'Local']]
    .map(([v, t]) => '<button class="' + (S.tab === v ? 'on' : '') + '" ' + (S.tab === v ? 'aria-current="page" ' : '') + 'onclick="go(\'' + v + '\')">' + icono(v) + '<span>' + t + '</span>' +
      (v === 'alertas' && n ? '<span class="badge" aria-label="' + n + ' activas">' + n + '</span>' : '') + '</button>').join('') +
    '</div><div class="nav-footer"><span class="nav-mark">' + icono('excursion') + '</span><div><b>Cada grado importa.</b><span>Monitoreo de la cadena de frío</span></div></div>';
  const nav = document.getElementById('nav');
  if (nav.dataset.view !== S.tab || nav.dataset.html !== html) { nav.innerHTML = html; nav.dataset.view = S.tab; nav.dataset.html = html; }
}
const VISTAS = {inicio: vInicio, alerta: vAlerta, accion: vAccion, listo: vListo, equipo: vEquipo, alertas: vAlertas, historial: vHistorial, local: vLocal, privacidad: vPrivacidad};
let dibujo = 0;
// Lo que la persona lleva escrito y todavía no guarda: campos con un valor distinto del que traían al dibujarse
const claveCampo = e => e.id || (e.name ? e.name + '=' + e.value : '');
function camposEditados(main) {
  const inicial = e => e.tagName === 'SELECT' ? ([...e.options].find(o => o.defaultSelected) || e.options[0] || {}).value : e.defaultValue;
  const editado = e => e.type === 'checkbox' ? e.checked !== e.defaultChecked : e.value !== inicial(e);
  return new Map([...main.querySelectorAll('input,textarea,select')].filter(e => claveCampo(e) && editado(e))
    .map(e => [claveCampo(e), e.type === 'checkbox' ? e.checked : e.value]));
}
function reponerCampos(main, editados) {
  main.querySelectorAll('input,textarea,select').forEach(e => {
    const k = claveCampo(e);
    if (!k || !editados.has(k)) return;
    if (e.type === 'checkbox') { e.checked = editados.get(k); if (e.name) e.parentElement.classList.toggle('sel', e.checked); }
    else e.value = editados.get(k);
    if (e.id === 'rect-campo') mostrarRectificacion(e.value);
  });
}
// suave: mantiene la posición, el foco y las secciones abiertas. conservar: además, lo escrito sin guardar.
async function render(suave, conservar) {
  const version = ++dibujo;
  const main = document.getElementById('main');
  pintarNav();
  pintarConexion();
  document.getElementById('app').classList.toggle('sin-sesion', !S.yo || !!S.yo.privacidad_requerida);
  if (!S.yo) { main.innerHTML = vLogin(); return; }
  if (S.yo.privacidad_requerida && S.view !== 'privacidad') S.view = 'privacidad';
  const top = main.scrollTop, v = S.view, activo = document.activeElement, foco = activo && activo.id;
  const accionFoco = main.contains(activo) && activo.getAttribute('onclick');
  const detalles = [...main.querySelectorAll('details')].map(d => d.open);
  let html;
  try { html = await VISTAS[v](); } catch (e) { html = '<div class="card">' + esc(e.message) + '</div>'; }
  if (v !== S.view || version !== dibujo || !S.yo) return;
  const editados = conservar ? camposEditados(main) : null;
  main.innerHTML = html;
  if (editados) reponerCampos(main, editados);
  pintarCuenta();
  if (suave) { main.scrollTop = top; main.querySelectorAll('details').forEach((d, i) => { d.open = !!detalles[i]; }); }
  if (foco) { const el = document.getElementById(foco); if (el) el.focus({preventScroll: true}); }
  else if (suave && accionFoco) { const el = [...main.querySelectorAll('[onclick]')].find(e => e.getAttribute('onclick') === accionFoco); if (el) el.focus({preventScroll: true}); }
  tic();
}

// Contadores que se actualizan cada segundo sin redibujar
function tic() {
  pintarConexion();
  const a = document.getElementById('act'); if (a) a.textContent = 'Actualizado hace ' + dur((Date.now() - S.tras) / 1000);
  document.querySelectorAll('.cd').forEach(e => { const r = Math.max(0, Math.round(+e.dataset.fin - ahoraSrv())); e.textContent = r ? '(quedan ' + pad(Math.floor(r / 60)) + ':' + pad(r % 60) + ')' : ''; });
  if (S.view === 'accion' && S.t0) {
    const el = Math.floor((Date.now() - S.t0) / 1000), tb = document.getElementById('tb'), tl = document.getElementById('tl');
    if (tb) { tb.style.width = Math.min(100, el / 90 * 100) + '%'; tb.style.background = el > 90 ? 'var(--bad)' : el > 60 ? 'var(--warn)' : 'var(--ok)'; }
    if (tl) tl.textContent = el + ' s de 90 s';
  }
}
setInterval(tic, 1000);
setInterval(() => {
  if (!S.yo) return;
  refrescar(true);
  if (S.view === 'alerta') cargarAlerta();
  if (S.view === 'equipo') cargarEq();
}, 5000);

(async function () {
  try { S.salud = await (await fetch('/api/salud')).json(); } catch (e) {}
  // Solo en modo demostración: #demo/clave/vista[/id] abre directo esa pantalla (sirve para capturas)
  const m = location.hash.match(/^#demo\/([\w-]+)\/(\w+)(?:\/(\d+))?$/);
  if (m && S.salud && S.salud.demo) localStorage.setItem(CLAVE, m[1]);
  if (localStorage.getItem(CLAVE)) { try { S.yo = await api('/yo'); await refrescar(); } catch (e) {} }
  if (S.yo?.requiere_dos_pasos) return go('local');
  if (m && S.yo && S.salud.demo) {
    const v = {confirmar: 'alerta', bitacora: 'historial', reportes: 'historial', ajustes: 'local'}[m[2]] || m[2];
    if (v === 'alerta') { const a = +m[3] || (S.estado.alertas_abiertas[0] || {}).id; if (a) return verAlerta(a); }
    else if (v === 'equipo') return verEq(+m[3] || 3);
    else if (VISTAS[v]) { S.view = v; if (TABS.includes(v)) S.tab = v; }
  }
  render();
  if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(() => {});
})();

function vPrivacidad() {
  return '<div class="privacidad"><div class="privacidad-head"><div class="brand">Nevvera</div>' +
    '<button class="btn sm sec" onclick="salir()">Cerrar sesión</button></div>' +
    '<section class="card privacidad-card"><div class="privacidad-title"><h1>Aviso de privacidad</h1><span class="pill teal">Versión ' + esc(S.yo.privacidad_vigente) + '</span></div>' +
    '<p class="privacidad-intro">Nevvera usa los datos de las personas que operan el sistema para identificar acciones, controlar accesos y enviar avisos de temperatura.</p>' +
    '<div class="privacidad-grid">' +
    blk('Datos que usamos', 'Nombre, correo, teléfono, rol, turno y local. No se solicita RUT, dirección, ubicación del personal, fotos ni datos de pago.') +
    blk('Para qué se usan', 'Permitir el ingreso, atribuir acciones, administrar el local y enviar alertas por correo, WhatsApp o SMS cuando corresponda.') +
    blk('Uso de WhatsApp y SMS', 'Solo se envían avisos por WhatsApp o SMS si la persona entrega su consentimiento expreso. Puede retirarlo cuando quiera desde Mi local.') +
    blk('Conservación', 'Los datos se conservan según las reglas de baja y retención.') +
    blk('Responsable y encargado', 'El comercio que usa Nevvera es responsable del tratamiento de sus datos. Nevvera opera la plataforma como encargado del tratamiento.') +
    blk('Derechos', 'Puede pedir acceso, rectificación, supresión u oposición desde Mis datos personales. Las solicitudes quedan registradas y pueden ser atendidas por el dueño del local.') +
    '</div>' +
    blk('Transferencias internacionales', 'Los avisos por WhatsApp pueden tratarse por Meta, los SMS por Vonage y los correos por Google u otro proveedor contratado. Estas empresas pueden operar fuera de Chile; se deben aplicar contratos y garantías adecuadas.') +
    '<div class="privacidad-actions"><button class="btn" onclick="aceptarPrivacidad()">Aceptar aviso de privacidad</button></div></section></div>';
}

async function aceptarPrivacidad() {
  try {
    await api('/privacidad/aceptar', {method:'POST', body:JSON.stringify({version:S.yo.privacidad_vigente})});
    S.yo.privacidad_requerida = false;
    S.yo.privacidad_version = S.yo.privacidad_vigente;
    await refrescar();
    go(S.yo.requiere_dos_pasos ? 'local' : 'inicio');
  } catch(e) { toast(e.message); }
}
