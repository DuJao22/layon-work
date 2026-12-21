"""Templates HTML do Layon Work (interface base).

Organizados em funções pequenas para serem substituídos/refinados
sem tocar nas rotas nem no domínio.
Identidade: índigo profundo + âmbar, fundo claro quente, mobile-first.
"""
from html import escape as esc

# Versão dos estáticos (hash do conteúdo): definida pelo web.py na subida.
# URL versionada + cache imutável = navegador nunca baixa CSS/JS de novo
# enquanto não mudar.
ASSET_VERSAO = "1"

FASES = {
    "oculta": ("Ainda não abriu", "neutro"),
    "prioritarios": ("Só prioritários", "destaque"),
    "geral": ("Aberta para todos", "ok"),
    "lotada": ("Vagas confirmadas", "alerta"),
    "pausada": ("Pausada", "neutro"),
    "cancelada": ("Cancelada", "alerta"),
    "encerrada": ("Encerrada", "neutro"),
}
STATUS_INTERESSE = {
    "interessado": "Aguardando confirmação",
    "confirmado": "Confirmado",
    "nao_confirmado": "Não confirmado",
    "desistiu": "Você desistiu",
    "cancelado": "Cancelado",
}


def dinheiro(centavos):
    return f"R$ {centavos / 100:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def data_br(iso):
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}" if iso and len(iso) >= 10 else iso or ""


def hora(iso):
    return iso[11:16] if iso and len(iso) >= 16 else ""


def dt_br(iso):
    return f"{data_br(iso)} às {hora(iso)}" if iso else "—"


def layout(titulo, corpo, usuario=None, papel=None, nao_lidas=0, aviso=None, erro=None):
    nav = ""
    if papel == "empresa":
        nav = _nav([("/empresa", "Início"), ("/empresa/diarias", "Minhas diárias"),
                    ("/empresa/prioritarios", "Prioritários"),
                    ("/empresa/configuracoes", "Empresa"),
                    ("/notificacoes", "Avisos")], nao_lidas)
    elif papel == "freelancer":
        nav = _nav([("/freelancer", "Início"), ("/diarias", "Encontrar diárias"),
                    ("/minhas-diarias", "Minhas diárias"),
                    ("/notificacoes", "Avisos"),
                    ("/perfil", "Perfil")], nao_lidas)
    elif papel == "admin":
        nav = _nav([("/admin", "Administração")])
    conta = ""
    if usuario or papel == "admin":
        nome = esc(usuario["nome"]) if usuario else "Admin geral"
        foto = ""
        if usuario:
            tipo_midia = "logo" if usuario["tipo"] == "empresa" else "foto"
            destino = ("/empresa/configuracoes" if usuario["tipo"] == "empresa"
                       else "/perfil")
            foto = (f'<a href="{destino}" aria-label="Meu perfil">'
                    + avatar(usuario["nome"], usuario["id"], tipo_midia,
                             usuario.get("tem_imagem"),
                             usuario.get("imagem_em"),
                             classe="avatar avatar-mini") + "</a>")
        conta = f'{foto}<span class="conta">{nome}</span><a class="sair" href="/sair">Sair</a>'
    else:
        conta = '<a href="/login">Entrar</a><a class="btn btn-mini" href="/cadastro">Criar conta</a>'
    flash = ""
    if aviso:
        flash += f'<div class="flash ok">{esc(aviso)}</div>'
    if erro:
        flash += f'<div class="flash erro">{esc(erro)}</div>'
    return f"""<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(titulo)} · Layon Work</title>
<meta name="description" content="Diárias de trabalho com prioridade: a empresa chama primeiro quem ela confia, depois abre para todos.">
<meta name="theme-color" content="#2b2a6b">
<link rel="manifest" href="/manifest.webmanifest">
<link rel="icon" type="image/png" href="/icones/192.png">
<link rel="apple-touch-icon" href="/icones/192.png">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="apple-mobile-web-app-title" content="Layon Work">
<link rel="preload" href="/static/style.css?v={ASSET_VERSAO}" as="style">
<link rel="stylesheet" href="/static/style.css?v={ASSET_VERSAO}"></head>
<body>
<header class="topo"><a class="logo" href="/">Layon<span>Work</span></a>
<div class="topo-conta">{conta}</div></header>
<main class="pagina">{flash}{corpo}</main>
{nav}
<footer class="rodape">Layon Work — diárias com prioridade para quem a empresa confia.</footer>
<script src="/static/app.js?v={ASSET_VERSAO}" defer></script>
</body></html>"""


