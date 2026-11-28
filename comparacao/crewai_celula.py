"""Célula de qualidade em CrewAI (F7.6): Revisor, QA e Segurança em paralelo, com consenso ponderado e escalonamento.

O mesmo componente da célula de Engenharia da versão hierárquica (agentes/lider_engenharia), reescrito no estilo do
CrewAI 1.x:

- **Flow** com estado tipado (`EstadoCelula`). Os três revisores escutam o mesmo início (`@listen(receber)`), e o
  consenso espera os três (`@router(and_(...))`);
- cada revisor é um **Crew** de um agente (role, goal, backstory) e uma **Task** com saída Pydantic;
- o consenso é o **mesmo** consenso ponderado da fábrica (grafo/consenso.py): portões objetivos, pesos e limiar;
- o escalonamento ("indeciso") usa `@human_feedback`, o recurso de humano no meio do fluxo do CrewAI.

Para a comparação ser justa, os prompts de sistema, as ferramentas e as conferências determinísticas (lint, testes no
sandbox, SAST, segredos, dependências) são os da fábrica, chamados pela ponte (scripts/ponte_celula.py), porque o
CrewAI roda num ambiente separado (.venv-crewai). O modelo é o mesmo Qwen 2.5 14B, pela API compatível com OpenAI do
Ollama, com o mesmo limite de saída.

Uso:  .venv-crewai/bin/python comparacao/crewai_celula.py [limpa|com_defeito]
Saída: relatorio/etapa2/fase7_crewai_<variante>.json
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Literal, Optional

from crewai import LLM, Agent, Crew, Process, Task
from crewai.flow import Flow, and_, human_feedback, listen, router, start
from crewai.tools import tool
from pydantic import BaseModel, Field

RAIZ = Path(__file__).resolve().parent.parent
PYTHON_FABRICA = str(RAIZ / ".venv" / "bin" / "python")
PONTE = str(RAIZ / "scripts" / "ponte_celula.py")
QUALIDADE = {"revisor": "revisar_diff", "qa": "executar_testes", "seguranca": "auditar_seguranca"}


# ------------------------------------------------------------------ esquemas de saída (os mesmos campos da fábrica)
class Achado(BaseModel):
    arquivo: str
    linha: Optional[int] = None
    severidade: Literal["bloqueante", "importante", "sugestao"]
    regra: str
    descricao: str
    correcao_sugerida: str


class ParecerRevisao(BaseModel):
    aprovado: bool = Field(description="true só se não houver achado bloqueante")
    resumo: str
    achados: list[Achado]
    criterios_sem_teste: list[str] = Field(default_factory=list)
    confianca: float = Field(description="Confiança no parecer, de 0 a 1")


class FalhaTeste(BaseModel):
    teste: str
    provavel_causa: Literal["defeito_no_codigo", "teste_incorreto", "ambiente"]
    descricao: str


class ParecerQA(BaseModel):
    aprovado: bool
    resumo: str
    criterios_cobertos: list[str]
    criterios_descobertos: list[str]
    testes_escritos: list[str]
    falhas: list[FalhaTeste]
    confianca: float


class AchadoSeguranca(BaseModel):
    tipo: Literal["dependencia", "codigo", "segredo", "configuracao"]
    severidade: Literal["critica", "alta", "media", "baixa"]
    arquivo: str
    descricao: str
    correcao: str


class ParecerSeguranca(BaseModel):
    aprovado: bool
    resumo: str
    achados: list[AchadoSeguranca]
    maior_cvss: float = 0.0
    confianca: float


ESQUEMAS = {"revisor": ParecerRevisao, "qa": ParecerQA, "seguranca": ParecerSeguranca}
TITULOS = {"revisor": "Revisor de Código", "qa": "QA / Testes", "seguranca": "Segurança"}


# ------------------------------------------------------------------ ponte para as ferramentas da fábrica
def ponte(tarefa: dict, *argumentos: str) -> str:
    feito = subprocess.run([PYTHON_FABRICA, PONTE, *argumentos], env={**os.environ, "FABRICA_TAREFA": json.dumps(tarefa, ensure_ascii=False)},
                           capture_output=True, text=True, timeout=900, cwd=RAIZ)
    return feito.stdout.strip() or f"erro da ferramenta: {feito.stderr[-800:]}"


def ferramentas(tarefa: dict) -> dict[str, list]:
    def chamar(nome: str, **kwargs) -> str:
        return ponte(tarefa, "ferramenta", nome, json.dumps({k: v for k, v in kwargs.items() if v not in (None, "")}, ensure_ascii=False))

    @tool("diff_da_branch")
    def diff_da_branch() -> str:
        """Mostra o que a branch de trabalho da demanda mudou em relação à main (estatística e patch)."""
        return chamar("diff_da_branch")

    @tool("listar_arquivos_workspace")
    def listar_arquivos_workspace(pasta: str = "") -> str:
        """Lista os arquivos do workspace da demanda (a branch de trabalho do Gerador)."""
        return chamar("listar_arquivos_workspace", pasta=pasta)

    @tool("ler_arquivo_workspace")
    def ler_arquivo_workspace(caminho: str) -> str:
        """Lê um arquivo do workspace da demanda (caminho relativo à raiz do repositório)."""
        return chamar("ler_arquivo_workspace", caminho=caminho)

    @tool("analisar_lint_workspace")
    def analisar_lint_workspace() -> str:
        """Roda o ruff (análise estática exigida pelo MAN-02) na pasta do projeto da demanda e lista os erros."""
        return chamar("analisar_lint_workspace")

    @tool("escrever_teste_qa")
    def escrever_teste_qa(nome_arquivo: str, conteudo: str) -> str:
        """Grava um arquivo de teste do QA (ex.: 'test_qa_vencimento.py') na pasta privada do QA, fora da branch."""
        return chamar("escrever_teste_qa", nome_arquivo=nome_arquivo, conteudo=conteudo)

    @tool("executar_testes_sandbox")
    def executar_testes_sandbox() -> str:
        """Executa a suíte de testes do serviço (e os testes do QA) no sandbox isolado e devolve passou/falhou."""
        return chamar("executar_testes_sandbox")

    @tool("analisar_sast_workspace")
    def analisar_sast_workspace() -> str:
        """Roda o bandit (análise estática de segurança) no código do serviço e lista os achados."""
        return chamar("analisar_sast_workspace")

    @tool("procurar_segredos_workspace")
    def procurar_segredos_workspace() -> str:
        """Procura chaves, tokens e senhas literais nas linhas acrescentadas pela branch da demanda."""
        return chamar("procurar_segredos_workspace")

    @tool("verificar_dependencias_workspace")
    def verificar_dependencias_workspace() -> str:
        """Confere as dependências declaradas no pyproject do serviço contra a base OSV (CVSS e regra do MAN-04)."""
        return chamar("verificar_dependencias_workspace")

    @tool("classificar_cvss")
    def classificar_cvss(pontuacao: float) -> str:
        """Classifica uma pontuação CVSS v3 (0 a 10) na faixa de severidade do MAN-04."""
        return chamar("classificar_cvss", pontuacao=pontuacao)

    @tool("buscar_manual_engenharia")
    def buscar_manual_engenharia(consulta_otimizada: str, documento: str = "") -> str:
        """Busca no Manual de Engenharia (normas MAN-01 a MAN-07). `documento` restringe a uma norma (ex.: MAN-04)."""
        return chamar("buscar_manual_engenharia", consulta_otimizada=consulta_otimizada, documento=documento)

    return {"revisor": [diff_da_branch, listar_arquivos_workspace, ler_arquivo_workspace, analisar_lint_workspace, buscar_manual_engenharia],
            "qa": [diff_da_branch, ler_arquivo_workspace, listar_arquivos_workspace, escrever_teste_qa, executar_testes_sandbox],
            "seguranca": [diff_da_branch, ler_arquivo_workspace, analisar_sast_workspace, procurar_segredos_workspace,
                          verificar_dependencias_workspace, classificar_cvss, buscar_manual_engenharia]}


def criar_llm() -> LLM:
    # o mesmo modelo e o mesmo limite de saída da fábrica (OLLAMA_NUM_PREDICT), pela API compatível com OpenAI do Ollama
    return LLM(model=f"openai/{os.getenv('OLLAMA_MODEL', 'qwen2.5:14b')}", base_url=os.getenv("OLLAMA_URL", "http://localhost:11434") + "/v1",
               api_key="ollama", temperature=0, max_tokens=int(os.getenv("OLLAMA_NUM_PREDICT", "4096")), timeout=600)


# ------------------------------------------------------------------ o fluxo
class EstadoCelula(BaseModel):
    tarefa: dict = Field(default_factory=dict)
    pareceres: dict = Field(default_factory=dict)
    consenso: dict = Field(default_factory=dict)
    tokens: dict = Field(default_factory=dict)
    tempos: dict = Field(default_factory=dict)
    escolha_humana: Optional[str] = None


class CelulaQualidade(Flow[EstadoCelula]):
    def _revisar(self, agente: str) -> dict:
        inicio = time.time()
        tarefa = {**self.state.tarefa, "skill": QUALIDADE[agente]}
        prompts = json.loads(ponte(tarefa, "prompts"))
        entradas = tarefa.get("entradas") or {}
        especialista = Agent(role=TITULOS[agente], goal=f"Emitir o parecer de {TITULOS[agente]} sobre a branch de trabalho da demanda.",
                             backstory=prompts[agente], tools=ferramentas(tarefa)[agente], llm=criar_llm(), max_iter=12, verbose=False,
                             allow_delegation=False)
        descricao = (f"Skill {QUALIDADE[agente]}. Demanda: {(entradas.get('demanda') or {}).get('texto', '')}\n\n"
                     f"DADOS DA TAREFA (JSON, contrato A2A):\n{json.dumps(tarefa, ensure_ascii=False, default=str)}")
        trabalho = Task(description=descricao, expected_output=f"Parecer de {TITULOS[agente]} no esquema pedido, usando só o que as ferramentas mostraram.",
                        agent=especialista, output_pydantic=ESQUEMAS[agente])
        equipe = Crew(agents=[especialista], tasks=[trabalho], process=Process.sequential, verbose=False)
        saida = equipe.kickoff()
        parecer = saida.pydantic.model_dump() if saida.pydantic else json.loads(saida.raw)
        # a mesma conferência determinística da fábrica (o pos_entrega de cada especialista), depois do parecer do modelo
        parecer = json.loads(ponte(tarefa, "conferir", agente, json.dumps(parecer, ensure_ascii=False)))
        parecer.setdefault("iteracao", entradas.get("iteracao"))
        uso = equipe.usage_metrics
        self.state.tokens[agente] = int(getattr(uso, "total_tokens", 0) or 0)
        self.state.tempos[agente] = {"inicio": round(inicio, 2), "fim": round(time.time(), 2)}
        self.state.pareceres[agente] = parecer
        return parecer

    @start()
    def receber(self) -> str:
        return self.state.tarefa.get("demanda_id", "")

    @listen(receber)
    def revisar(self) -> dict:
        return self._revisar("revisor")

    @listen(receber)
    def testar(self) -> dict:
        return self._revisar("qa")

    @listen(receber)
    def auditar(self) -> dict:
        return self._revisar("seguranca")

    @router(and_(revisar, testar, auditar))
    def consenso(self) -> str:
        iteracao = int((self.state.tarefa.get("entradas") or {}).get("iteracao") or 1)
        self.state.consenso = json.loads(ponte(self.state.tarefa, "consenso", json.dumps(self.state.pareceres, ensure_ascii=False), str(iteracao)))
        return self.state.consenso["decisao"]

    @listen("indeciso")
    @human_feedback(message="Consenso indeciso no portão de qualidade: aceitar, mais_uma_iteracao ou encerrar?",
                    emit=["aceitar", "mais_uma_iteracao", "encerrar"], llm=criar_llm())
    def escalar(self) -> dict:
        return self.state.consenso


def main() -> dict:
    variante = sys.argv[1] if len(sys.argv) > 1 else "com_defeito"
    entrada = json.loads((RAIZ / "relatorio" / "etapa2" / "fase7_celula_entradas.json").read_text(encoding="utf-8"))[variante]
    fluxo = CelulaQualidade()
    inicio = time.perf_counter()
    fluxo.kickoff(inputs={"tarefa": {"demanda_id": entrada["demanda_id"], "entradas": entrada["entradas"]}})
    duracao = round(time.perf_counter() - inicio, 1)
    estado = fluxo.state
    tempos = estado.tempos
    sobreposicao = None
    if len(tempos) == 3:
        inicios, fins = sorted(t["inicio"] for t in tempos.values()), sorted(t["fim"] for t in tempos.values())
        sobreposicao = inicios[-1] < fins[0]  # os três estiveram rodando ao mesmo tempo em algum momento
    saida = {"framework": "crewai", "variante": variante, "esperado": entrada["esperado"], "decisao": estado.consenso.get("decisao"),
             "placar": estado.consenso.get("placar"), "portoes": estado.consenso.get("portoes_objetivos"),
             "votos": {a: {"aprovado": p.get("aprovado"), "confianca": p.get("confianca")} for a, p in estado.pareceres.items()},
             "duracao_s": duracao, "tokens": sum(estado.tokens.values()), "tokens_por_agente": estado.tokens,
             "revisores_em_paralelo": sobreposicao}
    destino = RAIZ / "relatorio" / "etapa2" / f"fase7_crewai_{variante}.json"
    destino.write_text(json.dumps(saida, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(json.dumps(saida, ensure_ascii=False, indent=1, default=str))
    return saida


if __name__ == "__main__":
    main()
