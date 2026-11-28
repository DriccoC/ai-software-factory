"""Entrada comum da comparação de frameworks (F7.6): o mesmo commit para as duas implementações da célula de qualidade.

Implementa a demanda "registrar a data de vencimento na cobrança e recusar o pagamento depois do vencimento" no
PagaFacil (clone do espelho do sandbox), numa branch de trabalho, como o Gerador faria. São duas variantes:

- **limpa:** a mudança correta, com 3 testes. O esperado é aprovar.
- **com_defeito:** a mesma mudança com um import não usado (lint F401, MAN-02) e o vencimento comparado com `>=`,
  o que recusa o pagamento no próprio dia. O teste que paga no dia do vencimento falha. O esperado é ajustar.

Saída: relatorio/etapa2/fase7_celula_entradas.json, com uma tarefa A2A por variante (a mesma para LangGraph e CrewAI).
Uso:  .venv/bin/python scripts/preparar_celula_qualidade.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from fabrica_agentica.ferramentas import repositorio as repo  # noqa: E402

MODELOS_IMPORTS_ANTES = "from datetime import UTC, datetime\n"
CAMPO_ENTRADA = '    pagador_id: str = Field(min_length=1, description="Identificador interno do pagador (nunca o CPF em texto aberto)")\n'
CAMPO_PAGAMENTO = "    pago_em: datetime | None = None\n"
PAGAR_ANTES = '''    def pagar(self) -> None:
        if self.status is not StatusPagamento.PENDENTE:
            raise ValueError(f"Pagamento {self.id} está {self.status.value} e não pode ser pago.")
'''

TESTES = '''

def test_registra_o_vencimento(cliente: TestClient) -> None:
    criado = cliente.post("/pagamentos", json=fabrica_pagamento(vencimento="2099-12-31")).json()
    assert criado["vencimento"] == "2099-12-31"


def test_recusa_pagamento_depois_do_vencimento(cliente: TestClient) -> None:
    criado = cliente.post("/pagamentos", json=fabrica_pagamento(vencimento="2000-01-01")).json()
    resposta = cliente.post(f"/pagamentos/{criado['id']}/pagar")
    assert resposta.status_code == 409 and "vencid" in resposta.json()["detail"]


def test_aceita_pagamento_no_dia_do_vencimento(cliente: TestClient) -> None:
    hoje = datetime.now(UTC).date().isoformat()
    criado = cliente.post("/pagamentos", json=fabrica_pagamento(vencimento=hoje)).json()
    assert cliente.post(f"/pagamentos/{criado['id']}/pagar").json()["status"] == "pago"
'''


def aplicar(ws: Path, defeito: bool) -> list[str]:
    modelos = ws / "pagafacil" / "app" / "modelos.py"
    texto = modelos.read_text(encoding="utf-8")
    imports = "from datetime import UTC, date, datetime\n" + ("import time\n" if defeito else "")
    texto = texto.replace(MODELOS_IMPORTS_ANTES, imports, 1)
    texto = texto.replace(CAMPO_ENTRADA, CAMPO_ENTRADA + '    vencimento: date | None = Field(default=None, description="Data de vencimento; depois dela o pagamento é recusado")\n', 1)
    texto = texto.replace(CAMPO_PAGAMENTO, CAMPO_PAGAMENTO + "    vencimento: date | None = None\n", 1)
    comparacao = ">=" if defeito else ">"
    texto = texto.replace(PAGAR_ANTES, PAGAR_ANTES + f'''        if self.vencimento is not None and datetime.now(UTC).date() {comparacao} self.vencimento:
            raise ValueError(f"Pagamento {{self.id}} vencido em {{self.vencimento.isoformat()}} não pode ser pago.")
''', 1)
    modelos.write_text(texto, encoding="utf-8")
    testes = ws / "pagafacil" / "tests" / "test_pagamentos.py"
    t = testes.read_text(encoding="utf-8")
    t = t.replace("from collections.abc import Iterator\n", "from collections.abc import Iterator\nfrom datetime import UTC, datetime\n", 1)
    testes.write_text(t + TESTES, encoding="utf-8")
    return ["pagafacil/app/modelos.py", "pagafacil/tests/test_pagamentos.py"]


def main() -> dict:
    demanda = {"texto": "No PagaFacil, quero registrar a data de vencimento na cobrança e recusar o pagamento depois do vencimento.", "projeto": "PagaFacil"}
    especificacao = {"projeto": "PagaFacil", "plano": {"epico": "Vencimento de cobranças", "historias": [
        {"titulo": "Como pagador, quero que a cobrança tenha data de vencimento", "pontos": 2,
         "criterios_aceite": ["Dado uma cobrança criada com vencimento, quando consulto a cobrança, então vejo a data de vencimento"]},
        {"titulo": "Como financeiro, quero recusar pagamentos depois do vencimento", "pontos": 3,
         "criterios_aceite": ["Dado uma cobrança vencida, quando tento pagar, então o pagamento é recusado com 409",
                              "Dado uma cobrança que vence hoje, quando pago, então o pagamento é aceito"]}]}}
    arquitetura = {"titulo": "Vencimento no modelo de pagamento", "decisao": "Campo opcional vencimento (date) em PagamentoEntrada e Pagamento; "
                   "a regra fica em Pagamento.pagar(), que levanta ValueError (vira 409 na API).",
                   "arquivos": ["pagafacil/app/modelos.py", "pagafacil/tests/test_pagamentos.py"]}
    saida = {}
    for variante in ("limpa", "com_defeito"):
        demanda_id = f"f76-{variante}"
        branch = f"demanda/{demanda_id}"
        ws = repo.preparar_workspace(demanda_id, branch)
        arquivos = aplicar(ws, defeito=variante == "com_defeito")
        commit = repo.commitar(ws, f"feat(pagafacil): vencimento da cobrança ({variante})") or repo._git("rev-parse", "--short", "HEAD", cwd=ws).strip()
        codigo = {"branch": branch, "commit": commit, "arquivos_alterados": arquivos, "resumo": "Vencimento opcional na cobrança e recusa depois dele.",
                  "testes_adicionados": ["test_registra_o_vencimento", "test_recusa_pagamento_depois_do_vencimento", "test_aceita_pagamento_no_dia_do_vencimento"]}
        saida[variante] = {"demanda_id": demanda_id, "esperado": "aprovar" if variante == "limpa" else "ajustar",
                           "entradas": {"demanda": demanda, "especificacao": especificacao, "arquitetura": arquitetura,
                                        "aprovacoes": [{"tipo": "plano", "decisao": "aprovar", "responsavel": "comparação F7.6"}],
                                        "codigo": codigo, "iteracao": 1}}
    destino = RAIZ / "relatorio" / "etapa2" / "fase7_celula_entradas.json"
    destino.write_text(json.dumps(saida, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({v: {"commit": d["entradas"]["codigo"]["commit"], "workspace": str(repo.caminho_workspace(d["demanda_id"]))} for v, d in saida.items()}, indent=1))
    return saida


if __name__ == "__main__":
    main()
