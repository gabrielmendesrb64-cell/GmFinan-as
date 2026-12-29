/* Gráficos SVG leves e interativos (sem dependências externas) */
(function () {
  'use strict';
  var NS = 'http://www.w3.org/2000/svg';
  var reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  function brl(cents) {
    var v = (Math.abs(cents) / 100).toFixed(2).replace('.', ',').replace(/\B(?=(\d{3})+(?!\d))/g, '.');
    return (cents < 0 ? '-' : '') + 'R$ ' + v;
  }
  function short(cents) {
    var v = cents / 100;
    if (v >= 1e6) return (v / 1e6).toFixed(1).replace('.', ',') + ' mi';
    if (v >= 1e3) return (v / 1e3).toFixed(v >= 1e4 ? 0 : 1).replace('.', ',') + ' mil';
    return String(Math.round(v));
  }
  function el(name, attrs, parent) {
    var n = document.createElementNS(NS, name);
    for (var k in attrs) n.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(n);
    return n;
  }
  function niceMax(v) {
    if (v <= 0) return 100000;                       // R$ 1.000 em centavos
    var p = Math.pow(10, Math.floor(Math.log10(v)));
    var f = v / p;
    var n = f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10;
    return n * p;
  }
  function readJSON(id) {
    var s = document.getElementById(id);
    if (!s) return null;
    try { return JSON.parse(s.textContent); } catch (e) { return null; }
  }

  function cssVar(n, d) {
    var v = getComputedStyle(document.documentElement).getPropertyValue(n).trim();
    return v || d;
  }

  function barChart(host, data) {
    host.innerHTML = '';
    var W = Math.max(host.clientWidth, 280), H = W < 520 ? 250 : 300;
    var m = { t: 16, r: 8, b: 34, l: W < 520 ? 44 : 56 };
    var iw = W - m.l - m.r, ih = H - m.t - m.b;
    var max = niceMax(Math.max.apply(null, data.map(function (d) { return d.cents; })));
    var svg = el('svg', { viewBox: '0 0 ' + W + ' ' + H, width: W, height: H, role: 'presentation' }, host);
    var defs = el('defs', {}, svg);
    var g = el('linearGradient', { id: 'goldGrad', x1: 0, y1: 0, x2: 0, y2: 1 }, defs);
    el('stop', { offset: '0', 'stop-color': cssVar('--chart-1', '#f1f3f7') }, g);
    el('stop', { offset: '1', 'stop-color': cssVar('--chart-2', '#8d93a0') }, g);

    for (var i = 0; i <= 4; i++) {
      var y = m.t + ih - (ih * i / 4);
      el('line', { x1: m.l, x2: W - m.r, y1: y, y2: y, 'class': 'grid-line' }, svg);
      var t = el('text', { x: m.l - 10, y: y + 4, 'text-anchor': 'end', 'class': 'axis' }, svg);
      t.textContent = i === 0 ? '0' : short(max * i / 4);
    }
    var n = data.length, step = iw / n, bw = Math.min(40, Math.max(8, step * 0.58));
    var tip = document.createElement('div');
    tip.className = 'chart-tip';
    host.appendChild(tip);

    data.forEach(function (d, idx) {
      var cx = m.l + step * idx + step / 2;
      var h = d.cents > 0 ? Math.max(4, ih * d.cents / max) : 3;
      var x = cx - bw / 2, y = m.t + ih - h;
      var hit = el('rect', { x: m.l + step * idx, y: m.t, width: step, height: ih + 24, 'class': 'hit' }, svg);
      var bar = el('rect', { x: x, y: y, width: bw, height: h, rx: Math.min(8, bw / 2.4), 'class': 'col' + (d.cents ? '' : ' zero') }, svg);
      if (!reduce) bar.style.animationDelay = (idx * 45) + 'ms';
      if (n <= 12 || idx % Math.ceil(n / 12) === 0) {
        var lb = el('text', { x: cx, y: H - 10, 'text-anchor': 'middle', 'class': 'axis' }, svg);
        lb.textContent = n > 14 ? d.label_y : d.label;
      }
      function show() {
        bar.classList.add('on');
        tip.innerHTML = '<span>' + d.full + '</span><b>' + brl(d.cents) + '</b><small>' + d.count + ' pagamento' + (d.count === 1 ? '' : 's') + '</small>';
        tip.style.left = Math.min(Math.max(cx, 70), W - 70) + 'px';
        tip.style.top = (y) + 'px';
        tip.classList.add('show');
      }
      function hide() { bar.classList.remove('on'); tip.classList.remove('show'); }
      hit.addEventListener('mouseenter', show);
      hit.addEventListener('mouseleave', hide);
      hit.addEventListener('touchstart', show, { passive: true });
      hit.addEventListener('click', show);
    });
    document.addEventListener('touchstart', function (e) {
      if (!host.contains(e.target)) tip.classList.remove('show');
    }, { passive: true });
  }

  function donut(host, d) {
    host.innerHTML = '';
    var parts = [
      { k: 'paid', label: 'Recebido', v: d.paid, c: cssVar('--chart-paid', '#4cc38a') },
      { k: 'pending', label: 'Pendente no prazo', v: d.pending, c: cssVar('--chart-pending', '#c3c8d2') },
      { k: 'late', label: 'Em atraso', v: d.late, c: cssVar('--chart-late', '#ef6a5b') }
    ];
    var total = parts.reduce(function (s, p) { return s + p.v; }, 0);
    var size = 200, r = 78, sw = 22, C = 2 * Math.PI * r;
    var svg = el('svg', { viewBox: '0 0 ' + size + ' ' + size, role: 'img', 'aria-label': 'Composição da carteira' }, host);
    el('circle', { cx: 100, cy: 100, r: r, fill: 'none', stroke: cssVar('--line', 'rgba(255,255,255,.07)'), 'stroke-width': sw }, svg);
    var pct = total ? Math.round(d.paid * 100 / total) : 0;
    var off = 0;
    if (total) {
      parts.forEach(function (p, i) {
        if (p.v <= 0) return;
        var len = C * p.v / total, gap = parts.filter(function (q) { return q.v > 0; }).length > 1 ? 3 : 0;
        var c = el('circle', {
          cx: 100, cy: 100, r: r, fill: 'none', stroke: p.c, 'stroke-width': sw, 'stroke-linecap': 'butt',
          'stroke-dasharray': Math.max(len - gap, 0.5) + ' ' + C, 'stroke-dashoffset': -off,
          transform: 'rotate(-90 100 100)', 'class': 'donut-seg'
        }, svg);
        c.style.animationDelay = (i * 150) + 'ms';
        c.appendChild(Object.assign(document.createElementNS(NS, 'title'), { textContent: p.label + ': ' + brl(p.v) }));
        off += len;
      });
    }
    el('text', { x: 100, y: 106, 'class': 'donut-center' }, svg).textContent = pct + '%';
    el('text', { x: 100, y: 128, 'class': 'donut-sub' }, svg).textContent = 'recebido';
    var ul = document.createElement('ul');
    ul.className = 'legend';
    parts.forEach(function (p) {
      var li = document.createElement('li');
      li.innerHTML = '<i style="background:' + p.c + '"></i>' + p.label + '<b>' + brl(p.v) + '</b>';
      ul.appendChild(li);
    });
    host.appendChild(ul);
  }

  function init() {
    var m = document.getElementById('chart-monthly'), md = readJSON('data-monthly');
    if (m && md) {
      barChart(m, md);
      var t, w = m.clientWidth;
      window.addEventListener('resize', function () {
        clearTimeout(t);
        t = setTimeout(function () { if (m.clientWidth !== w) { w = m.clientWidth; barChart(m, md); } }, 150);
      });
    }
    var dn = document.getElementById('chart-donut'), dd = readJSON('data-donut');
    if (dn && dd) donut(dn, dd);
    document.addEventListener('gm-theme', function () {
      if (m && md) barChart(m, md);
      if (dn && dd) donut(dn, dd);
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