def _nav(itens, nao_lidas=0):
    links = ""
    for href, rotulo in itens:
        badge = ""
        if href == "/notificacoes":
            # Sino com contador: o JS atualiza via polling leve, sem
            # recarregar a página.
            badge = (f'<span class="sino" aria-hidden="true">🔔</span>'
                     f'<span class="badge-contador" data-avisos-badge '
                     f'{"hidden" if not nao_lidas else ""}>{nao_lidas}</span>')
        links += f'<a href="{href}">{esc(rotulo)}{badge}</a>'
    return f'<nav class="nav-inferior">{links}</nav>'


def campo(rotulo, nome, valor="", tipo="text", obrigatorio=False, dica="", **attrs):
    extra = " ".join(f'{k}="{esc(str(v))}"' for k, v in attrs.items())
    req = " required" if obrigatorio else ""
    dica_html = f'<small>{esc(dica)}</small>' if dica else ""
    return (f'<label class="campo"><span>{esc(rotulo)}</span>'
            f'<input type="{tipo}" name="{nome}" value="{esc(str(valor))}"{req} {extra}>'
            f'{dica_html}</label>')


def selecao(rotulo, nome, opcoes, selecionado=""):
    opts = "".join(
        f'<option value="{esc(o)}"{" selected" if o == selecionado else ""}>{esc(o)}</option>'
        for o in opcoes)
    return f'<label class="campo"><span>{esc(rotulo)}</span><select name="{nome}">{opts}</select></label>'


def csrf(token):
    return f'<input type="hidden" name="csrf" value="{esc(token)}">'


def iniciais(nome):
    partes = [p for p in (nome or "").split()
              if p.lower() not in ("de", "da", "do", "das", "dos", "e")]
    if not partes:
        return "?"
    if len(partes) == 1:
        return partes[0][:2].upper()
    return (partes[0][0] + partes[-1][0]).upper()


def avatar(nome, usuario_id, tipo_midia, tem_imagem=False, versao=None,
           classe="avatar"):
    """Foto/logo se houver; senão avatar bonito com as iniciais."""
    if tem_imagem:
        v = f"?v={esc(str(versao))}" if versao else ""
        return (f'<img class="{classe}" src="/midia/{tipo_midia}/{usuario_id}{v}" '
                f'alt="{esc(nome)}" loading="lazy">')
    return (f'<span class="{classe} avatar-iniciais" '
            f'aria-label="{esc(nome)}">{esc(iniciais(nome))}</span>')


def _seletor_imagem(rotulo, dica):
    """Input de arquivo + pré-visualização; o JS recorta quadrado,
    reduz para ~512px e preenche o campo oculto em base64."""
    return f"""
  <label class="campo"><span>{esc(rotulo)}</span>
    <input type="file" name="imagem" accept="image/jpeg,image/png,image/webp"
           data-imagem-input>
    <small>{esc(dica)}</small></label>
  <img class="imagem-preview" data-imagem-preview alt="Pré-visualização" hidden>
  <p class="imagem-erro" data-imagem-erro role="alert" hidden></p>
  <input type="hidden" name="imagem_base64" value="">"""


def form_imagem(acao_salvar, acao_remover, token, rotulo, usuario, tipo_midia):
    tem = bool(usuario.get("tem_imagem"))
    remover = ""
    if tem:
        remover = f"""
    <form method="post" action="{acao_remover}" class="inline"
          onsubmit="return confirm('Remover a imagem atual?')">
      {csrf(token)}<button class="btn btn-claro" type="submit">Remover</button>
    </form>"""
    return f"""
<section class="cartao">
  <h2>{esc(rotulo)}</h2>
  <div class="imagem-atual">
    {avatar(usuario["nome"], usuario["id"], tipo_midia, tem,
            usuario.get("imagem_em"), classe="avatar avatar-grande")}
    <p class="meta">{'Imagem atual — aparece para quem vê seu perfil.'
                      if tem else 'Sem imagem ainda — mostramos suas iniciais.'}</p>
  </div>
  <form method="post" action="{acao_salvar}" enctype="multipart/form-data"
        class="form" data-imagem-form>
    {csrf(token)}
    {_seletor_imagem("Trocar imagem" if tem else "Enviar imagem",
                     "JPG, PNG ou WebP. A gente recorta quadrado e reduz "
                     "antes de enviar (limite de 512 KB).")}
    <div class="acoes-imagem">
      <button class="btn" type="submit">{'Trocar e salvar' if tem else 'Salvar imagem'}</button>
      {remover}
    </div>
  </form>
</section>"""


