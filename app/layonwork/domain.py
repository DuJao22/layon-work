"""Regras de negócio do Layon Work (etapa 1).

Princípios:
- A fase de liberação de uma diária é avaliada no backend, a cada requisição,
  comparando o relógio do servidor (America/Sao_Paulo) com os horários da
  diária. Sem cron: o Render free pode hibernar que nada atrasa.
- EU VOU é interesse, não confirmação. Interessados podem passar do número
  de vagas; o que fecha a diária é o total de confirmados lotar.
- Confirmação usa UPDATE condicional atômico: duas confirmações simultâneas
  nunca passam do limite de vagas.
- Isolamento multiempresa: toda leitura/escrita de empresa filtra por
  empresa_id; freelancer só enxerga o que a fase permite.
"""
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

FUSO = ZoneInfo("America/Sao_Paulo")
SESSAO_DIAS = 30


class Erro(Exception):
    """Erro de regra de negócio, com mensagem pronta para o usuário."""


def agora():
    return datetime.now(FUSO).replace(tzinfo=None)


def fmt_dt(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


def parse_dt(texto):
    """Aceita 'YYYY-MM-DDTHH:MM' ou com segundos. Retorna datetime naive (SP)."""
    if not texto:
        return None
    texto = texto.strip().replace(" ", "T")
    for formato in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M"):
        try:
            return datetime.strptime(texto, formato)
        except ValueError:
            continue
    raise Erro(f"data/hora inválida: {texto}")


def normalizar_telefone(tel):
    digitos = re.sub(r"\D", "", tel or "")
    if digitos.startswith("55") and len(digitos) >= 12:
        digitos = digitos[2:]
    return digitos


def telefone_valido(tel):
    return 10 <= len(normalizar_telefone(tel)) <= 11


def normalizar_cpf(cpf):
    """Só os dígitos: aceita com ou sem máscara (000.000.000-00)."""
    return re.sub(r"\D", "", cpf or "")


def cpf_valido(cpf):
    """Validação matemática dos dois dígitos verificadores (fórmula oficial).

    Prova apenas que o número é bem formado — não prova que o CPF existe na
    Receita nem que pertence a quem cadastrou (isso exigiria consulta paga
    ao Serpro, fora do escopo gratuito).
    """
    digitos = normalizar_cpf(cpf)
    if len(digitos) != 11 or len(set(digitos)) == 1:
        return False
    numeros = [int(c) for c in digitos]
    for pos in (9, 10):
        soma = sum(numeros[i] * (pos + 1 - i) for i in range(pos))
        resto = (soma * 10) % 11
        if (0 if resto == 10 else resto) != numeros[pos]:
            return False
    return True


def mascarar_cpf(cpf):
    """Exibição segura: 123.***.***-45. Nunca mostrar o CPF completo."""
    digitos = normalizar_cpf(cpf)
    if len(digitos) != 11:
        return "não informado"
    return f"{digitos[:3]}.***.***-{digitos[9:]}"


def hash_senha(senha):
    sal = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", senha.encode(), sal, 200_000)
    return f"pbkdf2$200000${sal.hex()}${dk.hex()}"


def conferir_senha(senha, guardado):
    try:
        _, iteracoes, sal_hex, dk_hex = guardado.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", senha.encode(),
                                  bytes.fromhex(sal_hex), int(iteracoes))
        return hmac.compare_digest(dk.hex(), dk_hex)
    except (ValueError, AttributeError):
        return False


def auditar(db, ator, acao, detalhe=""):
    db.execute("INSERT INTO auditoria (ator, acao, detalhe, criado_em) VALUES (?,?,?,?)",
               (str(ator), acao, detalhe, fmt_dt(agora())))


def notificar(db, usuario_id, tipo, titulo, mensagem="", diaria_id=None, chave=None):
    db.execute(
        "INSERT OR IGNORE INTO notificacoes "
        "(usuario_id, tipo, titulo, mensagem, diaria_id, chave, criado_em) "
        "VALUES (?,?,?,?,?,?,?)",
        (usuario_id, tipo, titulo, mensagem, diaria_id, chave, fmt_dt(agora())))


# ---------------------------------------------------------------- usuários

def cadastrar(db, tipo, nome, telefone, cpf, cidade, senha, consentimento):
    if tipo not in ("empresa", "freelancer"):
        raise Erro("tipo de conta inválido")
    nome = (nome or "").strip()
    if len(nome) < 2:
        raise Erro("informe o nome")
    if not telefone_valido(telefone):
        raise Erro("telefone inválido — use DDD + número")
    if not cpf_valido(cpf):
        raise Erro("CPF inválido — confira os números")
    if len(senha or "") < 6:
        raise Erro("a senha precisa de pelo menos 6 caracteres")
    if not consentimento:
        raise Erro("é preciso aceitar o uso dos dados (LGPD) para cadastrar")
    tel = normalizar_telefone(telefone)
    cpf_digitos = normalizar_cpf(cpf)
    if db.query("SELECT id FROM usuarios WHERE telefone = ?", (tel,)):
        raise Erro("já existe conta com esse telefone — faça login")
    if db.query("SELECT id FROM usuarios WHERE cpf = ?", (cpf_digitos,)):
        # Não revela de quem é nem o perfil da conta existente.
        raise Erro("Este CPF já está cadastrado")
    try:
        _, uid = db.execute(
            "INSERT INTO usuarios (tipo, nome, telefone, cpf, cidade, senha_hash, "
            "consentimento_lgpd, criado_em) VALUES (?,?,?,?,?,?,1,?)",
            (tipo, nome, tel, cpf_digitos, (cidade or "").strip(),
             hash_senha(senha), fmt_dt(agora())))
    except Exception as e:
        # Corrida de cadastros simultâneos: o UNIQUE do banco é a última
        # linha. Descobre qual campo colidiu sem revelar a outra conta.
        if "UNIQUE" not in str(e).upper():
            raise
        if db.query("SELECT id FROM usuarios WHERE cpf = ?", (cpf_digitos,)):
            raise Erro("Este CPF já está cadastrado")
        raise Erro("já existe conta com esse telefone — faça login")
    if tipo == "freelancer":
        # Prioritários pendentes (adicionados pelo telefone antes do cadastro)
        # vinculam automaticamente agora.
        db.execute(
            "UPDATE prioritarios SET freelancer_id = ?, "
            "nome = CASE WHEN nome = '' THEN ? ELSE nome END "
            "WHERE telefone = ? AND freelancer_id IS NULL",
            (uid, nome, tel))
    auditar(db, uid, "cadastro", tipo)
    return buscar_usuario(db, uid)


# Reputação (média/qtd. de avaliações visíveis) como subconsultas na mesma
# query — sem roundtrip extra ao Turso. {alias} = alias da tabela usuarios.
_REPUTACAO = (
    "(SELECT AVG(estrelas) FROM avaliacoes "
    " WHERE avaliado_id = {alias}.id AND oculta = 0) AS reputacao_media, "
    "(SELECT COUNT(*) FROM avaliacoes "
    " WHERE avaliado_id = {alias}.id AND oculta = 0) AS reputacao_qtd")


def buscar_usuario(db, uid):
    linhas = db.query(
        "SELECT u.*, (i.usuario_id IS NOT NULL) AS tem_imagem, "
        "i.atualizado_em AS imagem_em, " + _REPUTACAO.format(alias="u") +
        " FROM usuarios u "
        "LEFT JOIN imagens_perfil i ON i.usuario_id = u.id WHERE u.id = ?",
        (uid,))
    return linhas[0] if linhas else None


# ------------------------------------------------------- logo / foto perfil

IMAGEM_MAX_BYTES = 512 * 1024


def validar_imagem(dados):
    """Valida a imagem pela assinatura (magic bytes), nunca pela extensão
    ou pelo Content-Type declarado. Retorna o MIME real. SVG é rejeitado
    de propósito (pode carregar script)."""
    if not dados:
        raise Erro("escolha uma imagem para enviar")
    if len(dados) > IMAGEM_MAX_BYTES:
        raise Erro("imagem muito grande — o limite é 512 KB. "
                   "Escolha uma foto menor ou deixe o app reduzir para você")
    if dados[:3] == b"\xff\xd8\xff" and dados[-2:] == b"\xff\xd9":
        return "image/jpeg"
    if (dados[:8] == b"\x89PNG\r\n\x1a\n" and len(dados) >= 24
            and dados[12:16] == b"IHDR"):
        return "image/png"
    if len(dados) >= 16 and dados[:4] == b"RIFF" and dados[8:12] == b"WEBP":
        return "image/webp"
    inicio = dados[:256].lstrip().lower()
    if inicio.startswith(b"<svg") or (inicio.startswith(b"<?xml")
                                      and b"<svg" in inicio):
        raise Erro("SVG não é aceito — envie a imagem em JPG, PNG ou WebP")
    raise Erro("arquivo não é uma imagem válida — envie JPG, PNG ou WebP")


