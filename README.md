# Layon Work

Plataforma de diárias: a empresa publica a diária, libera primeiro só para
os freelancers **prioritários** dela e depois abre as vagas restantes para
todos, automaticamente no horário definido. O freelancer clica **EU VOU**
(interesse, não confirmação) e a empresa confirma quem trabalha.

Especificação e plano: [ANALISE-E-PLANO.md](ANALISE-E-PLANO.md).
Referências visuais 21st.dev: [21st/COMPONENTES-ESCOLHIDOS.md](21st/COMPONENTES-ESCOLHIDOS.md)
(padrões reescritos em código próprio).

## Arquitetura

Python 3.12, **zero dependências** (só biblioteca padrão), pronto para o
Render free com SQLite no Turso:

```
app/
  app.py                  ponto de entrada (PORT do ambiente)
  requirements.txt        vazio de propósito — sem dependências
  layonwork/
    db.py                 Turso (libSQL via API HTTP) ou SQLite local
    domain.py             regras de negócio (fases, EU VOU, confirmação…)
    web.py                rotas HTTP, sessão, CSRF, proteção por perfil
    templates.py          HTML da interface base (fácil de substituir)
    static/style.css      identidade índigo + âmbar, mobile-first
    static/app.js         bottom nav, KPI animado, progresso do formulário
tests/
  test_rules.py           regras críticas (fases, lotação, isolamento…)
  test_http_e2e.py        fluxo completo via HTTP real
  test_db_seguranca.py    config do Turso nunca vaza segredo em erro/log
  test_midia.py           logo da empresa e foto do freelancer
render.yaml               serviço web no Render + variáveis de ambiente
```

Decisões que importam:

- **Liberação sem cron**: a fase da diária (oculta → só prioritários →
  geral → lotada) é calculada no backend a cada requisição, no fuso
  America/Sao_Paulo. O Render free pode hibernar que nenhuma abertura atrasa,
  e mudar o relógio do celular ou acessar a URL direta não fura a regra.
- **EU VOU ≠ confirmação**: interessados podem passar do número de vagas;
  a diária fecha quando os confirmados lotam. Confirmação e EU VOU usam
  comandos SQL condicionais atômicos — corrida pela última vaga nunca
  confirma acima do limite nem duplica interesse.
- **Prioritário por telefone**: se a pessoa ainda não tem conta, fica
  pendente e vincula automaticamente quando se cadastra com aquele telefone.
- **Isolamento multiempresa**: toda operação de empresa filtra pelo dono;
  telefone do freelancer só aparece para a empresa dona da diária, depois
  do EU VOU. Ações importantes vão para a tabela de auditoria.
- **Senhas** com PBKDF2-HMAC-SHA256 (200 mil iterações, sal aleatório);
  sessão por cookie HttpOnly de 30 dias; CSRF em todo POST autenticado.
- **CPF obrigatório no cadastro** (freelancer e responsável da empresa,
  decisão de João em 2026-12-21): máscara de digitação, normalização no
  servidor, validação matemática dos dois dígitos verificadores e um CPF
  por conta (índice único; duplicado recebe "Este CPF já está cadastrado",
  sem revelar de quem é). Guardado só com dígitos; exibido sempre
  mascarado (`123.***.***-45`, só no perfil do próprio usuário e no admin),
  nunca completo para terceiros, logs ou auditoria. Finalidade declarada
  no consentimento: identificação e prevenção de contas duplicadas/fraude.
  A validação prova que o número é bem formado — **não** prova que o CPF
  existe na Receita nem que pertence a quem cadastrou; essa conferência
  oficial é paga (Serpro, exige e-CNPJ) e ficou fora do escopo gratuito,
  para virar selo "CPF verificado" quando a plataforma faturar. Banco
  antigo sem a coluna ganha `cpf` por migração idempotente na subida;
  contas anteriores sem CPF seguem logando.