def landing():
    return """
<section class="hero">
  <p class="selo">Diárias de trabalho, sem complicação</p>
  <h1>A empresa chama primeiro quem ela já confia.<br>Depois, abre pra todo mundo.</h1>
  <p class="sub">No Layon Work a empresa publica a diária, os freelancers prioritários
  veem primeiro e clicam <strong>EU VOU</strong>. Sobrou vaga? Abre automaticamente
  para todos no horário definido.</p>
  <div class="acoes">
    <button class="btn btn-grande btn-ambar" type="button" data-instalar hidden>📲 Instalar o app no telefone</button>
    <p class="meta" data-instalar-ios hidden>No iPhone: toque em <strong>Compartilhar</strong> e depois em <strong>Adicionar à Tela de Início</strong>.</p>
    <a class="btn btn-grande" href="/cadastro?tipo=empresa">Sou empresa — publicar diária</a>
    <a class="btn btn-grande btn-claro" href="/cadastro?tipo=freelancer">Sou freelancer — quero diárias</a>
  </div>
</section>
<section class="passos">
  <article><strong>1</strong><h3>Empresa publica</h3>
  <p>Função, data, valor, vagas e os horários de liberação. Menos de um minuto.</p></article>
  <article><strong>2</strong><h3>Prioritários primeiro</h3>
  <p>Quem a empresa marcou como prioritário vê e clica EU VOU antes de todo mundo.</p></article>
  <article><strong>3</strong><h3>Abre para todos</h3>
  <p>Se sobrar vaga, a diária abre automaticamente no horário geral. A empresa confirma quem trabalha.</p></article>
</section>"""


def form_cadastro(tipo, valores=None):
    v = valores or {}
    aba_emp = ' class="ativo"' if tipo == "empresa" else ""
    aba_free = ' class="ativo"' if tipo == "freelancer" else ""
    rotulo_nome = "Nome da empresa" if tipo == "empresa" else "Nome completo"
    rotulo_cpf = "CPF do responsável" if tipo == "empresa" else "CPF"
    return f"""
<h1>Criar conta</h1>
<div class="abas">
  <a href="/cadastro?tipo=empresa"{aba_emp}>Empresa</a>
  <a href="/cadastro?tipo=freelancer"{aba_free}>Freelancer</a>
</div>
<form method="post" action="/cadastro" enctype="multipart/form-data" class="cartao form" data-imagem-form>
  <input type="hidden" name="tipo" value="{esc(tipo)}">
  {campo(rotulo_nome, "nome", v.get("nome", ""), obrigatorio=True)}
  {campo("Telefone / WhatsApp", "telefone", v.get("telefone", ""), tipo="tel",
         obrigatorio=True, dica="É o seu login. Use DDD + número.", inputmode="tel")}
  {campo(rotulo_cpf, "cpf", v.get("cpf", ""), obrigatorio=True,
         dica="Usado só para identificação e para evitar contas duplicadas. "
              "Nunca é exibido completo para outras pessoas.",
         inputmode="numeric", placeholder="000.000.000-00", maxlength="14",
         **{"data-mascara": "cpf", "autocomplete": "off"})}
  {campo("Cidade", "cidade", v.get("cidade", ""), obrigatorio=True)}
  {_seletor_imagem("Logo da empresa (opcional)" if tipo == "empresa"
                   else "Foto de perfil (opcional)",
                   "Pode deixar para depois — o cadastro não trava sem imagem. "
                   "JPG, PNG ou WebP, reduzida antes de enviar.")}
  {campo("Senha", "senha", "", tipo="password", obrigatorio=True,
         dica="Pelo menos 6 caracteres.")}
  <label class="check"><input type="checkbox" name="consentimento" value="1" required>
  <span>Autorizo o uso dos meus dados para operar a plataforma, incluindo o CPF
  para identificação e prevenção de contas duplicadas e fraude. Meu telefone só é
  mostrado à empresa quando eu clicar EU VOU numa diária dela, e meu CPF nunca é
  exibido completo (LGPD).</span></label>
  <button class="btn btn-grande" type="submit">Criar conta e entrar</button>
  <p class="centro">Já tem conta? <a href="/login">Entrar</a></p>
</form>"""