def salvar_imagem(db, usuario, dados):
    """Grava (ou troca) a logo/foto do próprio usuário. Só o dono: a rota
    usa sempre o id da sessão, nunca um id vindo do formulário."""
    mime = validar_imagem(dados)
    db.execute(
        "INSERT INTO imagens_perfil (usuario_id, mime, dados, atualizado_em) "
        "VALUES (?,?,?,?) ON CONFLICT(usuario_id) DO UPDATE SET "
        "mime = excluded.mime, dados = excluded.dados, "
        "atualizado_em = excluded.atualizado_em",
        (usuario["id"], mime, bytes(dados), fmt_dt(agora())))
    # Auditoria registra só o evento — nunca a imagem nem metadados dela.
    auditar(db, usuario["id"],
            "logo_atualizada" if usuario["tipo"] == "empresa" else "foto_atualizada")
    return mime


def remover_imagem(db, usuario):
    afetadas, _ = db.execute(
        "DELETE FROM imagens_perfil WHERE usuario_id = ?", (usuario["id"],))
    if afetadas:
        auditar(db, usuario["id"],
                "logo_removida" if usuario["tipo"] == "empresa" else "foto_removida")
    return bool(afetadas)


def buscar_imagem(db, usuario_id):
    linhas = db.query(
        "SELECT mime, dados, atualizado_em FROM imagens_perfil "
        "WHERE usuario_id = ?", (usuario_id,))
    if not linhas:
        return None
    linha = linhas[0]
    return linha["mime"], bytes(linha["dados"]), linha["atualizado_em"]


def pode_ver_foto(db, quem, freelancer_id):
    """Foto do freelancer: ele mesmo, o admin, ou a empresa dona de uma
    diária em que ele demonstrou interesse (mesma regra do telefone)."""
    if quem == "admin":
        return True
    if not quem:
        return False
    if quem["id"] == freelancer_id:
        return True
    if quem["tipo"] != "empresa":
        return False
    return bool(db.query(
        "SELECT 1 FROM interesses i JOIN diarias d ON d.id = i.diaria_id "
        "WHERE i.freelancer_id = ? AND d.empresa_id = ? "
        "AND i.status IN ('interessado','confirmado') LIMIT 1",
        (freelancer_id, quem["id"])))


def autenticar(db, telefone, senha):
    tel = normalizar_telefone(telefone)
    linhas = db.query("SELECT * FROM usuarios WHERE telefone = ?", (tel,))
    if not linhas or not conferir_senha(senha or "", linhas[0]["senha_hash"]):
        raise Erro("telefone ou senha incorretos")
    if linhas[0]["bloqueado"]:
        raise Erro("conta bloqueada — fale com a administração")
    return linhas[0]


def criar_sessao(db, usuario_id, papel):
    token = secrets.token_urlsafe(32)
    db.execute("INSERT INTO sessoes (token, usuario_id, papel, criado_em, "
               "expira_em, ultima_atividade_em) VALUES (?,?,?,?,?,?)",
               (token, usuario_id, papel, fmt_dt(agora()),
                fmt_dt(agora() + timedelta(days=SESSAO_DIAS)),
                fmt_dt(agora())))
    return token


# Presença na dashboard do admin: "online agora" = sessão válida com
# atividade nos últimos 15 minutos. A atividade é carimbada no máximo
# 1x/minuto por sessão (não vira escrita a cada requisição).
JANELA_ONLINE_MIN = 15
_ATIVIDADE_THROTTLE_SEG = 60


def sessao_usuario(db, token, registrar_atividade=True):
    """Retorna (usuario|None, papel) ou (None, None).

    Uma consulta só (antes eram 2–3): sessão + usuário + imagem +
    reputação + contador de avisos não lidos, tudo com JOIN/subconsulta.
    O usuário devolvido traz `avisos_nao_lidos` para o sino da interface.
    `registrar_atividade=False` (HEAD) nunca escreve: presença só conta
    requisição de verdade.
    """
    if not token:
        return None, None
    linhas = db.query(
        "SELECT s.papel AS sessao_papel, s.expira_em, "
        "s.ultima_atividade_em AS sessao_atividade, u.*, "
        "(i.usuario_id IS NOT NULL) AS tem_imagem, "
        "i.atualizado_em AS imagem_em, " + _REPUTACAO.format(alias="u") + ", "
        "(SELECT COUNT(*) FROM notificacoes n "
        " WHERE n.usuario_id = u.id AND n.lida = 0) AS avisos_nao_lidos "
        "FROM sessoes s LEFT JOIN usuarios u ON u.id = s.usuario_id "
        "LEFT JOIN imagens_perfil i ON i.usuario_id = u.id "
        "WHERE s.token = ?", (token,))
    if not linhas:
        return None, None
    s = linhas[0]
    if parse_dt(s["expira_em"]) < agora():
        db.execute("DELETE FROM sessoes WHERE token = ?", (token,))
        return None, None
    if registrar_atividade:
        ultima = parse_dt(s.get("sessao_atividade"))
        if ultima is None or (agora() - ultima).total_seconds() \
                >= _ATIVIDADE_THROTTLE_SEG:
            db.execute("UPDATE sessoes SET ultima_atividade_em = ? "
                       "WHERE token = ?", (fmt_dt(agora()), token))
    if s["sessao_papel"] == "admin":
        return None, "admin"
    if not s["id"] or s["bloqueado"]:
        return None, None
    usuario = {k: v for k, v in s.items()
               if k not in ("sessao_papel", "expira_em", "sessao_atividade")}
    return usuario, usuario["tipo"]


def encerrar_sessao(db, token):
    if token:
        db.execute("DELETE FROM sessoes WHERE token = ?", (token,))


# ----------------------------------------------------------------- diárias

def validar_diaria(dados, momento=None):
    momento = momento or agora()
    funcao = (dados.get("funcao") or "").strip()
    if len(funcao) < 2:
        raise Erro("informe a função/serviço")
    data = (dados.get("data") or "").strip()
    try:
        datetime.strptime(data, "%Y-%m-%d")
    except ValueError:
        raise Erro("data da diária inválida")
    inicio = parse_dt(f"{data}T{(dados.get('inicio') or '').strip()}")
    termino = parse_dt(f"{data}T{(dados.get('termino') or '').strip()}")
    if termino <= inicio:
        raise Erro("o término precisa ser depois do início")
    try:
        vagas = int(dados.get("vagas") or 0)
    except (TypeError, ValueError):
        vagas = 0
    if vagas < 1:
        raise Erro("a diária precisa de pelo menos 1 vaga")
    valor_txt = str(dados.get("valor") or "0").replace(".", "").replace(",", ".")
    try:
        valor_centavos = int(round(float(valor_txt) * 100))
    except ValueError:
        raise Erro("valor inválido")
    if valor_centavos < 0:
        raise Erro("valor inválido")
    libera_pri = parse_dt(dados.get("libera_prioritarios_em"))
    if not libera_pri:
        raise Erro("informe o horário de liberação para prioritários")
    libera_geral = parse_dt(dados.get("libera_geral_em")) \
        if (dados.get("libera_geral_em") or "").strip() else None
    if libera_pri >= inicio:
        raise Erro("a liberação para prioritários precisa ser antes do início da diária")
    if libera_geral is not None:
        if libera_geral <= libera_pri:
            raise Erro("a liberação geral precisa ser depois da liberação para prioritários")
        if libera_geral >= inicio:
            raise Erro("a liberação geral precisa ser antes do início da diária")
    return {
        "funcao": funcao,
        "categoria": (dados.get("categoria") or "").strip(),
        "data": data,
        "inicio": fmt_dt(inicio),
        "termino": fmt_dt(termino),
        "valor_centavos": valor_centavos,
        "vagas": vagas,
        "cidade": (dados.get("cidade") or "").strip(),
        "local": (dados.get("local") or "").strip(),
        "descricao": (dados.get("descricao") or "").strip(),
        "libera_prioritarios_em": fmt_dt(libera_pri),
        "libera_geral_em": fmt_dt(libera_geral) if libera_geral else None,
    }


def publicar_diaria(db, empresa_id, dados):
    d = validar_diaria(dados)
    agora_txt = fmt_dt(agora())
    _, did = db.execute(
        "INSERT INTO diarias (empresa_id, funcao, categoria, data, inicio, termino, "
        "valor_centavos, vagas, cidade, local, descricao, libera_prioritarios_em, "
        "libera_geral_em, status, criado_em, atualizado_em) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'ativa',?,?)",
        (empresa_id, d["funcao"], d["categoria"], d["data"], d["inicio"], d["termino"],
         d["valor_centavos"], d["vagas"], d["cidade"], d["local"], d["descricao"],
         d["libera_prioritarios_em"], d["libera_geral_em"], agora_txt, agora_txt))
    auditar(db, empresa_id, "publicar_diaria", str(did))
    return buscar_diaria(db, did)


