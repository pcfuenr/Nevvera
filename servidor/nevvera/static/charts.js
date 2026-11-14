// Temperatura sobre una escala continua; los intervalos sin datos quedan abiertos.
function cubetas(lect, desde, hasta, n) {
  const paso = (hasta - desde) / n, acc = Array.from({length: n}, () => [0, 0]);
  if (!(paso > 0)) return acc.map(() => null);
  lect.forEach(([ts, t]) => {
    if (!Number.isFinite(t) || ts < desde || ts > hasta) return;
    const i = Math.min(n - 1, Math.floor((ts - desde) / paso));
    acc[i][0] += t; acc[i][1]++;
  });
  return acc.map(a => a[1] ? a[0] / a[1] : null);
}

function grafLinea(puntos, limite, desde, hasta, intervalo, titulo, nota) {
  const datos = puntos.filter(p => Number.isFinite(p.valor));
  if (!datos.length) return '<div class="vacio">Sin lecturas en este período.</div>';
  const W = 480, H = 224, L = 48, R = 14, T = 22, B = 32;
  const ancho = W - L - R, alto = H - T - B;
  let min = Math.min(limite, ...datos.map(p => p.valor));
  let max = Math.max(limite, ...datos.map(p => p.valor));
  const margen = Math.max((max - min) * .16, .5);
  min -= margen; max += margen;
  const bruto = (max - min) / 4, magnitud = Math.pow(10, Math.floor(Math.log10(bruto)));
  const paso = [1, 2, 2.5, 5, 10].find(n => n * magnitud >= bruto) * magnitud;
  min = Math.floor(min / paso) * paso; max = Math.ceil(max / paso) * paso;
  if (!(hasta > desde)) { desde -= intervalo / 2; hasta += intervalo / 2; }
  const x = ts => L + (ts - desde) / (hasta - desde) * ancho;
  const y = v => T + (max - v) / (max - min) * alto;
  const f = v => v.toFixed(2);
  const decimales = Number.isInteger(paso) ? 0 : Math.max(0, -Math.floor(Math.log10(magnitud))) + (paso / magnitud === 2.5 ? 1 : 0);
  const aria = titulo + '. Entre ' + fmt(Math.min(...datos.map(p => p.valor))) + ' y ' +
    fmt(Math.max(...datos.map(p => p.valor))) + ' grados Celsius. Límite ' + fmt(limite) + ' grados.';
  let svg = '<svg class="graf chart-svg" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="' + esc(aria) + '">';
  svg += '<text x="' + (L - 12) + '" y="12" text-anchor="end" class="chart-axis">°C</text>';
  for (let v = min; v <= max + paso / 100; v += paso) {
    svg += '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + f(y(v)) + '" y2="' + f(y(v)) + '" class="chart-grid"/>' +
      '<text x="' + (L - 12) + '" y="' + f(y(v) + 4) + '" text-anchor="end" class="chart-axis">' + fmt(Math.abs(v) < paso / 100 ? 0 : v, decimales) + '</text>';
  }
  svg += '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + f(y(limite)) + '" y2="' + f(y(limite)) + '" class="chart-limit"/>';
  // Cada tramo requiere tiempos consecutivos y lecturas válidas.
  let grupos = [], grupo = [];
  puntos.forEach((p, i) => {
    if (!Number.isFinite(p.valor)) { if (grupo.length) grupos.push(grupo); grupo = []; return; }
    if (grupo.length && p.ts - puntos[i - 1].ts > intervalo * 1.5) { grupos.push(grupo); grupo = []; }
    grupo.push(p);
  });
  if (grupo.length) grupos.push(grupo);
  grupos.forEach(g => {
    if (g.length > 1) {
      const path = g.map((p, i) => (i ? 'L' : 'M') + f(x(p.ts)) + ',' + f(y(p.valor))).join(' ');
      svg += '<path d="' + path + '" class="chart-line"/>';
      for (let i = 1; i < g.length; i++) {
        const a = g[i - 1], b = g[i];
        if (a.valor <= limite && b.valor <= limite) continue;
        let ax = x(a.ts), ay = y(a.valor), bx = x(b.ts), by = y(b.valor);
        if ((a.valor > limite) !== (b.valor > limite)) {
          const cruce = ax + (bx - ax) * (limite - a.valor) / (b.valor - a.valor);
          if (a.valor <= limite) { ax = cruce; ay = y(limite); }
          else { bx = cruce; by = y(limite); }
        }
        svg += '<path d="M' + f(ax) + ',' + f(ay) + ' L' + f(bx) + ',' + f(by) + '" class="chart-line chart-over"/>';
      }
    }
    g.forEach((p, i) => {
      const visible = g.length === 1 || i === g.length - 1;
      svg += '<circle cx="' + f(x(p.ts)) + '" cy="' + f(y(p.valor)) + '" r="' + (visible ? 3.5 : 5) + '" class="' +
        (visible ? 'chart-dot' + (p.valor > limite ? ' chart-over' : '') : 'chart-hit') + '"><title>' +
        esc(fecha(p.ts)) + ': ' + fmt(p.valor) + ' °C</title></circle>';
    });
  });
  [0, .5, 1].forEach((ratio, i) => {
    const ts = desde + (hasta - desde) * ratio;
    const etiqueta = hasta - desde > 86400 ? fecha(ts).split(' · ')[0] : hhmm(ts);
    svg += '<text x="' + f(L + ancho * ratio) + '" y="' + (H - 9) + '" text-anchor="' +
      ['start', 'middle', 'end'][i] + '" class="chart-axis">' + esc(etiqueta) + '</text>';
  });
  svg += '</svg>';
  const huecos = grupos.length > 1 || puntos.some(p => !Number.isFinite(p.valor));
  return '<div class="chart-legend"><span><i></i>Temperatura</span><span><i class="chart-key-limit"></i>Límite ' + fmt(limite) + ' °C</span></div>' + svg +
    '<p class="chart-note">' + esc(nota) + (huecos ? ' Los espacios indican períodos sin datos.' : '') + '</p>';
}

function graf2h(l) {
  if (!l) return cargando();
  const paso = (l.hasta - l.desde) / 24;
  const puntos = cubetas(l.lecturas, l.desde, l.hasta, 24).map((valor, i) => ({ts: l.desde + (i + .5) * paso, valor}));
  return grafLinea(puntos, l.limite_c, l.desde, l.hasta, paso, 'Temperatura de las últimas 2 horas', 'Promedios de 5 minutos.');
}

function grafSerie(s, txt) {
  if (!s) return cargando();
  if (!s.puntos.length) return '<div class="vacio">Aún no hay horas completas con datos.</div>';
  const puntos = s.puntos.map(p => ({ts: p.hora, valor: p.media})).sort((a, b) => a.ts - b.ts);
  return grafLinea(puntos, s.limite_c, puntos[0].ts, puntos[puntos.length - 1].ts, 3600, txt,
    'Promedios por hora · ' + fecha(puntos[0].ts) + ' a ' + fecha(puntos[puntos.length - 1].ts) + '.');
}
