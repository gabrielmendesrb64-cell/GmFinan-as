/* GM Finanças — comportamento da interface */
(function () {
  'use strict';
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var csrf = document.body.getAttribute('data-csrf');
  var todayISO = document.body.getAttribute('data-today');
  var reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  function brl(cents) {
    var v = (Math.abs(cents) / 100).toFixed(2).replace('.', ',').replace(/\B(?=(\d{3})+(?!\d))/g, '.');
    return (cents < 0 ? '-' : '') + 'R$ ' + v;
  }
  function addDays(iso, n) {
    var d = new Date(iso + 'T12:00:00'); d.setDate(d.getDate() + n);
    return d.toISOString().slice(0, 10);
  }

  /* ---------- toasts ---------- */
  var stack = $('#toasts');
  function dismiss(t) { t.classList.add('out'); setTimeout(function () { t.remove(); }, 350); }
  function toast(msg, type) {
    var t = document.createElement('div');
    t.className = 'toast toast-' + (type || 'info');
    t.setAttribute('role', 'status');
    t.innerHTML = '<span class="toast-icon"></span><span class="toast-text"></span><button type="button" class="toast-x" aria-label="Fechar">&times;</button>';
    t.querySelector('.toast-text').textContent = msg;
    stack.appendChild(t);
    arm(t);
  }
  function arm(t) {
    var x = t.querySelector('.toast-x');
    if (x) x.addEventListener('click', function () { dismiss(t); });
    setTimeout(function () { if (t.isConnected) dismiss(t); }, t.classList.contains('toast-error') ? 9000 : 6000);
  }
  $$('.toast', stack).forEach(arm);

  /* ---------- máscara de dinheiro ---------- */
  function maskMoney(input) {
    var d = input.value.replace(/\D/g, '').replace(/^0+/, '');
    if (!d) { input.value = ''; return; }
    while (d.length < 3) d = '0' + d;
    var int = d.slice(0, -2).replace(/\B(?=(\d{3})+(?!\d))/g, '.');
    input.value = int + ',' + d.slice(-2);
  }
  document.addEventListener('input', function (e) {
    if (e.target.matches && e.target.matches('[data-money]')) maskMoney(e.target);
  });

  /* ---------- formulários: helpers ---------- */
  function clearErrors(form) {
    $$('.field.invalid', form).forEach(function (f) { f.classList.remove('invalid'); });
    $$('.field-error', form).forEach(function (p) { p.hidden = true; p.textContent = ''; });
    var a = $('.form-alert', form); if (a) { a.hidden = true; a.textContent = ''; }
  }
  function showErrors(form, errors, message) {
    var first = null, left = [];
    Object.keys(errors || {}).forEach(function (k) {
      var f = $('[data-field="' + k + '"]', form);
      if (f) {
        f.classList.add('invalid');
        var p = $('.field-error', f); p.textContent = errors[k]; p.hidden = false;
        if (!first) first = f;
      } else left.push(errors[k]);
    });
    var alert = $('.form-alert', form);
    var text = left.length ? left.join(' ') : (first ? '' : message);
    if (alert && text) { alert.textContent = text; alert.hidden = false; }
    if (first) { var i = $('input,textarea,select', first); if (i) i.focus(); }
  }
  function busy(btn, on) { if (!btn) return; btn.disabled = on; btn.classList.toggle('loading', on); }

  /* ---------- envio via fetch (data-ajax) ---------- */
  document.addEventListener('submit', function (e) {
    var form = e.target;
    if (form.hasAttribute('data-once')) {          // formulários comuns: evita duplo clique
      var b = $('[data-submit]', form); if (b) setTimeout(function () { busy(b, true); }, 0);
      return;
    }
    if (!form.hasAttribute('data-ajax')) return;
    e.preventDefault();
    clearErrors(form);
    var btn = $('[data-submit]', form);
    busy(btn, true);
    fetch(form.action, {
      method: 'POST', body: new FormData(form), credentials: 'same-origin',
      headers: { 'X-Requested-With': 'fetch', 'Accept': 'application/json', 'X-CSRF-Token': csrf }
    }).then(function (r) {
      return r.json().catch(function () { return { ok: false, message: 'Resposta inesperada do servidor.' }; })
        .then(function (j) { j.status = r.status; return j; });
    }).then(function (j) {
      if (j.ok) {
        if (j.redirect) window.location.href = j.redirect; else window.location.reload();
        return;
      }
      if (j.status === 401 && j.login) { window.location.href = j.login; return; }
      busy(btn, false);
      showErrors(form, j.errors, j.message || 'Não foi possível concluir.');
      if (!Object.keys(j.errors || {}).length) toast(j.message || 'Não foi possível concluir.', 'error');
    }).catch(function () {
      busy(btn, false);
      showErrors(form, {}, 'Sem conexão com o servidor. Verifique sua internet e tente novamente.');
    });
  });

  /* ---------- modais ---------- */
  var openModal = null, lastFocus = null;
  function show(id) {
    var m = document.getElementById(id); if (!m) return null;
    lastFocus = document.activeElement;
    m.hidden = false; openModal = m; document.body.classList.add('modal-open');
    var form = $('form', m); if (form) clearErrors(form);
    return m;
  }
  function hide(m) {
    m = m || openModal; if (!m) return;
    m.hidden = true; openModal = null; document.body.classList.remove('modal-open');
    if (lastFocus && lastFocus.focus) lastFocus.focus();
  }
  function focusFirst(m) {
    setTimeout(function () {
      var f = $('input:not([type=hidden]):not([type=radio]),textarea,select,.btn-danger', m); if (f) f.focus();
    }, 60);
  }
  function setField(form, name, val) { var i = form.elements[name]; if (i) i.value = val == null ? '' : val; }

  function openDebtor(btn, m) {
    var form = $('form', m), edit = btn.dataset.mode === 'edit';
    if (!form.dataset.createAction) form.dataset.createAction = form.getAttribute('action');
    form.reset();
    form.action = edit ? btn.dataset.action : form.dataset.createAction;
    $('[data-title]', m).textContent = edit ? 'Editar devedor' : 'Adicionar devedor';
    $('[data-subtitle]', m).textContent = edit ? 'Atualize os dados do cadastro.' : 'Cadastre quem deve dinheiro a você e o valor da dívida.';
    $('[data-submit-label]', m).textContent = edit ? 'Salvar alterações' : 'Salvar devedor';
    if (edit) {
      setField(form, 'name', btn.dataset.name); setField(form, 'contact', btn.dataset.contact);
      setField(form, 'total', btn.dataset.total); setField(form, 'created_date', btn.dataset.created);
      setField(form, 'due_date', btn.dataset.due); setField(form, 'description', btn.dataset.description);
      setField(form, 'notes', btn.dataset.notes);
    } else {
      setField(form, 'created_date', todayISO); setField(form, 'due_date', addDays(todayISO, 30));
    }
  }

  function openPayment(btn, m) {
    var form = $('form', m), edit = btn.dataset.mode === 'edit';
    form.reset();
    form.action = btn.dataset.action;
    setField(form, 'return_to', btn.dataset.return || '');
    $('[data-title]', m).textContent = edit ? 'Editar pagamento' : 'Registrar pagamento';
    $('[data-subtitle]', m).textContent = btn.dataset.name || '';
    $('[data-submit-label]', m).textContent = edit ? 'Salvar alterações' : 'Registrar pagamento';
    var strip = $('[data-balance]', m), val = $('[data-balance-value]', m), fill = $('[data-fill-remaining]', m),
        hint = $('[data-amount-hint]', m);
    fill.hidden = true; hint.hidden = true; strip.hidden = false;
    fill.onclick = null;
    if (edit) {
      setField(form, 'amount', btn.dataset.amount); setField(form, 'paid_date', btn.dataset.date);
      setField(form, 'notes', btn.dataset.notes);
      $$('input[name=method]', form).forEach(function (r) { r.checked = (r.value === btn.dataset.method); });
      strip.firstElementChild.textContent = 'Valor máximo permitido';
      val.textContent = btn.dataset.max;
    } else {
      setField(form, 'paid_date', todayISO);
      strip.firstElementChild.textContent = 'Saldo restante';
      val.textContent = btn.dataset.remainingLabel;
      fill.hidden = false;
      fill.onclick = function () {
        var i = form.elements.amount; i.value = btn.dataset.remaining; maskMoney(i); i.focus();
      };
      hint.textContent = 'Se a pessoa pagar o saldo inteiro, a dívida será marcada como quitada.';
      hint.hidden = false;
    }
  }

  function openExpense(btn, m) {
    var form = $('form', m), edit = btn.dataset.mode === 'edit';
    if (!form.dataset.createAction) form.dataset.createAction = form.getAttribute('action');
    form.reset();
    form.action = edit ? btn.dataset.action : form.dataset.createAction;
    $('[data-title]', m).textContent = edit ? 'Editar gasto' : 'Novo gasto';
    $('[data-submit-label]', m).textContent = edit ? 'Salvar alterações' : 'Salvar gasto';
    if (edit) {
      setField(form, 'description', btn.dataset.description); setField(form, 'amount', btn.dataset.amount);
      setField(form, 'spent_date', btn.dataset.date); setField(form, 'category', btn.dataset.category);
      setField(form, 'card', btn.dataset.card); setField(form, 'notes', btn.dataset.notes);
      $$('input[name=method]', form).forEach(function (r) { r.checked = (r.value === btn.dataset.method); });
    } else {
      setField(form, 'spent_date', todayISO);
      if (btn.dataset.method) $$('input[name=method]', form).forEach(function (r) { r.checked = (r.value === btn.dataset.method); });
    }
    syncCardField(form);
  }
  function syncCardField(form) {
    var sel = $('input[name=method]:checked', form), box = $('[data-card-field]', form);
    if (box) box.hidden = !(sel && sel.value.indexOf('Cartão') === 0);
  }
  document.addEventListener('change', function (e) {
    if (e.target.name === 'method' && e.target.form && e.target.form.querySelector('[data-card-field]')) syncCardField(e.target.form);
  });

  function openConfirm(btn, m) {
    var form = $('form', m);
    form.action = btn.dataset.action;
    setField(form, 'return_to', btn.dataset.return || '');
    $('[data-title]', m).textContent = btn.dataset.title || 'Confirmar exclusão';
    $('[data-text]', m).textContent = btn.dataset.text || '';
    $('[data-submit-label]', m).textContent = btn.dataset.label || 'Excluir';
  }

  document.addEventListener('click', function (e) {
    var opener = e.target.closest('[data-open]');
    if (opener) {
      e.preventDefault();
      document.body.classList.remove('nav-open');
      var m = show(opener.dataset.open); if (!m) return;
      if (m.id === 'modal-debtor') openDebtor(opener, m);
      else if (m.id === 'modal-payment') openPayment(opener, m);
      else if (m.id === 'modal-expense') openExpense(opener, m);
      else if (m.id === 'modal-confirm') openConfirm(opener, m);
      focusFirst(m);
      return;
    }
    if (e.target.closest('[data-close]')) { hide(); return; }
    if (e.target.closest('[data-nav-close]')) { document.body.classList.remove('nav-open'); return; }
    if (e.target.closest('#menu-btn')) { document.body.classList.toggle('nav-open'); return; }

    var pw = e.target.closest('[data-toggle-password]');
    if (pw) {
      var input = $('input', pw.parentElement); input.type = input.type === 'password' ? 'text' : 'password';
      pw.setAttribute('aria-label', input.type === 'password' ? 'Mostrar senha' : 'Ocultar senha');
      return;
    }
    var row = e.target.closest('tr[data-href]');
    if (row && !e.target.closest('a,button,input,select,textarea')) window.location.href = row.dataset.href;
  });

  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') { if (openModal) hide(); else document.body.classList.remove('nav-open'); }
    if (e.key === 'Tab' && openModal) {                     // mantém o foco dentro do modal
      var f = $$('a[href],button:not([disabled]),input:not([type=hidden]):not([disabled]),textarea,select', openModal)
        .filter(function (n) { return n.offsetParent !== null; });
      if (!f.length) return;
      var first = f[0], last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
  });

  /* ---------- busca com envio automático ---------- */
  $$('[data-autosubmit]').forEach(function (inp) {
    var t, last = inp.value;
    inp.addEventListener('input', function () {
      clearTimeout(t);
      t = setTimeout(function () { if (inp.value !== last) inp.form.submit(); }, 450);
    });
    if (inp.value) { inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length); }
  });

  /* ---------- contadores animados ---------- */
  function countUp(node) {
    var target = parseInt(node.dataset.value, 10), money = node.dataset.countup === 'money';
    if (isNaN(target) || reduce || target === 0) return;
    var dur = 1100, start = null;
    function frame(ts) {
      if (start === null) start = ts;
      var p = Math.min((ts - start) / dur, 1), eased = 1 - Math.pow(1 - p, 4);
      var v = Math.round(target * eased);
      node.textContent = money ? brl(v) : String(v);
      if (p < 1) requestAnimationFrame(frame); else node.textContent = money ? brl(target) : String(target);
    }
    requestAnimationFrame(frame);
  }
  $$('[data-countup]').forEach(countUp);

  /* ---------- reabre o modal de pagamento via ?pagar=1 não é necessário; nada mais a inicializar ---------- */

  window.gmToast = toast;

  /* ---- tema claro/escuro ---- */
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-theme-toggle]');
    if (!b) return;
    var next = document.documentElement.getAttribute('data-theme') === 'light' ? 'dark' : 'light';
    document.documentElement.setAttribute('data-theme', next);
    try { localStorage.setItem('gm-theme', next); } catch (err) {}
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', next === 'light' ? '#f3f4f6' : '#0a0b0d');
    document.dispatchEvent(new CustomEvent('gm-theme', { detail: next }));
  });

  /* ---- copiar texto (mensagem de cobrança) ---- */
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-copy]');
    if (!b) return;
    var text = b.getAttribute('data-copy');
    var done = function () { if (window.gmToast) window.gmToast('Mensagem copiada.', 'success'); };
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(done, done);
    else { var ta = document.createElement('textarea'); ta.value = text; document.body.appendChild(ta); ta.select(); try { document.execCommand('copy'); } catch (err) {} ta.remove(); done(); }
  });
})();