def buscar_diaria(db, diaria_id):
    linhas = db.query(
        "SELECT d.*, u.nome AS empresa_nome, "
        "(i.usuario_id IS NOT NULL) AS empresa_tem_logo, "
        "i.atualizado_em AS empresa_logo_em, "
        + _REPUTACAO.format(alias="u").replace(
            "reputacao_media", "empresa_reputacao_media").replace(
            "reputacao_qtd", "empresa_reputacao_qtd")
        + " FROM diarias d "
        "JOIN usuarios u ON u.id = d.empresa_id "
        "LEFT JOIN imagens_perfil i ON i.usuario_id = u.id "
        "WHERE d.id = ?", (diaria_id,))
    return linhas[0] if linhas else None


def diaria_da_empresa(db, empresa_id, diaria_id):
    diaria = buscar_diaria(db, diaria_id)
    if not diaria or diaria["empresa_id"] != empresa_id:
        raise Erro("diária não encontrada")
    return diaria


def contagens(db, diaria_id):
    linhas = db.query(
        "SELECT status, COUNT(*) AS n FROM interesses WHERE diaria_id = ? "
        "GROUP BY status", (diaria_id,))
    c = {l["status"]: l["n"] for l in linhas}
    return {
        "interessados": c.get("interessado", 0),
        "confirmados": c.get("confirmado", 0),
        "nao_confirmados": c.get("nao_confirmado", 0),
        "desistiram": c.get("desistiu", 0),
    }


def fase(diaria, confirmados, momento=None):
    """Fase de liberação agora: oculta | prioritarios | geral | lotada |
    pausada | cancelada | encerrada."""
    momento = momento or agora()
    if diaria["status"] == "cancelada":
        return "cancelada"
    if diaria["status"] == "pausada":
        return "pausada"
    if momento >= parse_dt(diaria["inicio"]):
        return "encerrada"
    if confirmados >= diaria["vagas"]:
        return "lotada"
    if momento < parse_dt(diaria["libera_prioritarios_em"]):
        return "oculta"
    geral = diaria.get("libera_geral_em")
    if geral and momento >= parse_dt(geral):
        return "geral"
    return "prioritarios"


def eh_prioritario(db, empresa_id, freelancer_id):
    return bool(db.query(
        "SELECT id FROM prioritarios WHERE empresa_id = ? AND freelancer_id = ?",
        (empresa_id, freelancer_id)))


def visivel_para(db, diaria, freelancer_id, momento=None):
    c = contagens(db, diaria["id"])
    f = fase(diaria, c["confirmados"], momento)
    if f == "geral":
        return True, f, c
    if f == "prioritarios" and eh_prioritario(db, diaria["empresa_id"], freelancer_id):
        return True, f, c
    return False, f, c


def editar_diaria(db, empresa_id, diaria_id, dados):
    diaria = diaria_da_empresa(db, empresa_id, diaria_id)
    if diaria["status"] == "cancelada":
        raise Erro("diária cancelada não pode ser editada")
    d = validar_diaria(dados)
    c = contagens(db, diaria_id)
    if d["vagas"] < c["confirmados"]:
        raise Erro(f"já há {c['confirmados']} confirmados — vagas não podem ficar abaixo disso")
    db.execute(
        "UPDATE diarias SET funcao=?, categoria=?, data=?, inicio=?, termino=?, "
        "valor_centavos=?, vagas=?, cidade=?, local=?, descricao=?, "
        "libera_prioritarios_em=?, libera_geral_em=?, atualizado_em=? WHERE id=?",
        (d["funcao"], d["categoria"], d["data"], d["inicio"], d["termino"],
         d["valor_centavos"], d["vagas"], d["cidade"], d["local"], d["descricao"],
         d["libera_prioritarios_em"], d["libera_geral_em"], fmt_dt(agora()), diaria_id))
    auditar(db, empresa_id, "editar_diaria", str(diaria_id))
    return buscar_diaria(db, diaria_id)


def duplicar_diaria(db, empresa_id, diaria_id, nova_data=None):
    diaria = diaria_da_empresa(db, empresa_id, diaria_id)
    dados = {
        "funcao": diaria["funcao"], "categoria": diaria["categoria"],
        "data": nova_data or diaria["data"],
        "inicio": diaria["inicio"][11:16], "termino": diaria["termino"][11:16],
        "valor": f"{diaria['valor_centavos'] / 100:.2f}".replace(".", ","),
        "vagas": diaria["vagas"], "cidade": diaria["cidade"],
        "local": diaria["local"], "descricao": diaria["descricao"],
        "libera_prioritarios_em": diaria["libera_prioritarios_em"][:16],
        "libera_geral_em": (diaria["libera_geral_em"] or "")[:16],
    }
    if nova_data:
        # Mantém o mesmo intervalo entre liberação e início, na nova data.
        delta_pri = parse_dt(diaria["inicio"]) - parse_dt(diaria["libera_prioritarios_em"])
        novo_inicio = parse_dt(f"{nova_data}T{dados['inicio']}")
        dados["libera_prioritarios_em"] = fmt_dt(novo_inicio - delta_pri)[:16]
        if diaria["libera_geral_em"]:
            delta_geral = parse_dt(diaria["inicio"]) - parse_dt(diaria["libera_geral_em"])
            dados["libera_geral_em"] = fmt_dt(novo_inicio - delta_geral)[:16]
    nova = publicar_diaria(db, empresa_id, dados)
    auditar(db, empresa_id, "duplicar_diaria", f"{diaria_id}->{nova['id']}")
    return nova


def pausar_diaria(db, empresa_id, diaria_id, pausar=True):
    diaria = diaria_da_empresa(db, empresa_id, diaria_id)
    if diaria["status"] == "cancelada":
        raise Erro("diária cancelada não pode ser pausada/retomada")
    db.execute("UPDATE diarias SET status = ?, atualizado_em = ? WHERE id = ?",
               ("pausada" if pausar else "ativa", fmt_dt(agora()), diaria_id))
    auditar(db, empresa_id, "pausar_diaria" if pausar else "retomar_diaria", str(diaria_id))


def cancelar_diaria(db, empresa_id, diaria_id):
    diaria = diaria_da_empresa(db, empresa_id, diaria_id)
    if diaria["status"] == "cancelada":
        raise Erro("diária já cancelada")
    db.execute("UPDATE diarias SET status = 'cancelada', atualizado_em = ? WHERE id = ?",
               (fmt_dt(agora()), diaria_id))
    afetados = db.query(
        "SELECT freelancer_id FROM interesses WHERE diaria_id = ? "
        "AND status IN ('interessado','confirmado')", (diaria_id,))
    db.execute(
        "UPDATE interesses SET status = 'cancelado', atualizado_em = ? "
        "WHERE diaria_id = ? AND status IN ('interessado','confirmado')",
        (fmt_dt(agora()), diaria_id))
    for a in afetados:
        notificar(db, a["freelancer_id"], "cancelamento",
                  f"Diária cancelada: {diaria['funcao']}",
                  f"A empresa {diaria['empresa_nome']} cancelou a diária de "
                  f"{diaria['data'][8:10]}/{diaria['data'][5:7]}.",
                  diaria_id)
    auditar(db, empresa_id, "cancelar_diaria", str(diaria_id))


# ------------------------------------------------------------- prioritários

def adicionar_prioritario(db, empresa_id, telefone, nome=""):
    if not telefone_valido(telefone):
        raise Erro("telefone inválido — use DDD + número")
    tel = normalizar_telefone(telefone)
    empresa = buscar_usuario(db, empresa_id)
    if empresa and empresa["telefone"] == tel:
        raise Erro("esse é o telefone da própria empresa")
    if db.query("SELECT id FROM prioritarios WHERE empresa_id = ? AND telefone = ?",
                (empresa_id, tel)):
        raise Erro("esse telefone já está na sua lista de prioritários")
    conta = db.query(
        "SELECT id, nome FROM usuarios WHERE telefone = ? AND tipo = 'freelancer'",
        (tel,))
    freelancer_id = conta[0]["id"] if conta else None
    nome_final = (nome or "").strip() or (conta[0]["nome"] if conta else "")
    _, pid = db.execute(
        "INSERT INTO prioritarios (empresa_id, telefone, nome, freelancer_id, criado_em) "
        "VALUES (?,?,?,?,?)",
        (empresa_id, tel, nome_final, freelancer_id, fmt_dt(agora())))
    auditar(db, empresa_id, "adicionar_prioritario", tel)
    return pid


def remover_prioritario(db, empresa_id, prioritario_id):
    afetadas, _ = db.execute(
        "DELETE FROM prioritarios WHERE id = ? AND empresa_id = ?",
        (prioritario_id, empresa_id))
    if not afetadas:
        raise Erro("prioritário não encontrado")
    auditar(db, empresa_id, "remover_prioritario", str(prioritario_id))


def listar_prioritarios(db, empresa_id):
    return db.query(
        "SELECT p.*, u.cidade AS freelancer_cidade FROM prioritarios p "
        "LEFT JOIN usuarios u ON u.id = p.freelancer_id "
        "WHERE p.empresa_id = ? ORDER BY p.nome, p.telefone", (empresa_id,))


# ------------------------------------------------------------------ EU VOU

