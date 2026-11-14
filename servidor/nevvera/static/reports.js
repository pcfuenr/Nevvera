// Historial y reportes. El CSV completo alimenta tanto la tabla como la impresión.
function leerCSV(texto) {
  const filas = []; let fila = [], campo = '', comillas = false;
  texto = String(texto).replace(/^\uFEFF/, '');
  for (let i = 0; i < texto.length; i++) {
    const c = texto[i];
    if (c === '"') {
      if (comillas && texto[i + 1] === '"') { campo += '"'; i++; }
      else if (comillas || !campo.length) comillas = !comillas;
      else campo += c;
    } else if (c === ',' && !comillas) { fila.push(campo); campo = ''; }
    else if ((c === '\n' || c === '\r') && !comillas) {
      if (c === '\r' && texto[i + 1] === '\n') i++;
      fila.push(campo); if (fila.some(v => v !== '')) filas.push(fila);
      fila = []; campo = '';
    } else campo += c;
  }
  if (campo.length || fila.length) { fila.push(campo); filas.push(fila); }
  return filas;
}

function datosReporte(csv) {
  const temperaturas = [], alertas = []; let seccion = '', hash = '';
  for (const fila of leerCSV(csv)) {
    if (fila[0] === 'hora_utc' && fila[1] === 'equipo') { seccion = 'temperaturas'; continue; }
    if (fila[0] === 'alerta' && fila[1] === 'equipo') { seccion = 'alertas'; continue; }
    if (fila[0] === 'sha256') { hash = fila[1] || ''; continue; }
    if (seccion === 'temperaturas') temperaturas.push(fila);
    else if (seccion === 'alertas') alertas.push(fila);
  }
  return {temperaturas, alertas, hash};
}

function fechaReporte(iso) {
  if (!iso) return 'Pendiente';
  // Las fechas del CSV son UTC aunque el servidor no añada el sufijo Z.
  const texto = String(iso).trim();
  const sinZona = /^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,3})?)?$/.test(texto);
  const fecha = new Date(sinZona ? texto.replace(' ', 'T') + 'Z' : texto);
  return Number.isNaN(fecha.getTime()) ? iso : fecha.toISOString().slice(0, 16).replace('T', ' ');
}

function tablasReporte(r) {
  const tipo = {excursion: 'Fuera de rango', deriva: 'Aumento sostenido', sin_datos: 'Sin datos'};
  let h = '<section class="report-section"><h3>Temperaturas por hora <span>' + r.temperaturas.length + ' registros</span></h3>';
  h += r.temperaturas.length ? '<div class="report-scroll" tabindex="0" role="region" aria-label="Tabla de temperaturas"><table class="report-table"><caption>Temperatura media de cada equipo por hora. Fechas y horas en UTC.</caption><thead><tr><th scope="col">Fecha y hora · UTC</th><th scope="col">Equipo</th><th scope="col" class="num">Media · °C</th><th scope="col" class="num">Lecturas</th></tr></thead><tbody>' +
    r.temperaturas.map(f => '<tr><td class="num">' + esc(fechaReporte(f[0])) + '</td><th scope="row">' + esc(f[1]) + '</th><td class="num">' + esc(f[2]) + '</td><td class="num">' + esc(f[3]) + '</td></tr>').join('') + '</tbody></table></div>' : '<p class="report-empty">No hay medias horarias para este período.</p>';
  h += '</section><section class="report-section"><h3>Alertas del período <span>' + r.alertas.length + ' registros</span></h3>';
  h += r.alertas.length ? '<div class="report-scroll" tabindex="0" role="region" aria-label="Tabla de alertas"><table class="report-table report-alerts"><caption>Alertas y acciones registradas. Fechas y horas en UTC.</caption><thead><tr><th scope="col">Equipo / alerta</th><th scope="col">Tipo</th><th scope="col">Inicio / cierre · UTC</th><th scope="col">Respuesta</th><th scope="col">Causa y acciones</th></tr></thead><tbody>' +
    r.alertas.map(f => '<tr><th scope="row">' + esc(f[1]) + '<small>#' + esc(f[0]) + '</small></th><td>' + esc(tipo[f[2]] || f[2]) + '</td><td class="num">' + esc(fechaReporte(f[3])) + '<small>' + esc(fechaReporte(f[4])) + '</small></td><td class="num">' + (f[5] ? esc(f[5]) + ' s' : '—') + '</td><td>' + esc(f[6] || 'Sin registrar') + (f[7] ? '<small>' + esc(f[7]) + '</small>' : '') + '</td></tr>').join('') + '</tbody></table></div>' : '<p class="report-empty">No se registraron alertas en este período.</p>';
  return h + '</section>';
}