def form_login():
    return f"""
<h1>Entrar</h1>
<form method="post" action="/login" class="cartao form">
  {campo("Telefone / WhatsApp", "telefone", "", tipo="tel", obrigatorio=True, inputmode="tel")}
  {campo("Senha", "senha", "", tipo="password", obrigatorio=True)}
  <button class="btn btn-grande" type="submit">Entrar</button>
  <p class="centro">Ainda não tem conta? <a href="/cadastro">Criar conta</a></p>
</form>"""


def badge_fase(fase):
    rotulo, classe = FASES.get(fase, (fase, "neutro"))
    return f'<span class="badge {classe}">{esc(rotulo)}</span>'


def card_diaria_empresa(d):
    c = d["contagens"]
    return f"""
<article class="cartao diaria">
  <div class="diaria-topo"><h3>{esc(d['funcao'])}</h3>{badge_fase(d['fase'])}</div>
  <p class="meta">{data_br(d['data'])} · {hora(d['inicio'])}–{hora(d['termino'])} ·
  {dinheiro(d['valor_centavos'])} · {esc(d['cidade'])}</p>
  <p class="meta">Vagas {c['confirmados']}/{d['vagas']} confirmadas ·
  {c['interessados']} aguardando · prioritários {dt_br(d['libera_prioritarios_em'])} ·
  geral {dt_br(d['libera_geral_em']) if d['libera_geral_em'] else 'não abre'}</p>
  <a class="btn btn-claro" href="/empresa/diarias/{d['id']}">Gerenciar</a>
</article>"""


def form_diaria(acao, categorias, token, d=None, titulo="Publicar diária"):
    d = d or {}
    valor = f"{d['valor_centavos'] / 100:.2f}".replace(".", ",") if d.get("valor_centavos") is not None else ""
    return f"""
<h1>{esc(titulo)}</h1>
<form method="post" action="{acao}" class="cartao form">
  {csrf(token)}
  {campo("Função / serviço", "funcao", d.get("funcao", ""), obrigatorio=True,
         placeholder="Ex.: Garçom para evento")}
  {selecao("Categoria", "categoria", categorias, d.get("categoria", ""))}
  <div class="grade2">
    {campo("Data", "data", d.get("data", ""), tipo="date", obrigatorio=True)}
    {campo("Valor da diária (R$)", "valor", valor, obrigatorio=True, inputmode="decimal",
           placeholder="150,00")}
    {campo("Início", "inicio", hora(d.get("inicio", "")), tipo="time", obrigatorio=True)}
    {campo("Término", "termino", hora(d.get("termino", "")), tipo="time", obrigatorio=True)}
    {campo("Quantidade de vagas", "vagas", d.get("vagas", 1), tipo="number",
           obrigatorio=True, min="1")}
    {campo("Cidade", "cidade", d.get("cidade", ""), obrigatorio=True)}
  </div>
  {campo("Local", "local", d.get("local", ""), placeholder="Bairro / endereço de referência")}
  <label class="campo"><span>Descrição</span>
  <textarea name="descricao" rows="3">{esc(d.get("descricao", ""))}</textarea></label>
  <fieldset><legend>Liberação das vagas</legend>
    {campo("Abre para prioritários em", "libera_prioritarios_em",
           (d.get("libera_prioritarios_em") or "")[:16], tipo="datetime-local", obrigatorio=True)}
    {campo("Abre para todos em (opcional)", "libera_geral_em",
           (d.get("libera_geral_em") or "")[:16], tipo="datetime-local",
           dica="Deixe vazio para a diária ficar só entre os seus prioritários.")}
  </fieldset>
  <button class="btn btn-grande" type="submit">Salvar diária</button>
</form>"""