- **Logo da empresa e foto do freelancer** (pedido de João em 2026-12-21):
  enviar/trocar/remover em `/empresa/configuracoes` e `/perfil`, com opção
  já no cadastro (opcional — nunca trava). A logo aparece nos cards de
  diária, no painel e no cabeçalho; a foto aparece no perfil, no cabeçalho
  e para a empresa na lista de interessados/confirmados da diária dela
  (só de quem clicou EU VOU — mesma regra de privacidade do telefone).
  Sem imagem, avatar com as iniciais nas cores da identidade. Como o disco
  do Render free é efêmero, a imagem mora **no banco** (tabela
  `imagens_perfil`, BLOB + MIME, migração idempotente) e é servida por
  `/midia/logo/<id>` (pública, cache) e `/midia/foto/<id>` (privada: dono,
  admin ou empresa da diária em que ele demonstrou interesse; quem não pode
  ver recebe 404). Segurança: só JPEG/PNG/WebP validados pela **assinatura
  do arquivo** (magic bytes, não extensão nem Content-Type), SVG rejeitado,
  limite de 512 KB no servidor com erro claro, e o navegador recorta
  quadrado e reduz para ~512 px via canvas antes de enviar. Só o dono troca
  a própria imagem (rota usa o id da sessão + CSRF); auditoria registra só
  o evento, nunca a imagem.

## Rodar local

```bash
cd app && python3 app.py        # http://localhost:8000 (SQLite local)
```

Sem variáveis de ambiente o sistema roda com SQLite local e o
`/api/health` reporta `{"banco": "sqlite3-local", "configurado": false}`.
Admin local opcional: `ADMIN_USUARIO=... ADMIN_SENHA=... python3 app.py`
e acesse `/admin/login`.

## Testes

```bash
python3 -m unittest discover -s tests -v
```

## Deploy (Render + Turso)

1. Criar o banco no Turso (ex.: `layon-work`, região São Paulo) e gerar o token.
2. Publicar este diretório num repositório GitHub.
3. No Render: **New → Blueprint** apontando para o repo (usa o `render.yaml`)
   ou Web Service Python manual com start `python3 app/app.py`.
4. Em **Environment**, o admin geral cola as 4 variáveis (valores só lá,
   nunca no código, repo ou chat):
   - `ADMIN_USUARIO` e `ADMIN_SENHA` — login do painel `/admin/login`
   - `TURSO_URL` — **endereço** do banco, começa com `libsql://`
     (ex.: `libsql://layon-work-....turso.io`)
   - `TURSO_TOKEN` — **token** do banco (texto longo gerado no Turso)
   - ⚠️ Não trocar os dois: URL é o endereço `libsql://...`, token é o
     texto longo. Se trocar ou preencher só um, o sistema não sobe e o log
     mostra erro genérico de configuração (sem imprimir nenhum valor).
5. **Save, rebuild, and deploy** e conferir
   `https://<servico>.onrender.com/api/health` →
   `{"ok": true, "banco": "turso", "configurado": true}`.
   O schema e as categorias iniciais são criados sozinhos na primeira subida.
6. Monitoramento (UptimeRobot): monitor HTTP(s) em
   `https://<servico>.onrender.com/api/health`. O servidor responde
   `HEAD` como o `GET` correspondente (mesmo status e cabeçalhos, sem
   corpo e sem efeito colateral), então a checagem do monitor não marca
   Down com 501 — e o ping periódico também mantém o Render free acordado.

## Escopo

Etapa 1 (esta entrega): cadastro (telefone + CPF obrigatório validado,
logo/foto opcionais) e login por telefone, publicação de diária,
prioritários, liberação em duas fases, EU VOU, confirmação manual,
desistência, notificações internas, admin mínimo (bloqueio e categorias).

Fora por enquanto (etapas 2–3 do plano): confirmação automática,
recorrências, agenda, lista de espera, presença/QR, financeiro,
avaliações, push/WhatsApp, planos. Recuperação de senha no MVP é manual
pelo admin (sem SMS pago).
