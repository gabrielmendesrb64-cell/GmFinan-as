/* GM FINANÇAS — interações da interface (sem scripts inline, compatível com CSP) */
(function () {
  "use strict";

  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };

  /* ---------- menu lateral no celular ---------- */
  $$("[data-nav-toggle]").forEach(function (btn) {
    btn.addEventListener("click", function () { document.body.classList.toggle("nav-open"); });
  });
  var scrim = $(".scrim");
  if (scrim) scrim.addEventListener("click", function () { document.body.classList.remove("nav-open"); });

  /* ---------- mensagens (flash) ---------- */
  $$(".flash").forEach(function (el) {
    var close = function () { el.classList.add("hide"); setTimeout(function () { el.remove(); }, 300); };
    var btn = $("button", el);
    if (btn) btn.addEventListener("click", close);
    if (!el.classList.contains("error")) setTimeout(close, 6000);
  });

  /* ---------- barras de progresso ---------- */
  $$("[data-pct]").forEach(function (el) {
    var v = Math.max(0, Math.min(100, parseFloat(el.getAttribute("data-pct")) || 0));
    el.style.width = v + "%";
  });

  /* ---------- dropdowns ---------- */
  $$("[data-dropdown]").forEach(function (dd) {
    var trigger = $("[data-dropdown-trigger]", dd);
    trigger.addEventListener("click", function (e) {
      e.stopPropagation();
      $$("[data-dropdown].open").forEach(function (o) { if (o !== dd) o.classList.remove("open"); });
      dd.classList.toggle("open");
    });
  });
  document.addEventListener("click", function () {
    $$("[data-dropdown].open").forEach(function (o) { o.classList.remove("open"); });
  });

  /* ---------- confirmação antes de excluir ---------- */
  var modal = $("#confirm-modal");
  var pendingForm = null;
  function openModal(form) {
    pendingForm = form;
    $("[data-modal-title]", modal).textContent = form.getAttribute("data-confirm-title") || "Confirmar ação";
    $("[data-modal-text]", modal).textContent = form.getAttribute("data-confirm");
    $("[data-modal-ok]", modal).textContent = form.getAttribute("data-confirm-ok") || "Confirmar";
    modal.classList.add("open");
    setTimeout(function () { $("[data-modal-cancel]", modal).focus(); }, 50);
  }
  function closeModal() { modal.classList.remove("open"); pendingForm = null; }
  if (modal) {
    $$("form[data-confirm]").forEach(function (form) {
      form.addEventListener("submit", function (e) {
        if (form.dataset.confirmed === "1") return;
        e.preventDefault();
        openModal(form);
      });
    });
    $("[data-modal-cancel]", modal).addEventListener("click", closeModal);
    modal.addEventListener("click", function (e) { if (e.target === modal) closeModal(); });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape") closeModal(); });
    $("[data-modal-ok]", modal).addEventListener("click", function () {
      if (!pendingForm) return;
      var f = pendingForm;
      f.dataset.confirmed = "1";
      closeModal();
      f.submit();
    });
  }

  /* ---------- máscaras ---------- */
  function digits(v) { return (v || "").replace(/\D/g, ""); }

  // Dinheiro: digita só números, formata como 1.234,56
  $$("input[data-money]").forEach(function (input) {
    function fmt() {
      var d = digits(input.value).replace(/^0+(?=\d)/, "");
      if (!d) { input.value = ""; return; }
      if (d.length > 14) d = d.slice(0, 14);
      while (d.length < 3) d = "0" + d;
      var cents = d.slice(-2), ints = d.slice(0, -2).replace(/^0+(?=\d)/, "");
      ints = ints.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
      input.value = ints + "," + cents;
    }
    // Normaliza valores iniciais como "5000.00" ou "5.000,00"
    if (input.value && !/,\d{2}$/.test(input.value)) {
      var n = parseFloat(input.value.replace(/\./g, "").replace(",", "."));
      if (!isNaN(n)) input.value = n.toFixed(2).replace(".", ",");
    }
    if (input.value) fmt();
    input.addEventListener("input", fmt);
  });

  $$("input[data-phone]").forEach(function (input) {
    function fmt() {
      var d = digits(input.value).slice(0, 11);
      var out = d;
      if (d.length > 2) out = "(" + d.slice(0, 2) + ") " + d.slice(2);
      if (d.length > 6 && d.length <= 10) out = "(" + d.slice(0, 2) + ") " + d.slice(2, 6) + "-" + d.slice(6);
      if (d.length === 11) out = "(" + d.slice(0, 2) + ") " + d.slice(2, 7) + "-" + d.slice(7);
      input.value = out;
    }
    if (input.value) fmt();
    input.addEventListener("input", fmt);
  });

  $$("input[data-cpf]").forEach(function (input) {
    function fmt() {
      var d = digits(input.value).slice(0, 11), out = d;
      if (d.length > 3) out = d.slice(0, 3) + "." + d.slice(3);
      if (d.length > 6) out = out.slice(0, 7) + "." + d.slice(6);
      if (d.length > 9) out = out.slice(0, 11) + "-" + d.slice(9);
      input.value = out;
    }
    if (input.value) fmt();
    input.addEventListener("input", fmt);
  });

  /* ---------- mostrar/ocultar senha ---------- */
  $$("[data-toggle-password]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var input = btn.parentElement.querySelector("input");
      var show = input.type === "password";
      input.type = show ? "text" : "password";
      btn.innerHTML = show ? '<i class="bi bi-eye-slash"></i>' : '<i class="bi bi-eye"></i>';
      btn.setAttribute("aria-label", show ? "Ocultar senha" : "Mostrar senha");
    });
  });

  /* ---------- filtros enviam sozinhos ---------- */
  $$("[data-autosubmit]").forEach(function (el) {
    el.addEventListener("change", function () { el.form.submit(); });
  });

  /* ---------- linhas clicáveis ---------- */
  $$("tr[data-href]").forEach(function (tr) {
    tr.addEventListener("click", function (e) {
      if (e.target.closest("a, button, form, input")) return;
      window.location.href = tr.getAttribute("data-href");
    });
  });

  /* ---------- evita duplo envio de formulários ---------- */
  $$("form:not([data-confirm])").forEach(function (form) {
    form.addEventListener("submit", function () {
      if (form.method.toLowerCase() !== "post") return;
      var b = form.querySelector("button[type=submit]");
      if (b) setTimeout(function () { b.disabled = true; }, 0);
    });
  });

  /* ---------- gráficos ---------- */
  var dataEl = document.getElementById("chart-data");
  if (dataEl && window.Chart) {
    var data = JSON.parse(dataEl.textContent);
    var brl = function (v) {
      return "R$ " + Number(v).toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    };
    var short = function (v) {
      v = Number(v);
      if (Math.abs(v) >= 1e6) return "R$ " + (v / 1e6).toLocaleString("pt-BR", { maximumFractionDigits: 1 }) + " mi";
      if (Math.abs(v) >= 1e3) return "R$ " + (v / 1e3).toLocaleString("pt-BR", { maximumFractionDigits: 1 }) + " mil";
      return "R$ " + v.toLocaleString("pt-BR");
    };
    Chart.defaults.color = "#828280";
    Chart.defaults.font.family = "Manrope, system-ui, sans-serif";
    Chart.defaults.font.size = 12;
    Chart.defaults.borderColor = "#242424";
    var tooltip = {
      backgroundColor: "#ffffff", titleColor: "#000", bodyColor: "#222", padding: 12, cornerRadius: 10,
      displayColors: true, boxPadding: 4, titleFont: { weight: "700" },
      bodyFont: { family: "'Plex Mono', monospace" },
      callbacks: { label: function (c) { return " " + (c.dataset.label ? c.dataset.label + ": " : "") + brl(c.parsed.y !== undefined ? c.parsed.y : c.parsed); } },
    };

    var ov = document.getElementById("chart-overview");
    if (ov) {
      new Chart(ov, {
        type: "bar",
        data: {
          labels: data.overview.labels,
          datasets: [{
            data: data.overview.values,
            backgroundColor: ["#3a3a3a", "#ffffff", "#8a8a8a"],
            hoverBackgroundColor: ["#4a4a4a", "#e9e9e9", "#a0a0a0"],
            borderRadius: 10, borderSkipped: false, maxBarThickness: 64,
          }],
        },
        options: {
          responsive: true, maintainAspectRatio: false,
          animation: { duration: 900, easing: "easeOutQuart" },
          plugins: { legend: { display: false }, tooltip: tooltip },
          scales: {
            x: { grid: { display: false }, ticks: { color: "#b9b9b5", font: { weight: "600" } } },
            y: { beginAtZero: true, grid: { color: "#1c1c1c" }, border: { display: false }, ticks: { callback: short, maxTicksLimit: 5 } },
          },
        },
      });
    }

    var mo = document.getElementById("chart-monthly");
    if (mo) {
      var ctx = mo.getContext("2d");
      var grad = ctx.createLinearGradient(0, 0, 0, 280);
      grad.addColorStop(0, "rgba(255,255,255,0.22)");
      grad.addColorStop(1, "rgba(255,255,255,0)");
      new Chart(mo, {
        type: "line",
        data: {
          labels: data.monthly.labels,
          datasets: [
            {
              label: "Recebido", data: data.monthly.received, borderColor: "#ffffff", backgroundColor: grad,
              fill: true, tension: 0.35, borderWidth: 2, pointRadius: 0, pointHoverRadius: 5,
              pointHoverBackgroundColor: "#fff", pointHoverBorderColor: "#000", pointHoverBorderWidth: 2,
            },
            {
              label: "Emprestado", data: data.monthly.lent, borderColor: "#6a6a6a", borderDash: [5, 5],
              fill: false, tension: 0.35, borderWidth: 1.6, pointRadius: 0, pointHoverRadius: 4,
              pointHoverBackgroundColor: "#6a6a6a",
            },
          ],
        },
        options: {
          responsive: true, maintainAspectRatio: false,
          interaction: { mode: "index", intersect: false },
          animation: { duration: 1100, easing: "easeOutQuart" },
          plugins: { legend: { display: false }, tooltip: tooltip },
          scales: {
            x: { grid: { display: false }, ticks: { maxRotation: 0, autoSkipPadding: 12 } },
            y: { beginAtZero: true, grid: { color: "#1c1c1c" }, border: { display: false }, ticks: { callback: short, maxTicksLimit: 5 } },
          },
        },
      });
    }
  }
})();
