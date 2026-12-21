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

  // Logo/foto: recorte quadrado + redução no navegador (canvas), sem
  // biblioteca. O resultado vai em base64 no campo oculto; o servidor
  // valida assinatura e tamanho de novo (nunca confia no cliente).
  document.querySelectorAll("[data-imagem-form]").forEach(function (form) {
    var input = form.querySelector("[data-imagem-input]");
    var preview = form.querySelector("[data-imagem-preview]");
    var erro = form.querySelector("[data-imagem-erro]");
    var oculto = form.querySelector("input[name=imagem_base64]");
    if (!input || !oculto) return;
    function mostrarErro(msg) {
      if (erro) { erro.textContent = msg; erro.hidden = !msg; }
    }
    input.addEventListener("change", function () {
      mostrarErro("");
      oculto.value = "";
      if (preview) preview.hidden = true;
      var arquivo = input.files && input.files[0];
      if (!arquivo) return;
      if (["image/jpeg", "image/png", "image/webp"].indexOf(arquivo.type) < 0) {
        mostrarErro("Formato não aceito — envie JPG, PNG ou WebP.");
        input.value = "";
        return;
      }
      if (arquivo.size > 12 * 1024 * 1024) {
        mostrarErro("Imagem muito grande — escolha uma de até 12 MB.");
        input.value = "";
        return;
      }
      var url = URL.createObjectURL(arquivo);
      var img = new Image();
      img.onload = function () {
        URL.revokeObjectURL(url);
        var lado = Math.min(img.naturalWidth, img.naturalHeight);
        var sx = (img.naturalWidth - lado) / 2;
        var sy = (img.naturalHeight - lado) / 2;
        var tamanho = 512, qualidade = 0.85, dados = "";
        for (var tentativa = 0; tentativa < 6; tentativa++) {
          var canvas = document.createElement("canvas");
          canvas.width = canvas.height = tamanho;
          var ctx = canvas.getContext("2d");
          ctx.fillStyle = "#ffffff";
          ctx.fillRect(0, 0, tamanho, tamanho);
          ctx.drawImage(img, sx, sy, lado, lado, 0, 0, tamanho, tamanho);
          dados = canvas.toDataURL("image/webp", qualidade);
          if (dados.indexOf("data:image/webp") !== 0) {
            dados = canvas.toDataURL("image/jpeg", qualidade);
          }
          // base64 ≈ 4/3 do tamanho real; alvo: caber em 512 KB.
          if (dados.length * 0.75 <= 500 * 1024) break;
          qualidade -= 0.15;
          if (qualidade < 0.4) { tamanho = Math.round(tamanho * 0.75); qualidade = 0.7; }
        }
        oculto.value = dados.split(",")[1] || "";
        if (preview) { preview.src = dados; preview.hidden = false; }
      };
      img.onerror = function () {
        URL.revokeObjectURL(url);
        mostrarErro("Não consegui ler essa imagem — tente outra.");
        input.value = "";
      };
      img.src = url;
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
