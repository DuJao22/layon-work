"""Fluxo completo via HTTP real: cadastro empresa → prioritário pendente →
publicar → EU VOU (prioritário e público) → confirmar → notificações → admin.
"""
import http.client
import json
import os
import re
import sys
import threading
import unittest
from datetime import timedelta
from http.server import ThreadingHTTPServer
from urllib.parse import urlencode

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
os.environ["ADMIN_USUARIO"] = "admin-teste"
os.environ["ADMIN_SENHA"] = "senha-teste-admin"

from layonwork import domain as dom  # noqa: E402
from layonwork.db import LocalDB  # noqa: E402
from layonwork.web import App, criar_handler  # noqa: E402


class Cliente:
    def __init__(self, porta):
        self.porta = porta
        self.cookie = ""

    def pedir(self, metodo, caminho, dados=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=10)
        corpo = urlencode(dados) if dados is not None else None
        headers = {"Cookie": self.cookie}
        if corpo is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        conn.request(metodo, caminho, corpo, headers)
        resp = conn.getresponse()
        texto = resp.read().decode()
        for nome, valor in resp.getheaders():
            if nome.lower() == "set-cookie" and valor.startswith("sessao="):
                self.cookie = valor.split(";")[0]
        conn.close()
        return resp.status, resp.getheader("Location") or "", texto

    def csrf(self, caminho):
        _, _, html = self.pedir("GET", caminho)
        m = re.search(r'name="csrf" value="([^"]+)"', html)
        assert m, f"csrf não encontrado em {caminho}"
        return m.group(1)


class TestFluxoHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = App(db=LocalDB(":memory:"), configurado=False)
        cls.servidor = ThreadingHTTPServer(("127.0.0.1", 0), criar_handler(cls.app))
        cls.porta = cls.servidor.server_address[1]
        cls.thread = threading.Thread(target=cls.servidor.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.servidor.shutdown()

    def test_fluxo_completo(self):
        empresa = Cliente(self.porta)
        # health honesto: banco local, não configurado
        status, _, corpo = empresa.pedir("GET", "/api/health")
        self.assertEqual(status, 200)
        saude = json.loads(corpo)
        self.assertEqual(saude["banco"], "sqlite3-local")
        self.assertFalse(saude["configurado"])

        # cadastro da empresa
        status, destino, _ = empresa.pedir("POST", "/cadastro", {
            "tipo": "empresa", "nome": "Buffet Sabor", "telefone": "31999990001",
            "cpf": "529.982.247-25",
            "cidade": "Contagem", "senha": "senha123", "consentimento": "1"})
        self.assertEqual((status, destino), (303, "/empresa"))

        # prioritário pendente (ainda sem conta)
        csrf = empresa.csrf("/empresa/prioritarios")
        status, _, _ = empresa.pedir("POST", "/empresa/prioritarios", {
            "csrf": csrf, "telefone": "31988880001", "nome": "Ana"})
        self.assertEqual(status, 303)
        _, _, html = empresa.pedir("GET", "/empresa/prioritarios")
        self.assertIn("pendente", html)

        # publica diária já na janela prioritária, geral só daqui a 2h
        agora = dom.agora()
        inicio = agora + timedelta(hours=8)
        csrf = empresa.csrf("/empresa/diarias/nova")
        status, destino, _ = empresa.pedir("POST", "/empresa/diarias/nova", {
            "csrf": csrf, "funcao": "Garçom para evento", "categoria": "Garçom",
            "data": inicio.strftime("%Y-%m-%d"), "inicio": inicio.strftime("%H:%M"),
            "termino": (inicio + timedelta(hours=6)).strftime("%H:%M"),
            "valor": "150,00", "vagas": "1", "cidade": "Contagem", "local": "Eldorado",
            "descricao": "Evento fechado",
            "libera_prioritarios_em": dom.fmt_dt(agora - timedelta(hours=1))[:16],
            "libera_geral_em": dom.fmt_dt(agora + timedelta(hours=2))[:16]})
        self.assertEqual(status, 303)
        diaria_id = int(re.search(r"/empresa/diarias/(\d+)", destino).group(1))

        # Ana se cadastra com o telefone pendente → vincula e vê a diária
        ana = Cliente(self.porta)
        status, destino, _ = ana.pedir("POST", "/cadastro", {
            "tipo": "freelancer", "nome": "Ana Silva", "telefone": "31988880001",
            "cpf": "11144477735",
            "cidade": "Contagem", "senha": "senha123", "consentimento": "1"})
        self.assertEqual((status, destino), (303, "/freelancer"))
        _, _, html = ana.pedir("GET", "/diarias")
        self.assertIn("Garçom para evento", html)
        self.assertIn("EU VOU", html)

        # Bruno (público) ainda NÃO vê: janela é só de prioritários
        bruno = Cliente(self.porta)
        bruno.pedir("POST", "/cadastro", {
            "tipo": "freelancer", "nome": "Bruno Lima", "telefone": "31988880002",
            "cpf": "390.533.447-05",
            "cidade": "Contagem", "senha": "senha123", "consentimento": "1"})
        _, _, html = bruno.pedir("GET", "/diarias")
        self.assertNotIn("Garçom para evento", html)
        # e EU VOU direto pela URL é barrado no backend
        csrf_bruno = bruno.csrf("/perfil")
        status, _, html = bruno.pedir("POST", f"/diarias/{diaria_id}/eu-vou",
                                      {"csrf": csrf_bruno})
        self.assertEqual(status, 400)
        self.assertIn("prioritários", html)

        # Ana clica EU VOU
        csrf_ana = ana.csrf("/diarias")
        status, destino, _ = ana.pedir("POST", f"/diarias/{diaria_id}/eu-vou",
                                       {"csrf": csrf_ana})
        self.assertEqual(status, 303)
        _, _, html = ana.pedir("GET", "/minhas-diarias")
        self.assertIn("Aguardando confirmação", html)

        # empresa vê interessada com telefone e confirma — CPF nunca aparece
        _, _, html = empresa.pedir("GET", f"/empresa/diarias/{diaria_id}")
        self.assertIn("Ana Silva", html)
        self.assertIn("31988880001", html)
        self.assertNotIn("11144477735", html)
        self.assertNotIn("111.444.777-35", html)

        # perfil da Ana mostra o CPF dela só mascarado
        _, _, html = ana.pedir("GET", "/perfil")
        self.assertIn("111.***.***-35", html)
        self.assertNotIn("11144477735", html)

        # CPF inválido e CPF duplicado são barrados no cadastro via HTTP
        visitante = Cliente(self.porta)
        status, _, html = visitante.pedir("POST", "/cadastro", {
            "tipo": "freelancer", "nome": "Inválido", "telefone": "31977770009",
            "cpf": "111.111.111-11", "cidade": "Contagem",
            "senha": "senha123", "consentimento": "1"})
        self.assertEqual(status, 400)
        self.assertIn("CPF inválido", html)
        status, _, html = visitante.pedir("POST", "/cadastro", {
            "tipo": "empresa", "nome": "Clone LTDA", "telefone": "31977770010",
            "cpf": "111.444.777-35", "cidade": "Contagem",
            "senha": "senha123", "consentimento": "1"})
        self.assertEqual(status, 400)
        self.assertIn("Este CPF já está cadastrado", html)
        _, _, html = empresa.pedir("GET", f"/empresa/diarias/{diaria_id}")
        interesse_id = int(re.search(r'name="interesse_id" value="(\d+)"', html).group(1))
        csrf = empresa.csrf(f"/empresa/diarias/{diaria_id}")
        status, _, _ = empresa.pedir("POST", f"/empresa/diarias/{diaria_id}/confirmar",
                                     {"csrf": csrf, "interesse_id": str(interesse_id)})
        self.assertEqual(status, 303)

        # Ana recebe aviso de confirmação; empresa recebeu o de novo interesse
        _, _, html = ana.pedir("GET", "/notificacoes")
        self.assertIn("Você foi confirmado", html)
        _, _, html = empresa.pedir("GET", "/notificacoes")
        self.assertIn("Novo interesse", html)

        # proteção por perfil: freelancer não entra na área da empresa
        status, destino, _ = ana.pedir("GET", "/empresa")
        self.assertEqual(status, 303)

        # admin entra, vê usuários e bloqueia o Bruno
        admin = Cliente(self.porta)
        status, destino, _ = admin.pedir("POST", "/admin/login", {
            "usuario": "admin-teste", "senha": "senha-teste-admin"})
        self.assertEqual((status, destino), (303, "/admin"))
        _, _, html = admin.pedir("GET", "/admin")
        self.assertIn("Buffet Sabor", html)
        self.assertIn("Bruno Lima", html)
        # admin vê CPF só mascarado, nunca completo
        self.assertIn("529.***.***-25", html)
        self.assertIn("390.***.***-05", html)
        self.assertNotIn("52998224725", html)
        self.assertNotIn("39053344705", html)
        bruno_id = self.app.db.query(
            "SELECT id FROM usuarios WHERE telefone = '31988880002'")[0]["id"]
        csrf_admin = admin.csrf("/admin")
        status, _, _ = admin.pedir("POST", f"/admin/usuarios/{bruno_id}/bloquear",
                                   {"csrf": csrf_admin})
        self.assertEqual(status, 303)
        status, destino, _ = bruno.pedir("GET", "/diarias")
        self.assertEqual((status, destino), (303, "/login"))


if __name__ == "__main__":
    unittest.main()
