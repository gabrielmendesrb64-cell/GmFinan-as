/* Aplica o tema salvo antes de desenhar a página (evita "piscar"). */
(function () {
  var t = null;
  try { t = localStorage.getItem('gm-theme'); } catch (e) {}
  if (t !== 'light' && t !== 'dark') {
    t = 'dark';
  }
  document.documentElement.setAttribute('data-theme', t);
})();