def eu_vou(db, freelancer_id, diaria_id, momento=None):
    momento = momento or agora()
    diaria = buscar_diaria(db, diaria_id)
    if not diaria:
        raise Erro("diária não encontrada")
    visivel, f, _ = visivel_para(db, diaria, freelancer_id, momento)
    if not visivel:
        mensagens = {
            "oculta": "essa diária ainda não abriu",
            "prioritarios": "essa diária está só para os prioritários da empresa por enquanto",
            "lotada": "as vagas dessa diária já foram confirmadas",
            "pausada": "essa diária está pausada",
            "cancelada": "essa diária foi cancelada",
            "encerrada": "essa diária já começou",
        }
        raise Erro(mensagens.get(f, "diária indisponível"))
    existente = db.query(
        "SELECT * FROM interesses WHERE diaria_id = ? AND freelancer_id = ?",
        (diaria_id, freelancer_id))
    agora_txt = fmt_dt(momento)
    if existente:
        if existente[0]["status"] in ("interessado", "confirmado"):
            raise Erro("você já demonstrou interesse nessa diária")
        if existente[0]["status"] == "nao_confirmado":
            raise Erro("a empresa não confirmou seu interesse nessa diária")
        # desistiu/cancelado: pode manifestar de novo, respeitando a fase atual
        afetadas, _ = db.execute(
            "UPDATE interesses SET status = 'interessado', atualizado_em = ? "
            "WHERE id = ? AND status IN ('desistiu','cancelado') "
            "AND (SELECT COUNT(*) FROM interesses i2 WHERE i2.diaria_id = ? "
            "     AND i2.status = 'confirmado') < "
            "    (SELECT vagas FROM diarias WHERE id = ?) "
            "AND (SELECT status FROM diarias WHERE id = ?) = 'ativa'",
            (agora_txt, existente[0]["id"], diaria_id, diaria_id, diaria_id))
        if not afetadas:
            raise Erro("as vagas dessa diária já foram confirmadas")
    else:
        # INSERT condicional atômico: revalida lotação/status no próprio SQL,
        # e o UNIQUE(diaria, freelancer) barra duplicidade em corrida.
        try:
            afetadas, _ = db.execute(
                "INSERT INTO interesses (diaria_id, freelancer_id, status, criado_em, atualizado_em) "
                "SELECT ?, ?, 'interessado', ?, ? "
                "WHERE (SELECT status FROM diarias WHERE id = ?) = 'ativa' "
                "AND (SELECT COUNT(*) FROM interesses WHERE diaria_id = ? "
                "     AND status = 'confirmado') < "
                "    (SELECT vagas FROM diarias WHERE id = ?)",
                (diaria_id, freelancer_id, agora_txt, agora_txt,
                 diaria_id, diaria_id, diaria_id))
        except Exception as e:
            if "UNIQUE" in str(e).upper() or "unique" in str(e):
                raise Erro("você já demonstrou interesse nessa diária")
            raise
        if not afetadas:
            raise Erro("as vagas dessa diária já foram confirmadas")
    freelancer = buscar_usuario(db, freelancer_id)
    notificar(db, diaria["empresa_id"], "novo_interesse",
              f"Novo interesse: {diaria['funcao']}",
              f"{freelancer['nome']} clicou EU VOU na diária de "
              f"{diaria['data'][8:10]}/{diaria['data'][5:7]}.",
              diaria_id)
    auditar(db, freelancer_id, "eu_vou", str(diaria_id))


def confirmar(db, empresa_id, diaria_id, interesse_id):
    diaria = diaria_da_empresa(db, empresa_id, diaria_id)
    # UPDATE atômico com o limite de vagas dentro da condição: mesmo com
    # cliques simultâneos, confirmados nunca passam das vagas.
    afetadas, _ = db.execute(
        "UPDATE interesses SET status = 'confirmado', atualizado_em = ? "
        "WHERE id = ? AND diaria_id = ? AND status = 'interessado' "
        "AND (SELECT COUNT(*) FROM interesses i2 WHERE i2.diaria_id = ? "
        "     AND i2.status = 'confirmado') < "
        "    (SELECT vagas FROM diarias WHERE id = ?) "
        "AND (SELECT status FROM diarias WHERE id = ?) = 'ativa'",
        (fmt_dt(agora()), interesse_id, diaria_id, diaria_id, diaria_id, diaria_id))
    if not afetadas:
        c = contagens(db, diaria_id)
        if c["confirmados"] >= diaria["vagas"]:
            raise Erro("todas as vagas já estão confirmadas")
        raise Erro("interesse não está aguardando confirmação")
    interesse = db.query("SELECT * FROM interesses WHERE id = ?", (interesse_id,))[0]
    notificar(db, interesse["freelancer_id"], "confirmacao",
              f"Você foi confirmado: {diaria['funcao']}",
              f"{diaria['empresa_nome']} confirmou você para "
              f"{diaria['data'][8:10]}/{diaria['data'][5:7]} às {diaria['inicio'][11:16]}.",
              diaria_id)
    auditar(db, empresa_id, "confirmar", f"diaria={diaria_id} interesse={interesse_id}")


def nao_confirmar(db, empresa_id, diaria_id, interesse_id):
    diaria = diaria_da_empresa(db, empresa_id, diaria_id)
    afetadas, _ = db.execute(
        "UPDATE interesses SET status = 'nao_confirmado', atualizado_em = ? "
        "WHERE id = ? AND diaria_id = ? AND status = 'interessado'",
        (fmt_dt(agora()), interesse_id, diaria_id))
    if not afetadas:
        raise Erro("interesse não está aguardando confirmação")
    interesse = db.query("SELECT * FROM interesses WHERE id = ?", (interesse_id,))[0]
    notificar(db, interesse["freelancer_id"], "nao_confirmacao",
              f"Não confirmado: {diaria['funcao']}",
              f"{diaria['empresa_nome']} não confirmou seu interesse dessa vez.",
              diaria_id)
    auditar(db, empresa_id, "nao_confirmar", f"diaria={diaria_id} interesse={interesse_id}")


def desistir(db, freelancer_id, diaria_id, momento=None):
    momento = momento or agora()
    diaria = buscar_diaria(db, diaria_id)
    if not diaria:
        raise Erro("diária não encontrada")
    if momento >= parse_dt(diaria["inicio"]):
        raise Erro("não dá para desistir depois do início da diária")
    afetadas, _ = db.execute(
        "UPDATE interesses SET status = 'desistiu', atualizado_em = ? "
        "WHERE diaria_id = ? AND freelancer_id = ? "
        "AND status IN ('interessado','confirmado')",
        (fmt_dt(momento), diaria_id, freelancer_id))
    if not afetadas:
        raise Erro("você não tem interesse ativo nessa diária")
    freelancer = buscar_usuario(db, freelancer_id)
    notificar(db, diaria["empresa_id"], "desistencia",
              f"Desistência: {diaria['funcao']}",
              f"{freelancer['nome']} desistiu da diária de "
              f"{diaria['data'][8:10]}/{diaria['data'][5:7]}. A vaga reabriu.",
              diaria_id)
    auditar(db, freelancer_id, "desistir", str(diaria_id))


def interessados_da_diaria(db, empresa_id, diaria_id):
    """Telefone só aparece aqui: para a empresa dona, de quem clicou EU VOU."""
    diaria_da_empresa(db, empresa_id, diaria_id)
    return db.query(
        "SELECT i.*, u.nome AS freelancer_nome, u.telefone AS freelancer_telefone, "
        "u.cidade AS freelancer_cidade, "
        "(im.usuario_id IS NOT NULL) AS freelancer_tem_foto, "
        "im.atualizado_em AS freelancer_foto_em, "
        "EXISTS (SELECT 1 FROM prioritarios p WHERE p.empresa_id = ? "
        "        AND p.freelancer_id = i.freelancer_id) AS prioritario, "
        + _REPUTACAO.format(alias="u").replace(
            "reputacao_media", "freelancer_reputacao_media").replace(
            "reputacao_qtd", "freelancer_reputacao_qtd") + " "
        "FROM interesses i JOIN usuarios u ON u.id = i.freelancer_id "
        "LEFT JOIN imagens_perfil im ON im.usuario_id = u.id "
        "WHERE i.diaria_id = ? ORDER BY i.criado_em", (empresa_id, diaria_id))


# ------------------------------------------------------- listagens / telas

def diarias_da_empresa(db, empresa_id):
    """Uma consulta só: contagens por subconsulta (antes era 1 + N)."""
    diarias = db.query(
        "SELECT d.*, u.nome AS empresa_nome, "
        "(i.usuario_id IS NOT NULL) AS empresa_tem_logo, "
        "i.atualizado_em AS empresa_logo_em, "
        "(SELECT COUNT(*) FROM interesses x WHERE x.diaria_id = d.id "
        " AND x.status = 'interessado') AS n_interessados, "
        "(SELECT COUNT(*) FROM interesses x WHERE x.diaria_id = d.id "
        " AND x.status = 'confirmado') AS n_confirmados "
        "FROM diarias d "
        "JOIN usuarios u ON u.id = d.empresa_id "
        "LEFT JOIN imagens_perfil i ON i.usuario_id = u.id "
        "WHERE d.empresa_id = ? ORDER BY d.data, d.inicio", (empresa_id,))
    for d in diarias:
        d["contagens"] = {"interessados": d.pop("n_interessados"),
                          "confirmados": d.pop("n_confirmados"),
                          "nao_confirmados": 0, "desistiram": 0}
        d["fase"] = fase(d, d["contagens"]["confirmados"])
    return diarias