let solicitudHistorial = 0;
async function vHistorial() {
  const solicitud = ++solicitudHistorial, usuario = S.yo, horas = S.horasRep;
  const actual = () => solicitud === solicitudHistorial && S.yo === usuario &&
    S.view === 'historial' && S.horasRep === horas;
  if (!usuario) return '';
  let csvReporte = '', reporte = null;
  let h = hdr() + '<div class="col history-content">';
  if (usuario.rol !== 'lectura') {
    const csv = await api('/reporte.csv?horas=' + horas);
    if (!actual()) return '';
    const r = datosReporte(csv);
    csvReporte = csv;
    reporte = {datos: r, horas, local: S.estado?.local || usuario.local || '', generado: new Date().toISOString()};
    h += '<div class="report-heading"><div><h1>Historial</h1><p class="mut">Reportes y actividad de su local.</p></div></div>' +
      '<section class="card report-card" aria-labelledby="report-title"><div class="report-top"><div><span class="report-eyebrow">REPORTES</span><h2 id="report-title">Temperaturas y alertas</h2></div>' +
      '<div class="seg" role="group" aria-label="Período del reporte">' +
      '<button class="' + (horas === 24 ? 'on' : '') + '" aria-pressed="' + (horas === 24) + '" onclick="S.horasRep=24;render()">24 h</button><button class="' + (horas === 168 ? 'on' : '') + '" aria-pressed="' + (horas === 168) + '" onclick="S.horasRep=168;render()">7 días</button></div></div>' +
      '<p class="mut report-description">Consulte el registro completo o guarde una copia para sus controles.</p>' +
      '<div class="report-stats"><div><strong class="num">' + r.temperaturas.length + '</strong><span>registros horarios</span></div><div><strong class="num">' + r.alertas.length + '</strong><span>alertas registradas</span></div><div><strong>' + (horas === 24 ? '24 horas' : '7 días') + '</strong><span>período seleccionado</span></div></div>' +
      '<div class="report-actions"><button class="btn" onclick="imprimirReporte()">Imprimir / guardar PDF</button><button class="btn sec" onclick="descargar()">Descargar CSV</button></div>' +
      '<details class="report-details"><summary>Ver reporte completo</summary>' + tablasReporte(r) + '</details>' +
      '<details class="report-details report-verification"><summary>Información de verificación</summary><p class="mut">Código SHA-256 incluido en el CSV para verificar su contenido.</p><div class="hash">' + esc(r.hash) + '</div></details></section>';
  } else h += '<div class="report-heading"><h1>Historial</h1><p class="mut">Actividad registrada en su local.</p></div>';
  const [ev, v] = await Promise.all([api('/bitacora?limite=60'), api('/bitacora/verificar')]);
  if (!actual()) return '';
  // Publicar la descarga y la impresión juntas, solo cuando esta vista sigue vigente.
  S.csv = csvReporte;
  S.reporte = reporte;
  h += '<div class="history-heading"><h2>Bitácora de actividad</h2><span class="mut">Últimos ' + ev.length + ' registros</span></div>' +
    '<div class="history-integrity ' + (v.integra ? 'ok' : 'bad') + '"><span class="integrity-dot" aria-hidden="true"></span><div><b>' +
    (v.integra ? 'Registros verificados' : 'Se detectó una alteración') + '</b><details><summary>Ver detalles de integridad</summary><p>' +
    (v.integra ? v.registros + ' registros comprobados. Cada registro está vinculado al anterior mediante un código SHA-256.' : 'La cadena de verificación se interrumpe en el registro #' + v.roto_en + '.') + '</p></details></div></div>';
  const tonoEv = t => ({'Alerta': 'bad', 'Acción': 'ok', 'Recuperación': 'ok', 'Recepción': 'ok', 'Notificación': 'teal'})[t] || 'gray';
  h += '<div class="tl">' + (ev.length ? ev.map(e => '<article class="log d-' + tonoEv(e.tipo) + (!v.integra && e.n >= v.roto_en ? ' roto' : '') + '"><div class="row"><b>' + esc(e.tipo) + '</b><span class="mut num">' + fecha(e.ts) + '</span></div><div class="log-x">' + esc(e.texto) + '</div>' +
    '<div class="log-m">' + esc(e.actor) + '<details class="event-details"><summary>Registro #' + e.n + '</summary><span class="hash">' + esc(e.hash) + '</span></details></div></article>').join('') : '<p class="report-empty">Todavía no hay actividad registrada.</p>') + '</div>';
  return h + '</div>';
}

function prepararImpresion() {
  if (!S.yo || S.view !== 'historial' || S.yo.rol === 'lectura' || !S.reporte) return;
  limpiarImpresion();
  const r = S.reporte, hoja = document.createElement('article');
  hoja.id = 'nevvera-print-report';
  hoja.className = 'printarea';
  hoja.innerHTML = '<header class="report-print-header"><span>Nevvera · Cadena de frío</span><h1>Reporte de temperaturas y alertas</h1><p>' + esc(r.local) + '</p><div class="report-print-meta">Período: últimas ' + r.horas + ' horas · Generado: ' + esc(fechaReporte(r.generado)) + ' UTC</div></header>' +
    tablasReporte(r.datos) + '<footer class="report-print-footer"><b>Verificación del CSV original</b><p>Este reporte presenta todos los registros del archivo exportado. El código siguiente corresponde al CSV original.</p><div class="hash">SHA-256: ' + esc(r.datos.hash) + '</div></footer>';
  document.body.appendChild(hoja);
  document.body.classList.add('printing-report');
}
function limpiarImpresion() {
  document.getElementById('nevvera-print-report')?.remove();
  document.body.classList.remove('printing-report');
}
function imprimirReporte() {
  if (!S.reporte) return;
  prepararImpresion();
  window.print();
}
window.addEventListener('beforeprint', prepararImpresion);
window.addEventListener('afterprint', limpiarImpresion);

function descargar() {
  const url = URL.createObjectURL(new Blob([S.csv], {type: 'text/csv;charset=utf-8'}));
  const a = document.createElement('a'); a.href = url; a.download = 'nevvera_reporte.csv'; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