def card_diaria_freelancer(d, token):
    if d["meu_status"] in ("interessado", "confirmado"):
        acao = (f'<span class="badge ok">{STATUS_INTERESSE[d["meu_status"]]}</span>'
                f'<form method="post" action="/diarias/{d["id"]}/desistir" class="inline">'
                f'{csrf(token)}<button class="btn btn-claro" type="submit">Desistir</button></form>')
    elif d["meu_status"] == "nao_confirmado":
        acao = '<span class="badge alerta">Não confirmado</span>'
    else:
        acao = (f'<form method="post" action="/diarias/{d["id"]}/eu-vou">'
                f'{csrf(token)}<button class="btn btn-euvou" type="submit">EU VOU</button></form>')
    selo = '<span class="badge destaque">Você é prioritário aqui</span>' if d.get("prioritario") else ""
    return f"""
<article class="cartao diaria">
  <div class="diaria-topo"><h3>{esc(d['funcao'])}</h3>
  <span class="valor">{dinheiro(d['valor_centavos'])}</span></div>
  <p class="meta empresa-linha">{avatar(d['empresa_nome'], d['empresa_id'],
        "logo", d.get("empresa_tem_logo"), d.get("empresa_logo_em"),
        classe="avatar avatar-mini")}<strong>{esc(d['empresa_nome'])}</strong>
  · {esc(d['categoria'])}</p>
  <p class="meta">{data_br(d['data'])} · {hora(d['inicio'])}–{hora(d['termino'])} ·
  {esc(d['cidade'])}{(' · ' + esc(d['local'])) if d['local'] else ''}</p>
  <p class="meta">{d['vagas_restantes']} vaga(s) restante(s) de {d['vagas']}</p>
  {f'<details><summary>Detalhes da diária</summary><p>{esc(d["descricao"])}</p></details>' if d['descricao'] else ''}
  <div class="diaria-acoes">{selo}{acao}</div>
</article>"""


# ---------------------------------------------------------- avaliações

def reputacao(media, qtd):
    """★ 4,8 (12) ou 'sem avaliações ainda'. Média vem do banco."""
    if not qtd:
        return '<span class="reputacao sem">sem avaliações ainda</span>'
    texto = f"{float(media):.1f}".replace(".", ",")
    return (f'<span class="reputacao" title="{qtd} avaliação(ões)">'
            f'★ {texto} ({qtd})</span>')


def estrelas(nota):
    nota = int(nota or 0)
    return '<span class="estrelas" aria-label="' + str(nota) + ' de 5">' + \
        "★" * nota + "☆" * (5 - nota) + "</span>"


def form_avaliacao(acao, token, rotulo, nota_atual=None, comentario=""):
    """1–5 estrelas (radio) + comentário opcional. Reavaliar edita."""
    radios = ""
    for n in range(5, 0, -1):
        marcado = " checked" if nota_atual == n else ""
        radios += (f'<input type="radio" id="estrela-{n}-{abs(hash(acao)) % 99999}" '
                   f'name="estrelas" value="{n}"{marcado} required>'
                   f'<label for="estrela-{n}-{abs(hash(acao)) % 99999}" '
                   f'title="{n} estrela(s)">★</label>')
    return f"""
<form method="post" action="{acao}" class="form avaliacao-form">
  {csrf(token)}
  <p><strong>{esc(rotulo)}</strong></p>
  <div class="avaliacao-estrelas">{radios}</div>
  <label class="campo"><span>Comentário (opcional)</span>
  <textarea name="comentario" rows="2" maxlength="500"
    placeholder="Como foi?">{esc(comentario or "")}</textarea></label>
  <button class="btn btn-mini" type="submit">
    {"Atualizar avaliação" if nota_atual else "Enviar avaliação"}</button>
</form>"""


def lista_avaliacoes(avaliacoes):
    if not avaliacoes:
        return '<p class="vazio">Nenhuma avaliação ainda.</p>'
    itens = ""
    for a in avaliacoes:
        itens += f"""<article class="cartao avaliacao">
          <p>{estrelas(a['estrelas'])} <strong>{esc(a['avaliador_nome'])}</strong>
          <span class="meta">· {esc(a['funcao'])} · {data_br(a['criado_em'])}</span></p>
          {f"<p>{esc(a['comentario'])}</p>" if a['comentario'] else ""}
        </article>"""
    return itens


def bloco_notificacoes_telefone():
    """Botão para ativar push no aparelho; o JS mostra o estado real
    (ativado/negado/não suportado). iPhone exige o app instalado."""
    return """
<section class="cartao" data-push-bloco>
  <h2>Notificações no telefone</h2>
  <p class="meta" data-push-estado>Verificando este aparelho…</p>
  <button class="btn" type="button" data-push-ativar hidden>
    🔔 Ativar notificações neste aparelho</button>
  <button class="btn btn-claro" type="button" data-instalar hidden>
    📲 Instalar o app no telefone</button>
  <p class="meta" data-instalar-ios hidden>No iPhone: toque em
  <strong>Compartilhar</strong> → <strong>Adicionar à Tela de Início</strong>,
  abra o app instalado e ative as notificações por lá.</p>
</section>"""