def diarias_disponiveis(db, freelancer_id, filtros=None, momento=None,
                        gerar_avisos=True):
    """Diárias visíveis para o freelancer agora + gera notificações de
    liberação (prioritária/geral) uma única vez por usuário/diária/fase.
    gerar_avisos=False (HEAD) só lê, sem gravar notificação.

    Uma consulta só traz contagens, prioritário, meu status e reputação
    da empresa (antes eram 1 + 3 por diária — o gargalo no Turso).
    """
    momento = momento or agora()
    filtros = filtros or {}
    diarias = db.query(
        "SELECT d.*, u.nome AS empresa_nome, "
        "(i.usuario_id IS NOT NULL) AS empresa_tem_logo, "
        "i.atualizado_em AS empresa_logo_em, "
        "(SELECT COUNT(*) FROM interesses x WHERE x.diaria_id = d.id "
        " AND x.status = 'interessado') AS n_interessados, "
        "(SELECT COUNT(*) FROM interesses x WHERE x.diaria_id = d.id "
        " AND x.status = 'confirmado') AS n_confirmados, "
        "EXISTS (SELECT 1 FROM prioritarios p WHERE p.empresa_id = d.empresa_id "
        "        AND p.freelancer_id = ?) AS prioritario, "
        "(SELECT status FROM interesses x WHERE x.diaria_id = d.id "
        " AND x.freelancer_id = ?) AS meu_status, "
        + _REPUTACAO.format(alias="u").replace(
            "reputacao_media", "empresa_reputacao_media").replace(
            "reputacao_qtd", "empresa_reputacao_qtd")
        + " FROM diarias d "
        "JOIN usuarios u ON u.id = d.empresa_id "
        "LEFT JOIN imagens_perfil i ON i.usuario_id = u.id "
        "WHERE d.status = 'ativa' AND d.inicio > ? ORDER BY d.data, d.inicio",
        (freelancer_id, freelancer_id, fmt_dt(momento)))
    resultado = []
    for d in diarias:
        c = {"interessados": d.pop("n_interessados"),
             "confirmados": d.pop("n_confirmados"),
             "nao_confirmados": 0, "desistiram": 0}
        f = fase(d, c["confirmados"], momento)
        prioritario = bool(d["prioritario"])
        if gerar_avisos and f == "prioritarios" and prioritario:
            notificar(db, freelancer_id, "liberacao_prioritaria",
                      f"Abriu pra você primeiro: {d['funcao']}",
                      f"{d['empresa_nome']} liberou a diária de "
                      f"{d['data'][8:10]}/{d['data'][5:7]} para os prioritários.",
                      d["id"], chave=f"lib-pri:{freelancer_id}:{d['id']}")
        elif gerar_avisos and f == "geral":
            notificar(db, freelancer_id, "liberacao_geral",
                      f"Nova diária disponível: {d['funcao']}",
                      f"{d['empresa_nome']} abriu vagas para "
                      f"{d['data'][8:10]}/{d['data'][5:7]}.",
                      d["id"], chave=f"lib-geral:{freelancer_id}:{d['id']}")
        visivel = f == "geral" or (f == "prioritarios" and prioritario)
        if not visivel:
            continue
        if filtros.get("cidade") and filtros["cidade"].lower() not in (d["cidade"] or "").lower():
            continue
        if filtros.get("categoria") and d["categoria"] != filtros["categoria"]:
            continue
        if filtros.get("data") and d["data"] != filtros["data"]:
            continue
        if filtros.get("valor_min") and d["valor_centavos"] < filtros["valor_min"]:
            continue
        if filtros.get("valor_max") and d["valor_centavos"] > filtros["valor_max"]:
            continue
        d["contagens"] = c
        d["fase"] = f
        d["prioritario"] = prioritario
        d["vagas_restantes"] = max(0, d["vagas"] - c["confirmados"])
        resultado.append(d)
    return resultado


def minhas_diarias(db, freelancer_id):
    linhas = db.query(
        "SELECT i.status AS meu_status, i.criado_em AS interesse_em, d.*, "
        "u.nome AS empresa_nome, "
        "(im.usuario_id IS NOT NULL) AS empresa_tem_logo, "
        "im.atualizado_em AS empresa_logo_em, "
        + _REPUTACAO.format(alias="u").replace(
            "reputacao_media", "empresa_reputacao_media").replace(
            "reputacao_qtd", "empresa_reputacao_qtd")
        + ", (SELECT estrelas FROM avaliacoes a WHERE a.diaria_id = d.id "
        "    AND a.avaliador_id = ?) AS minha_avaliacao, "
        "(SELECT comentario FROM avaliacoes a WHERE a.diaria_id = d.id "
        "    AND a.avaliador_id = ?) AS meu_comentario "
        "FROM interesses i "
        "JOIN diarias d ON d.id = i.diaria_id "
        "JOIN usuarios u ON u.id = d.empresa_id "
        "LEFT JOIN imagens_perfil im ON im.usuario_id = u.id "
        "WHERE i.freelancer_id = ? ORDER BY d.data DESC, d.inicio DESC",
        (freelancer_id, freelancer_id, freelancer_id))
    grupos = {"aguardando": [], "confirmadas": [], "encerradas": []}
    for l in linhas:
        if l["meu_status"] == "interessado":
            grupos["aguardando"].append(l)
        elif l["meu_status"] == "confirmado":
            grupos["confirmadas"].append(l)
        else:
            grupos["encerradas"].append(l)
    return grupos


def notificacoes_do_usuario(db, usuario_id, limite=50):
    return db.query(
        "SELECT * FROM notificacoes WHERE usuario_id = ? "
        "ORDER BY id DESC LIMIT ?", (usuario_id, limite))


def nao_lidas(db, usuario_id):
    linhas = db.query(
        "SELECT COUNT(*) AS n FROM notificacoes WHERE usuario_id = ? AND lida = 0",
        (usuario_id,))
    return linhas[0]["n"] if linhas else 0


def marcar_notificacoes_lidas(db, usuario_id):
    db.execute("UPDATE notificacoes SET lida = 1 WHERE usuario_id = ?", (usuario_id,))


def categorias_ativas(db):
    return [l["nome"] for l in db.query(
        "SELECT nome FROM categorias WHERE ativa = 1 ORDER BY nome")]


# --------------------------------------------------------------- avaliações

def avaliacao_liberada(diaria, momento=None):
    """Avaliar só depois do término: antes vira retaliação/pressão."""
    return (momento or agora()) >= parse_dt(diaria["termino"])


def avaliar(db, avaliador, diaria_id, estrelas, comentario="", momento=None):
    """Empresa avalia freelancer confirmado e vice-versa, após o término.

    Uma avaliação por diária por lado; reavaliar edita a própria (criação e
    edição registradas). Ninguém apaga/edita avaliação alheia: a linha é
    sempre (diaria, avaliador da sessão). Tudo salvo no banco.
    """
    momento = momento or agora()
    try:
        estrelas = int(estrelas)
    except (TypeError, ValueError):
        estrelas = 0
    if estrelas < 1 or estrelas > 5:
        raise Erro("escolha de 1 a 5 estrelas")
    comentario = (comentario or "").strip()[:500]
    diaria = buscar_diaria(db, diaria_id)
    if not diaria:
        raise Erro("diária não encontrada")
    if diaria["status"] == "cancelada":
        raise Erro("diária cancelada não recebe avaliação")
    if not avaliacao_liberada(diaria, momento):
        raise Erro("a avaliação libera depois do término da diária "
                   f"({diaria['data'][8:10]}/{diaria['data'][5:7]} "
                   f"às {diaria['termino'][11:16]})")
    if avaliador["tipo"] == "empresa":
        # Empresa avalia um freelancer específico: avaliar_freelancer().
        raise Erro("escolha o freelancer confirmado para avaliar")
    # Freelancer avalia a empresa da diária em que foi confirmado.
    interesse = db.query(
        "SELECT status FROM interesses WHERE diaria_id = ? AND freelancer_id = ?",
        (diaria_id, avaliador["id"]))
    if not interesse or interesse[0]["status"] != "confirmado":
        raise Erro("só quem foi confirmado e trabalhou pode avaliar")
    return _gravar_avaliacao(db, diaria, avaliador["id"],
                             diaria["empresa_id"], estrelas, comentario, momento)


