# ============================================================
# SERVIDOR DE PAGAMENTO — Colete Nash / Achadinhos & Ofertas (MisticPay Pix)
# ============================================================
# O QUE ELE FAZ:
#   - Mostra a sua LP (index.html) em http://localhost:8000
#   - Quando o cliente clica em "Comprar com Pix", cria a
#     cobrança na MisticPay e devolve o QR Code / copia e cola.
#   - Quando o cliente clica em "Já paguei", confere na
#     MisticPay se o Pix caiu de verdade.
#
# COMO LIGAR (3 passos):
#   1. Crie um arquivo chamado .env NESTA PASTA com:
#        MISTIC_CLIENT_ID=seu_client_id
#        MISTIC_CLIENT_SECRET=seu_client_secret
#      (As chaves estão no painel da MisticPay em API → Chaves
#      de Acesso. NUNCA mande as chaves no chat e NUNCA coloque
#      elas dentro do index.html — só no .env.)
#   2. Rode:  python servidor_pagamento.py
#   3. Abra no navegador:  http://localhost:8000
#
# PARA VENDER DE VERDADE (página pública):
#   A LP precisa estar no ar (Netlify, GitHub Pages etc.) E o
#   servidor precisa de um endereço público. Use um túnel
#   grátis, ex.: Cloudflare Tunnel ou ngrok, apontando para
#   a porta 8000, e coloque o endereço dele na variável
#   API_URL dentro do index.html.
#
# PREÇO: o valor cobrado está em PRECO_CENTAVOS abaixo
# (34699 = R$ 346,99). É o servidor que manda no preço, não
# a página — assim ninguém muda o valor pelo navegador.
# Se mudar o preço na página, mude aqui também.
# ============================================================

import base64
import json
import os
import urllib.request
import urllib.error
import uuid
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

# Preço do kit em centavos (R$ 99,99)
PRECO_CENTAVOS = 9999
DESCRICAO = "Colete Salva-Vidas Infantil Nash - Achadinhos & Ofertas"

# Endereço da API da MisticPay
URL_BASE = "https://api.finance.misticpay.com"

# Como o status da MisticPay vira o nosso status
STATUS = {
    "PAID": "paid",
    "PENDING": "pending",
    "EXPIRED": "expired",
    "CANCELLED": "cancelled",
}


def carregar_env():
    """Lê o arquivo .env desta pasta (CHAVE=valor, um por linha)."""
    caminho = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(caminho):
        return
    with open(caminho, encoding="utf-8") as f:
        for linha in f:
            linha = linha.strip()
            if not linha or linha.startswith("#") or "=" not in linha:
                continue
            chave, valor = linha.split("=", 1)
            os.environ.setdefault(chave.strip(), valor.strip().strip('"').strip("'"))


carregar_env()


def _headers():
    """Autorização Basic com Client ID + Client Secret."""
    client_id = os.environ.get("MISTIC_CLIENT_ID", "")
    client_secret = os.environ.get("MISTIC_CLIENT_SECRET", "")
    if not client_id or not client_secret:
        raise ValueError(
            "Falta MISTIC_CLIENT_ID ou MISTIC_CLIENT_SECRET no .env.")
    credenciais = base64.b64encode(
        f"{client_id}:{client_secret}".encode()).decode()
    return {
        "Authorization": f"Basic {credenciais}",
        "Content-Type": "application/json",
        "x-idempotency-key": str(uuid.uuid4()),
    }


def criar_cobranca():
    """Cria a cobrança Pix na MisticPay e devolve o copia e cola."""
    corpo = json.dumps({
        "amountCents": PRECO_CENTAVOS,
        "description": DESCRICAO,
        "expiresInSeconds": 3600,  # 1 hora para pagar
    }).encode()
    req = urllib.request.Request(
        f"{URL_BASE}/v1/public/charges", data=corpo,
        headers=_headers(), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            dados = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        detalhe = e.read().decode(errors="replace")
        raise RuntimeError(f"MisticPay devolveu erro {e.code}: {detalhe}")
    return {
        "pagamento_id": str(dados["id"]),
        "status": STATUS.get(dados.get("status"), "pending"),
        "copia_e_cola": dados.get("qr_code", ""),
        "expira_em": dados.get("expires_at"),
    }


def consultar_pagamento(pagamento_id):
    """Pergunta na MisticPay se o Pix já caiu."""
    req = urllib.request.Request(
        f"{URL_BASE}/v1/public/charges/{pagamento_id}",
        headers=_headers(), method="GET")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            dados = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        detalhe = e.read().decode(errors="replace")
        raise RuntimeError(f"MisticPay devolveu erro {e.code}: {detalhe}")
    return {
        "pagamento_id": str(dados["id"]),
        "status": STATUS.get(dados.get("status"), "pending"),
        "valor_centavos": int(dados.get("amount_cents", 0)),
    }


class Handler(SimpleHTTPRequestHandler):
    """Serve a LP e os dois caminhos da API (/api/...)."""

    def log_message(self, *args):
        pass  # não enche a tela de log

    def _json(self, codigo, obj):
        corpo = json.dumps(obj).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(corpo)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_POST(self):
        if self.path != "/api/criar-pagamento":
            return self._json(404, {"erro": "caminho não existe"})
        try:
            resultado = criar_cobranca()
        except ValueError as e:
            return self._json(500, {"erro": str(e)})
        except RuntimeError as e:
            return self._json(502, {"erro": str(e)})
        return self._json(200, resultado)

    def do_GET(self):
        if self.path.startswith("/api/consultar"):
            if "pagamento_id=" not in self.path:
                return self._json(400, {"erro": "falta pagamento_id"})
            pagamento_id = self.path.split("pagamento_id=")[-1].split("&")[0]
            try:
                resultado = consultar_pagamento(pagamento_id)
            except ValueError as e:
                return self._json(500, {"erro": str(e)})
            except RuntimeError as e:
                return self._json(502, {"erro": str(e)})
            return self._json(200, resultado)
        # Qualquer outro caminho: serve os arquivos da pasta (a LP).
        return super().do_GET()


if __name__ == "__main__":
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    servidor = ThreadingHTTPServer(("0.0.0.0", 8000), Handler)
    print("Servidor no ar em http://localhost:8000")
    print("Aperte Ctrl+C para parar.")
    servidor.serve_forever()
