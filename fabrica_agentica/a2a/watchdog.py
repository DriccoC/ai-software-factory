"""Watchdog em toda chamada a especialista (F7.3), com os padrões de robustez do cap. 7.

- **Watchdog Timeout Supervisor:** cada chamada roda com prazo, `max(60 s, 1,5 × p95 móvel)` das durações daquele
  agente. Os prazos começam pela calibração da F6.7 (relatorio/etapa2/fase6_calibracao.json) e se ajustam às
  execuções. Estourado o prazo, a tentativa é abandonada e conta como falha.
- **Nova Tentativa Adaptativa com Mutação de Prompt:** até 3 novas tentativas, com backoff exponencial. A instrução de
  cada nova tentativa muda conforme a falha anterior. Repetição pede concisão e nenhuma chamada repetida. Formato pede o
  esquema exato. Tempo pede só as chamadas indispensáveis. Falha transitória (rede, servidor) repete sem mutação, e
  falha permanente (configuração, permissão) não repete.
- **Contingência:** a última tentativa usa a configuração de contingência do modelo (`criar_llm(contingencia=True)`).
- **Circuit breaker por agente:** depois de 3 chamadas seguidas que falharam mesmo com as novas tentativas, o circuito
  do agente abre por 5 minutos. Nesse período, a chamada falha na hora, sem gastar tempo nem tokens. Depois, uma
  chamada de teste fecha o circuito ou o abre de novo.

Cada nova tentativa roda numa thread nova do especialista (`contexto_a2a(..., tentativa)`), então o que a tentativa
abandonada ainda escrever não se mistura à nova. O histórico das tentativas volta em `RespostaAgente.tentativas`. Se
todas falharem, quem decide é o supervisor, que escala para a pessoa (Estratégia de Escalada Adiada).

Limite conhecido: no transporte local, a tentativa abandonada não pode ser interrompida; ela termina sozinha no limite
de saída e no timeout do cliente do modelo (`OLLAMA_NUM_PREDICT`, `OLLAMA_TIMEOUT_S`). No A2A, o pedido HTTP é
encerrado, mas a run no Agent Server termina pelo mesmo limite.
"""

from __future__ import annotations

import contextvars
import json
import logging
import math
import os
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as PrazoEsgotado
from pathlib import Path
from typing import Any, Callable, Optional

from fabrica_agentica.agentes.base.contrato import RespostaAgente, TarefaA2A

log = logging.getLogger(__name__)

RAIZ = Path(__file__).resolve().parent.parent.parent
CALIBRACAO = RAIZ / "relatorio" / "etapa2" / "fase6_calibracao.json"
BASE_PRAZO_S = 60.0
PRAZO_SEM_DADOS_S = 600.0  # o timeout fixo da versão 1, enquanto não houver medida do agente
AMOSTRAS_MINIMAS = 5
JANELA = 50

MUTACOES = {
    "repeticao": ("ATENÇÃO, NOVA TENTATIVA: a tentativa anterior entrou em repetição e foi interrompida. Seja direto e "
                  "conciso: não repita frases nem listas, não chame a mesma ferramenta com os mesmos argumentos mais de "
                  "uma vez e entregue o artefato assim que tiver os dados."),
    "formato": ("ATENÇÃO, NOVA TENTATIVA: a tentativa anterior não produziu o artefato no esquema pedido. Entregue "
                "exatamente no esquema, com todos os campos obrigatórios e valores do tipo certo."),
    "tempo": ("ATENÇÃO, NOVA TENTATIVA: a tentativa anterior passou do tempo limite. Faça só as chamadas de ferramenta "
              "indispensáveis e entregue o artefato logo que tiver o necessário."),
}


def classificar_falha(erro: Optional[str]) -> str:
    """repeticao | formato | tempo | transitoria | permanente | desconhecida."""
    e = (erro or "").lower()
    if "repeat" in e or "repetiç" in e or "repetic" in e:
        return "repeticao"
    if "prazo do watchdog" in e or "timeout" in e or "timed out" in e:
        return "tempo"
    if any(t in e for t in ("lookuperror", "escritanaopermitida", "não permitida", "nao permitida", "valueerror: agente desconhecido")):
        return "permanente"
    if any(t in e for t in ("validation", "json", "sem artefato", "outputparser", "parse", "esquema")):
        return "formato"
    if any(t in e for t in ("connect", "connection", "httperror", "remoteprotocol", "503", "502", "500", "readerror")):
        return "transitoria"
    return "desconhecida"