def avaliar_freelancer(db, empresa, diaria_id, freelancer_id, estrelas,
                       comentario="", momento=None):
    momento = momento or agora()
    try:
        estrelas = int(estrelas)
    except (TypeError, ValueError):
        estrelas = 0
    if estrelas < 1 or estrelas > 5:
        raise Erro("escolha de 1 a 5 estrelas")
    diaria = diaria_da_empresa(db, empresa["id"], diaria_id)
    if diaria["status"] == "cancelada":
        raise Erro("diária cancelada não recebe avaliação")
    if not avaliacao_liberada(diaria, momento):
        raise Erro("a avaliação libera depois do término da diária")
    interesse = db.query(
        "SELECT status FROM interesses WHERE diaria_id = ? AND freelancer_id = ?",
        (diaria_id, freelancer_id))
    if not interesse or interesse[0]["status"] != "confirmado":
        raise Erro("só dá para avaliar freelancer confirmado nesta diária")
    return _gravar_avaliacao(db, diaria, empresa["id"], freelancer_id,
                             estrelas, (comentario or "").strip()[:500], momento)


def _gravar_avaliacao(db, diaria, avaliador_id, avaliado_id, estrelas,
                      comentario, momento):
    if avaliador_id == avaliado_id:
        raise Erro("não dá para avaliar a si mesmo")
    agora_txt = fmt_dt(momento)
    existente = db.query(
        "SELECT id, oculta FROM avaliacoes WHERE diaria_id = ? AND avaliador_id = ?",
        (diaria["id"], avaliador_id))
    if existente:
        # Editar a própria: se o admin ocultou, continua oculta.
        db.execute(
            "UPDATE avaliacoes SET estrelas = ?, comentario = ?, "
            "atualizado_em = ? WHERE id = ?",
            (estrelas, comentario, agora_txt, existente[0]["id"]))
        acao = "avaliacao_editada"
    else:
        db.execute(
            "INSERT INTO avaliacoes (diaria_id, avaliador_id, avaliado_id, "
            "estrelas, comentario, criado_em, atualizado_em) "
            "VALUES (?,?,?,?,?,?,?)",
            (diaria["id"], avaliador_id, avaliado_id, estrelas, comentario,
             agora_txt, agora_txt))
        acao = "avaliacao_criada"
    # Auditoria sem o conteúdo: só quem, qual diária, quantas estrelas.
    auditar(db, avaliador_id, acao,
            f"diaria={diaria['id']} avaliado={avaliado_id} estrelas={estrelas}")
    notificar(db, avaliado_id, "avaliacao_recebida",
              f"Você recebeu uma avaliação: {estrelas} estrela(s)",
              f"Referente à diária {diaria['funcao']} de "
              f"{diaria['data'][8:10]}/{diaria['data'][5:7]}.",
              diaria["id"])
    return True


def reputacao(db, usuario_id):
    linhas = db.query(
        "SELECT AVG(estrelas) AS media, COUNT(*) AS qtd FROM avaliacoes "
        "WHERE avaliado_id = ? AND oculta = 0", (usuario_id,))
    linha = linhas[0] if linhas else {"media": None, "qtd": 0}
    return {"media": linha["media"], "qtd": linha["qtd"] or 0}


def avaliacoes_recebidas(db, usuario_id, limite=10):
    """Comentários recentes visíveis (ocultas pelo admin não aparecem)."""
    return db.query(
        "SELECT a.estrelas, a.comentario, a.criado_em, a.atualizado_em, "
        "u.nome AS avaliador_nome, d.funcao FROM avaliacoes a "
        "JOIN usuarios u ON u.id = a.avaliador_id "
        "JOIN diarias d ON d.id = a.diaria_id "
        "WHERE a.avaliado_id = ? AND a.oculta = 0 "
        "ORDER BY a.id DESC LIMIT ?", (usuario_id, limite))


def avaliacoes_da_diaria(db, diaria_id):
    return db.query(
        "SELECT a.*, u.nome AS avaliador_nome, v.nome AS avaliado_nome "
        "FROM avaliacoes a JOIN usuarios u ON u.id = a.avaliador_id "
        "JOIN usuarios v ON v.id = a.avaliado_id "
        "WHERE a.diaria_id = ? ORDER BY a.id", (diaria_id,))


def ocultar_avaliacao(db, avaliacao_id, ocultar=True):
    afetadas, _ = db.execute(
        "UPDATE avaliacoes SET oculta = ? WHERE id = ?",
        (1 if ocultar else 0, avaliacao_id))
    if not afetadas:
        raise Erro("avaliação não encontrada")
    auditar(db, "admin", "avaliacao_ocultada" if ocultar else "avaliacao_reexibida",
            str(avaliacao_id))


# ------------------------------------------------------------ Web Push (PWA)

def salvar_assinatura_push(db, usuario_id, endpoint, p256dh="", auth=""):
    endpoint = (endpoint or "").strip()
    if not endpoint.startswith("https://") or len(endpoint) > 1000:
        raise Erro("assinatura de notificação inválida")
    agora_txt = fmt_dt(agora())
    db.execute(
        "INSERT INTO push_assinaturas (usuario_id, endpoint, p256dh, auth, "
        "criado_em, atualizado_em) VALUES (?,?,?,?,?,?) "
        "ON CONFLICT(endpoint) DO UPDATE SET usuario_id = excluded.usuario_id, "
        "p256dh = excluded.p256dh, auth = excluded.auth, "
        "atualizado_em = excluded.atualizado_em",
        (usuario_id, endpoint, (p256dh or "")[:200], (auth or "")[:100],
         agora_txt, agora_txt))
    # Auditoria sem endpoint/chaves — só o evento.
    auditar(db, usuario_id, "push_ativado")
    return True


def remover_assinatura_push(db, usuario_id, endpoint):
    afetadas, _ = db.execute(
        "DELETE FROM push_assinaturas WHERE usuario_id = ? AND endpoint = ?",
        (usuario_id, (endpoint or "").strip()))
    if afetadas:
        auditar(db, usuario_id, "push_desativado")
    return bool(afetadas)


def assinaturas_push(db, usuario_id):
    return db.query(
        "SELECT endpoint, p256dh, auth FROM push_assinaturas "
        "WHERE usuario_id = ?", (usuario_id,))


def remover_assinatura_morta(db, endpoint):
    """Push service respondeu 404/410: assinatura morreu, apaga."""
    db.execute("DELETE FROM push_assinaturas WHERE endpoint = ?", (endpoint,))


# ------------------------------------------------------- dashboard do admin
# Números REAIS do banco, em poucas consultas agregadas (5 no total):
# 1) KPIs + funil + saúde + período anterior, 2) série por dia,
# 3) recortes categoria/cidade, 4) rankings, 5) linha do tempo.
# O polling da dashboard repete só essas 5 — nada de N+1 no Turso.

def _variacao(atual, anterior):
    """Variação % vs período anterior; None quando não há base (anterior
    zero) — a tela mostra 'novo' em vez de inventar percentual."""
    if not anterior:
        return None
    return round(100.0 * (atual - anterior) / anterior, 1)


