// Layon Work — interações da interface base (código próprio).
(function () {
  // Bottom nav: marca a aba da página atual.
  var caminho = location.pathname;
  document.querySelectorAll(".nav-inferior a").forEach(function (a) {
    var href = a.getAttribute("href");
    if (href === caminho || (href !== "/" && caminho.indexOf(href) === 0)) {
      a.classList.add("ativo");
    }
  });

  // KPI cards: números contam até o valor (padrão stats cards).
  document.querySelectorAll(".numeros strong").forEach(function (el) {
    var alvo = parseInt(el.textContent, 10);
    if (isNaN(alvo) || alvo === 0) return;
    var inicio = null;
    function passo(t) {
      if (!inicio) inicio = t;
      var p = Math.min(1, (t - inicio) / 600);
      el.textContent = Math.round(alvo * p);
      if (p < 1) requestAnimationFrame(passo);
    }
    requestAnimationFrame(passo);
  });

  // Formulário de diária: barra de progresso conforme preenchimento
  // (padrão multi-step form, sem esconder campos).
  document.querySelectorAll("form.form").forEach(function (form) {
    var obrigatorios = form.querySelectorAll("[required]");
    if (obrigatorios.length < 4) return;
    var barra = document.createElement("div");
    barra.className = "progresso";
    barra.innerHTML = "<i></i>";
    form.insertBefore(barra, form.firstChild);
    function atualizar() {
      var cheios = 0;
      obrigatorios.forEach(function (campo) {
        if ((campo.type === "checkbox" && campo.checked) ||
            (campo.type !== "checkbox" && campo.value)) cheios++;
      });
      barra.firstChild.style.width = (100 * cheios / obrigatorios.length) + "%";
    }
    form.addEventListener("input", atualizar);
    atualizar();
  });

  // Máscara de CPF na digitação: 000.000.000-00 (o servidor normaliza).
  document.querySelectorAll("[data-mascara=cpf]").forEach(function (campo) {
    campo.addEventListener("input", function () {
      var d = campo.value.replace(/\D/g, "").slice(0, 11);
      var partes = [d.slice(0, 3), d.slice(3, 6), d.slice(6, 9)];
      var texto = partes.filter(Boolean).join(".");
      if (d.length > 9) texto += "-" + d.slice(9);
      campo.value = texto;
    });
  });

  // EU VOU: evita clique duplo enquanto envia.
  document.querySelectorAll("form").forEach(function (form) {
    form.addEventListener("submit", function () {
      var botao = form.querySelector("button[type=submit]");
      if (botao) { botao.disabled = true; botao.style.opacity = ".65"; }
    });
  });
})();