def _percentil(valores: list[float], p: float) -> float:
    ordenados = sorted(valores)
    posicao = (len(ordenados) - 1) * p
    baixo, alto = math.floor(posicao), math.ceil(posicao)
    return ordenados[baixo] + (ordenados[alto] - ordenados[baixo]) * (posicao - baixo)


def prazos_calibrados(caminho: Path = CALIBRACAO) -> dict[str, float]:
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
        return {a: float(v["timeout_proposto_s"]) for a, v in dados["timeouts"]["por_agente"].items()}
    except (OSError, KeyError, ValueError, TypeError):
        return {}


class Watchdog:
    """Embrulha um transporte (local ou A2A) com a mesma interface: `enviar`, `retomar` e `nome`."""

    def __init__(self, transporte: Any, novas_tentativas: Optional[int] = None, backoff_s: Optional[float] = None,
                 limiar_circuito: int = 3, pausa_circuito_s: float = 300.0, prazos_iniciais: Optional[dict] = None,
                 prazo_minimo_s: float = BASE_PRAZO_S,
                 dormir: Callable[[float], None] = time.sleep, relogio: Callable[[], float] = time.monotonic) -> None:
        self.transporte = transporte
        self.nome = getattr(transporte, "nome", "local")
        self.novas_tentativas = int(os.getenv("FABRICA_WATCHDOG_TENTATIVAS", "3")) if novas_tentativas is None else novas_tentativas
        self.backoff_s = float(os.getenv("FABRICA_WATCHDOG_BACKOFF_S", "2")) if backoff_s is None else backoff_s
        self.limiar_circuito, self.pausa_circuito_s = limiar_circuito, pausa_circuito_s
        self.prazos_iniciais = prazos_calibrados() if prazos_iniciais is None else prazos_iniciais
        self.dormir, self.relogio = dormir, relogio
        self.prazo_minimo_s = prazo_minimo_s
        self._duracoes: dict[str, deque] = {}
        self._circuitos: dict[str, dict] = {}
        self._trava = threading.Lock()

    # ------------------------------------------------------------------ prazo (p95 móvel)
    def prazo(self, agente: str) -> float:
        from fabrica_agentica.a2a.transporte import COORDENADORES

        if agente in COORDENADORES:
            # os membros da célula já têm watchdog próprio: o prazo do coordenador é só a rede de segurança da célula inteira
            return float(os.getenv("FABRICA_WATCHDOG_PRAZO_COORDENADOR_S", "7200"))
        with self._trava:
            amostras = list(self._duracoes.get(agente, ()))
        if len(amostras) >= AMOSTRAS_MINIMAS:
            return max(self.prazo_minimo_s, 1.5 * _percentil(amostras, 0.95))
        return max(self.prazo_minimo_s, self.prazos_iniciais.get(agente, PRAZO_SEM_DADOS_S))

    def _registrar_duracao(self, agente: str, duracao: float) -> None:
        with self._trava:
            self._duracoes.setdefault(agente, deque(maxlen=JANELA)).append(duracao)

    # ------------------------------------------------------------------ circuit breaker
    def circuito(self, agente: str) -> dict:
        with self._trava:
            c = self._circuitos.setdefault(agente, {"estado": "fechado", "falhas_seguidas": 0, "aberto_ate": 0.0})
            if c["estado"] == "aberto" and self.relogio() >= c["aberto_ate"]:
                c["estado"] = "meio_aberto"  # a próxima chamada é o teste
            return dict(c)

    def _resultado_da_chamada(self, agente: str, sucesso: bool) -> None:
        with self._trava:
            c = self._circuitos.setdefault(agente, {"estado": "fechado", "falhas_seguidas": 0, "aberto_ate": 0.0})
            if sucesso:
                c.update(estado="fechado", falhas_seguidas=0)
                return
            c["falhas_seguidas"] += 1
            if c["estado"] == "meio_aberto" or c["falhas_seguidas"] >= self.limiar_circuito:
                c.update(estado="aberto", aberto_ate=self.relogio() + self.pausa_circuito_s)

    # ------------------------------------------------------------------ uma tentativa com prazo
    def _com_prazo(self, prazo: float, chamada: Callable[[], RespostaAgente], agente: str, context_id: str) -> RespostaAgente:
        contexto = contextvars.copy_context()  # o trace do especialista continua aninhado no do supervisor
        executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"watchdog-{agente}")
        futuro = executor.submit(contexto.run, chamada)
        try:
            return futuro.result(timeout=prazo)
        except PrazoEsgotado:
            return RespostaAgente(agente=agente, estado="failed", context_id=context_id, duracao_s=round(prazo, 1), transporte=self.nome,
                                  erro=f"TimeoutError: prazo do watchdog de {prazo:.0f} s esgotado; tentativa abandonada")
        finally:
            executor.shutdown(wait=False, cancel_futures=True)

    def _avisar(self, ao_evento: Optional[Callable], detalhe: str) -> None:
        if ao_evento:
            try:
                ao_evento({"no": "watchdog", "detalhe": detalhe})
            except Exception:  # o aviso nunca derruba a chamada
                pass

    # ------------------------------------------------------------------ interface do transporte
    def enviar(self, agente: str, instrucao: str, tarefa: TarefaA2A, callbacks: Optional[list] = None,
               ao_evento: Optional[Callable] = None) -> RespostaAgente:
        circuito = self.circuito(agente)
        if circuito["estado"] == "aberto":
            self._avisar(ao_evento, f"circuito aberto: {agente} falhou {circuito['falhas_seguidas']} vezes seguidas")
            return RespostaAgente(agente=agente, estado="failed", context_id="", transporte=self.nome,
                                  erro=f"CircuitoAberto: {agente} falhou em {circuito['falhas_seguidas']} chamadas seguidas; "
                                       f"novas chamadas suspensas por {self.pausa_circuito_s:.0f} s",
                                  tentativas=[{"tentativa": 0, "classe": "circuito_aberto"}])
        historico: list[dict] = []
        resposta: Optional[RespostaAgente] = None
        total = 1 + max(0, self.novas_tentativas)
        for n in range(1, total + 1):
            classe_anterior = historico[-1]["classe"] if historico else None
            texto = instrucao if n == 1 or classe_anterior not in MUTACOES else f"{MUTACOES[classe_anterior]}\n\n{instrucao}"
            contingencia = n == total and n > 1
            # a numeração continua a da tarefa: numa rodada pedida pela pessoa, as threads também são novas
            tentativa = tarefa.model_copy(update={"tentativa": tarefa.tentativa + n - 1, "contingencia": contingencia})
            prazo = self.prazo(agente)
            if n > 1:
                self._avisar(ao_evento, f"tentativa {n}/{total} depois de falha de {classe_anterior}"
                                        + (" (mutação do prompt)" if classe_anterior in MUTACOES else "")
                                        + (" (configuração de contingência)" if contingencia else ""))
            inicio = time.perf_counter()
            resposta = self._com_prazo(prazo, lambda: self.transporte.enviar(agente, texto, tentativa, callbacks=callbacks, ao_evento=ao_evento),
                                       agente, "")
            registro = {"tentativa": n, "prazo_s": round(prazo, 1), "duracao_s": round(time.perf_counter() - inicio, 1),
                        "estado": resposta.estado, "contingencia": contingencia, "mutacao": classe_anterior if n > 1 and classe_anterior in MUTACOES else None}
            if resposta.estado != "failed":
                if resposta.estado == "completed":
                    self._registrar_duracao(agente, resposta.duracao_s or registro["duracao_s"])
                self._resultado_da_chamada(agente, True)
                return resposta.model_copy(update={"tentativas": [*historico, registro]})
            registro.update(classe=classificar_falha(resposta.erro), erro=(resposta.erro or "")[:300])
            historico.append(registro)
            log.warning("watchdog: %s tentativa %s/%s falhou (%s): %s", agente, n, total, registro["classe"], registro["erro"])
            if registro["classe"] == "permanente" or n == total:
                break
            self.dormir(self.backoff_s * 2 ** (n - 1))
        self._resultado_da_chamada(agente, False)
        resumo = "; ".join(f"t{h['tentativa']} {h['classe']}" for h in historico)
        return resposta.model_copy(update={"tentativas": historico, "erro": f"{resposta.erro} [watchdog: {len(historico)} tentativa(s): {resumo}]"})

    def retomar(self, agente: str, resposta: Any, context_id: str, task_id: Optional[str] = None, callbacks: Optional[list] = None,
                ao_evento: Optional[Callable] = None) -> RespostaAgente:
        """A retomada de um input-required não se repete (a resposta da pessoa já foi consumida): só ganha prazo."""
        return self._com_prazo(self.prazo(agente), lambda: self.transporte.retomar(agente, resposta, context_id=context_id, task_id=task_id,
                                                                                    callbacks=callbacks, ao_evento=ao_evento), agente, context_id)

    def __getattr__(self, nome: str):  # cartao(), assistant_id() etc. do transporte embrulhado
        return getattr(self.transporte, nome)