def dashboard_admin(db, periodo_dias=30, momento=None):
    """Retrato completo da operação para o admin geral.

    Definições (as mesmas exibidas na tela):
    - online agora: sessão válida com atividade nos últimos
      JANELA_ONLINE_MIN minutos (usuário contado 1x, mesmo com 2 aparelhos);
    - diárias abertas: ativas, ainda não começaram e com vaga livre;
    - mão de obra conseguida: interesses confirmados;
    - diárias concluídas: ativas, término já passou e com confirmado;
    - valor: valor da diária × confirmados (o que a mão de obra rendeu
      em diárias confirmadas/concluídas — informativo, sem pagamento).
    """
    momento = momento or agora()
    periodo = 14 if int(periodo_dias or 30) == 14 else 30
    hoje = momento.date()
    inicio_periodo = hoje - timedelta(days=periodo - 1)
    inicio_anterior = inicio_periodo - timedelta(days=periodo)
    amanha = hoje + timedelta(days=1)
    agora_txt = fmt_dt(momento)
    limite_online = fmt_dt(momento - timedelta(minutes=JANELA_ONLINE_MIN))
    p_ini = inicio_periodo.isoformat()
    p_ant = inicio_anterior.isoformat()
    p_fim = amanha.isoformat()

    # -- 1) KPIs + funil + saúde + comparativo de período, numa consulta só
    k = db.query(
        "SELECT "
        "(SELECT COUNT(*) FROM usuarios WHERE tipo='empresa') AS empresas, "
        "(SELECT COUNT(*) FROM usuarios WHERE tipo='freelancer') AS freelancers, "
        "(SELECT COUNT(*) FROM usuarios WHERE bloqueado=1) AS bloqueados, "
        "(SELECT COUNT(DISTINCT CASE WHEN usuario_id IS NOT NULL "
        "  THEN papel || ':' || usuario_id ELSE 'admin:' || token END) "
        " FROM sessoes WHERE expira_em > ? AND ultima_atividade_em >= ?) "
        "  AS online_total, "
        "(SELECT COUNT(DISTINCT usuario_id) FROM sessoes "
        " WHERE papel='empresa' AND expira_em > ? "
        "   AND ultima_atividade_em >= ?) AS online_empresas, "
        "(SELECT COUNT(DISTINCT usuario_id) FROM sessoes "
        " WHERE papel='freelancer' AND expira_em > ? "
        "   AND ultima_atividade_em >= ?) AS online_freelancers, "
        "(SELECT COUNT(*) FROM sessoes WHERE papel='admin' "
        "   AND expira_em > ? AND ultima_atividade_em >= ?) AS online_admin, "
        "(SELECT COUNT(*) FROM sessoes WHERE expira_em > ?) AS sessoes_validas, "
        "(SELECT COUNT(*) FROM diarias) AS diarias_total, "
        "(SELECT COUNT(*) FROM diarias d WHERE d.status='ativa' "
        "   AND d.inicio > ? AND (SELECT COUNT(*) FROM interesses i "
        "     WHERE i.diaria_id=d.id AND i.status='confirmado') < d.vagas) "
        "  AS diarias_abertas, "
        "(SELECT COUNT(*) FROM diarias WHERE data = ? "
        "   AND status <> 'cancelada') AS diarias_hoje, "
        "(SELECT COALESCE(SUM(vagas),0) FROM diarias "
        "  WHERE status <> 'cancelada') AS vagas_ofertadas, "
        "(SELECT COUNT(*) FROM interesses) AS eu_vou_total, "
        "(SELECT COUNT(*) FROM interesses WHERE status='interessado') "
        "  AS aguardando, "
        "(SELECT COUNT(*) FROM interesses WHERE status='confirmado') "
        "  AS confirmados, "
        "(SELECT COUNT(*) FROM interesses WHERE status='nao_confirmado') "
        "  AS nao_confirmados, "
        "(SELECT COUNT(*) FROM interesses WHERE status='desistiu') "
        "  AS desistencias, "
        "(SELECT COUNT(*) FROM diarias d WHERE d.status='ativa' "
        "   AND d.termino <= ? AND EXISTS (SELECT 1 FROM interesses i "
        "     WHERE i.diaria_id=d.id AND i.status='confirmado')) "
        "  AS diarias_concluidas, "
        "(SELECT COUNT(*) FROM diarias d WHERE EXISTS (SELECT 1 "
        "   FROM interesses i WHERE i.diaria_id=d.id "
        "     AND i.status <> 'cancelado')) AS funil_com_interessados, "
        "(SELECT COUNT(*) FROM diarias d WHERE d.status <> 'cancelada' "
        "   AND (SELECT COUNT(*) FROM interesses i WHERE i.diaria_id=d.id "
        "     AND i.status='confirmado') >= d.vagas) AS funil_preenchidas, "
        "(SELECT COALESCE(SUM(d.valor_centavos),0) FROM interesses i "
        "  JOIN diarias d ON d.id=i.diaria_id WHERE i.status='confirmado') "
        "  AS valor_confirmadas_centavos, "
        "(SELECT COALESCE(SUM(d.valor_centavos),0) FROM interesses i "
        "  JOIN diarias d ON d.id=i.diaria_id WHERE i.status='confirmado' "
        "    AND d.status='ativa' AND d.termino <= ?) "
        "  AS valor_concluidas_centavos, "
        "(SELECT AVG(estrelas) FROM avaliacoes WHERE oculta=0) "
        "  AS avaliacao_media, "
        "(SELECT COUNT(*) FROM avaliacoes WHERE oculta=0) AS avaliacoes_qtd, "
        "(SELECT COUNT(*) FROM avaliacoes WHERE oculta=1) "
        "  AS avaliacoes_ocultas, "
        "(SELECT COUNT(*) FROM notificacoes) AS notificacoes_total, "
        "(SELECT COUNT(*) FROM notificacoes WHERE lida=0) "
        "  AS notificacoes_nao_lidas, "
        "(SELECT COUNT(*) FROM push_assinaturas) AS push_assinaturas, "
        "(SELECT COUNT(*) FROM prioritarios) AS prioritarios_total, "
        "(SELECT COUNT(*) FROM prioritarios WHERE freelancer_id IS NOT NULL) "
        "  AS prioritarios_vinculados, "
        "(SELECT COUNT(*) FROM imagens_perfil) AS imagens_total, "
        "(SELECT COUNT(*) FROM categorias WHERE ativa=1) AS categorias_ativas, "
        "(SELECT COUNT(*) FROM auditoria) AS auditoria_total, "
        # período atual x anterior (cadastros, diárias, EU VOU, confirmações)
        "(SELECT COUNT(*) FROM usuarios WHERE tipo='empresa' "
        "   AND criado_em >= ? AND criado_em < ?) AS cad_empresas, "
        "(SELECT COUNT(*) FROM usuarios WHERE tipo='empresa' "
        "   AND criado_em >= ? AND criado_em < ?) AS cad_empresas_ant, "
        "(SELECT COUNT(*) FROM usuarios WHERE tipo='freelancer' "
        "   AND criado_em >= ? AND criado_em < ?) AS cad_freelancers, "
        "(SELECT COUNT(*) FROM usuarios WHERE tipo='freelancer' "
        "   AND criado_em >= ? AND criado_em < ?) AS cad_freelancers_ant, "
        "(SELECT COUNT(*) FROM diarias WHERE criado_em >= ? "
        "   AND criado_em < ?) AS diarias_periodo, "
        "(SELECT COUNT(*) FROM diarias WHERE criado_em >= ? "
        "   AND criado_em < ?) AS diarias_periodo_ant, "
        "(SELECT COUNT(*) FROM interesses WHERE criado_em >= ? "
        "   AND criado_em < ?) AS eu_vou_periodo, "
        "(SELECT COUNT(*) FROM interesses WHERE criado_em >= ? "
        "   AND criado_em < ?) AS eu_vou_periodo_ant, "
        "(SELECT COUNT(*) FROM interesses WHERE status='confirmado' "
        "   AND atualizado_em >= ? AND atualizado_em < ?) "
        "  AS confirmados_periodo, "
        "(SELECT COUNT(*) FROM interesses WHERE status='confirmado' "
        "   AND atualizado_em >= ? AND atualizado_em < ?) "
        "  AS confirmados_periodo_ant",
        (agora_txt, limite_online, agora_txt, limite_online,
         agora_txt, limite_online, agora_txt, limite_online, agora_txt,
         agora_txt, hoje.isoformat(), agora_txt, agora_txt,
         p_ini, p_fim, p_ant, p_ini, p_ini, p_fim, p_ant, p_ini,
         p_ini, p_fim, p_ant, p_ini, p_ini, p_fim, p_ant, p_ini,
         p_ini, p_fim, p_ant, p_ini))[0]

    # -- 2) série por dia (cadastros, diárias, EU VOU, confirmações)
    serie = db.query(
        "WITH RECURSIVE dias(dia) AS ("
        "  SELECT ? UNION ALL SELECT date(dia, '+1 day') FROM dias "
        "  WHERE dia < ?) "
        "SELECT dia, "
        "(SELECT COUNT(*) FROM usuarios u WHERE u.tipo='empresa' "
        "   AND u.criado_em >= dia AND u.criado_em < date(dia,'+1 day')) "
        "  AS empresas, "
        "(SELECT COUNT(*) FROM usuarios u WHERE u.tipo='freelancer' "
        "   AND u.criado_em >= dia AND u.criado_em < date(dia,'+1 day')) "
        "  AS freelancers, "
        "(SELECT COUNT(*) FROM diarias d WHERE d.criado_em >= dia "
        "   AND d.criado_em < date(dia,'+1 day')) AS diarias, "
        "(SELECT COUNT(*) FROM interesses i WHERE i.criado_em >= dia "
        "   AND i.criado_em < date(dia,'+1 day')) AS eu_vou, "
        "(SELECT COUNT(*) FROM interesses i WHERE i.status='confirmado' "
        "   AND i.atualizado_em >= dia "
        "   AND i.atualizado_em < date(dia,'+1 day')) AS confirmados "
        "FROM dias ORDER BY dia",
        (p_ini, hoje.isoformat()))

    # -- 3) recortes: categoria e cidade (top 8 de cada)
    recortes = db.query(
        "SELECT * FROM (SELECT 'categoria' AS tipo, "
        "  COALESCE(NULLIF(categoria,''),'Sem categoria') AS rotulo, "
        "  COUNT(*) AS diarias, COALESCE(SUM(vagas),0) AS vagas "
        "  FROM diarias WHERE status <> 'cancelada' GROUP BY rotulo "
        "  ORDER BY diarias DESC, rotulo LIMIT 8) "
        "UNION ALL "
        "SELECT * FROM (SELECT 'cidade' AS tipo, "
        "  COALESCE(NULLIF(cidade,''),'Sem cidade') AS rotulo, "
        "  COUNT(*) AS diarias, COALESCE(SUM(vagas),0) AS vagas "
        "  FROM diarias WHERE status <> 'cancelada' GROUP BY rotulo "
        "  ORDER BY diarias DESC, rotulo LIMIT 8)")

    # -- 4) rankings: empresas mais ativas e freelancers mais confirmados
    rankings = db.query(
        "SELECT * FROM (SELECT 'empresa' AS tipo, u.nome AS nome, "
        "  COUNT(DISTINCT d.id) AS diarias, "
        "  (SELECT COUNT(*) FROM interesses i JOIN diarias dd "
        "     ON dd.id=i.diaria_id WHERE dd.empresa_id=u.id "
        "     AND i.status='confirmado') AS confirmados, "
        "  (SELECT COALESCE(SUM(dd.valor_centavos),0) FROM interesses i "
        "     JOIN diarias dd ON dd.id=i.diaria_id "
        "     WHERE dd.empresa_id=u.id AND i.status='confirmado') "
        "    AS valor_centavos, "
        "  (SELECT AVG(a.estrelas) FROM avaliacoes a "
        "     WHERE a.avaliado_id=u.id AND a.oculta=0) AS avaliacao_media "
        "  FROM usuarios u JOIN diarias d ON d.empresa_id=u.id "
        "  WHERE u.tipo='empresa' GROUP BY u.id "
        "  ORDER BY confirmados DESC, diarias DESC, u.nome LIMIT 5) "
        "UNION ALL "
        "SELECT * FROM (SELECT 'freelancer' AS tipo, u.nome AS nome, "
        "  (SELECT COUNT(*) FROM interesses i WHERE i.freelancer_id=u.id) "
        "    AS diarias, "
        "  COUNT(*) AS confirmados, "
        "  COALESCE(SUM(d.valor_centavos),0) AS valor_centavos, "
        "  (SELECT AVG(a.estrelas) FROM avaliacoes a "
        "     WHERE a.avaliado_id=u.id AND a.oculta=0) AS avaliacao_media "
        "  FROM usuarios u JOIN interesses i ON i.freelancer_id=u.id "
        "    AND i.status='confirmado' "
        "  JOIN diarias d ON d.id=i.diaria_id "
        "  WHERE u.tipo='freelancer' GROUP BY u.id "
        "  ORDER BY confirmados DESC, valor_centavos DESC, u.nome LIMIT 5)")

    # -- 5) linha do tempo: últimas atividades (sem telefone/CPF)
    atividades = db.query(
        "SELECT * FROM ("
        "  SELECT 'cadastro' AS tipo, criado_em AS quando, "
        "    nome || ' entrou como ' || tipo AS titulo, cidade AS detalhe "
        "    FROM usuarios ORDER BY id DESC LIMIT 10) "
        "UNION ALL SELECT * FROM ("
        "  SELECT 'diaria', d.criado_em, u.nome || ' publicou: ' || d.funcao, "
        "    d.cidade || ' · ' || d.vagas || ' vaga(s)' "
        "    FROM diarias d JOIN usuarios u ON u.id=d.empresa_id "
        "    ORDER BY d.id DESC LIMIT 10) "
        "UNION ALL SELECT * FROM ("
        "  SELECT 'eu_vou', i.criado_em, "
        "    f.nome || ' clicou EU VOU em ' || d.funcao, u.nome "
        "    FROM interesses i JOIN usuarios f ON f.id=i.freelancer_id "
        "    JOIN diarias d ON d.id=i.diaria_id "
        "    JOIN usuarios u ON u.id=d.empresa_id "
        "    ORDER BY i.id DESC LIMIT 10) "
        "UNION ALL SELECT * FROM ("
        "  SELECT 'confirmacao', i.atualizado_em, "
        "    f.nome || ' confirmado em ' || d.funcao, u.nome "
        "    FROM interesses i JOIN usuarios f ON f.id=i.freelancer_id "
        "    JOIN diarias d ON d.id=i.diaria_id "
        "    JOIN usuarios u ON u.id=d.empresa_id "
        "    WHERE i.status='confirmado' "
        "    ORDER BY i.atualizado_em DESC, i.id DESC LIMIT 10) "
        "UNION ALL SELECT * FROM ("
        "  SELECT 'avaliacao', a.criado_em, "
        "    u.nome || ' avaliou ' || v.nome || ' com ' || a.estrelas "
        "      || ' estrela(s)', d.funcao "
        "    FROM avaliacoes a JOIN usuarios u ON u.id=a.avaliador_id "
        "    JOIN usuarios v ON v.id=a.avaliado_id "
        "    JOIN diarias d ON d.id=a.diaria_id "
        "    ORDER BY a.id DESC LIMIT 10) "
        "ORDER BY quando DESC LIMIT 20")

    publicadas = k["diarias_total"]
    def pct(parte):
        return round(100.0 * parte / publicadas, 1) if publicadas else 0.0

    return {
        "gerado_em": agora_txt,
        "periodo_dias": periodo,
        "janela_online_min": JANELA_ONLINE_MIN,
        "kpis": {
            "empresas": k["empresas"],
            "freelancers": k["freelancers"],
            "bloqueados": k["bloqueados"],
            "online_total": k["online_total"],
            "online_empresas": k["online_empresas"],
            "online_freelancers": k["online_freelancers"],
            "online_admin": k["online_admin"],
            "sessoes_validas": k["sessoes_validas"],
            "diarias_total": publicadas,
            "diarias_abertas": k["diarias_abertas"],
            "diarias_hoje": k["diarias_hoje"],
            "vagas_ofertadas": k["vagas_ofertadas"],
            "eu_vou_total": k["eu_vou_total"],
            "aguardando": k["aguardando"],
            "confirmados": k["confirmados"],
            "nao_confirmados": k["nao_confirmados"],
            "desistencias": k["desistencias"],
            "diarias_concluidas": k["diarias_concluidas"],
            "taxa_preenchimento": (round(100.0 * k["confirmados"]
                                          / k["vagas_ofertadas"], 1)
                                   if k["vagas_ofertadas"] else 0.0),
            "taxa_confirmacao": (round(100.0 * k["confirmados"]
                                        / k["eu_vou_total"], 1)
                                 if k["eu_vou_total"] else 0.0),
            "valor_confirmadas_centavos": k["valor_confirmadas_centavos"],
            "valor_concluidas_centavos": k["valor_concluidas_centavos"],
            "avaliacao_media": (round(k["avaliacao_media"], 2)
                                if k["avaliacao_media"] is not None else None),
            "avaliacoes_qtd": k["avaliacoes_qtd"],
            "avaliacoes_ocultas": k["avaliacoes_ocultas"],
        },
        "periodo": {
            "cad_empresas": k["cad_empresas"],
            "cad_freelancers": k["cad_freelancers"],
            "diarias": k["diarias_periodo"],
            "eu_vou": k["eu_vou_periodo"],
            "confirmados": k["confirmados_periodo"],
            "variacoes": {
                "cad_empresas": _variacao(k["cad_empresas"],
                                          k["cad_empresas_ant"]),
                "cad_freelancers": _variacao(k["cad_freelancers"],
                                             k["cad_freelancers_ant"]),
                "diarias": _variacao(k["diarias_periodo"],
                                     k["diarias_periodo_ant"]),
                "eu_vou": _variacao(k["eu_vou_periodo"],
                                    k["eu_vou_periodo_ant"]),
                "confirmados": _variacao(k["confirmados_periodo"],
                                         k["confirmados_periodo_ant"]),
            },
        },
        "funil": [
            {"etapa": "Publicadas", "qtd": publicadas, "pct": pct(publicadas)},
            {"etapa": "Com interessados", "qtd": k["funil_com_interessados"],
             "pct": pct(k["funil_com_interessados"])},
            {"etapa": "Preenchidas", "qtd": k["funil_preenchidas"],
             "pct": pct(k["funil_preenchidas"])},
            {"etapa": "Concluídas", "qtd": k["diarias_concluidas"],
             "pct": pct(k["diarias_concluidas"])},
        ],
        "serie": serie,
        "recortes": {
            "categoria": [r for r in recortes if r["tipo"] == "categoria"],
            "cidade": [r for r in recortes if r["tipo"] == "cidade"],
        },
        "rankings": {
            "empresas": [r for r in rankings if r["tipo"] == "empresa"],
            "freelancers": [r for r in rankings if r["tipo"] == "freelancer"],
        },
        "atividades": atividades,
        "saude": {
            "registros_principais": (
                k["empresas"] + k["freelancers"] + publicadas
                + k["eu_vou_total"] + k["avaliacoes_qtd"]
                + k["avaliacoes_ocultas"] + k["notificacoes_total"]),
            "notificacoes_total": k["notificacoes_total"],
            "notificacoes_nao_lidas": k["notificacoes_nao_lidas"],
            "push_assinaturas": k["push_assinaturas"],
            "prioritarios_total": k["prioritarios_total"],
            "prioritarios_vinculados": k["prioritarios_vinculados"],
            "imagens_total": k["imagens_total"],
            "categorias_ativas": k["categorias_ativas"],
            "auditoria_total": k["auditoria_total"],
        },
    }
