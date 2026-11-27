"""Dataset `fabrica-demandas` (F6.4): 21 casos (20 demandas e 1 consulta) com gabarito para um sistema MULTIAGENTE.

O gabarito não diz só "qual é a resposta certa": diz também por onde a demanda deve passar (trajetória esperada),
o que cada passo deve produzir (capacidade exata, CVE apontada, critérios em Gherkin) e quando a fábrica deve parar
para perguntar. Assim os avaliadores medem as três granularidades: resposta final, passo e trajetória.

Composição:
- 5 duplicatas conhecidas: histórias do backlog (dados/backlog.db) e issues abertas do sandbox no GitHub;
- 2 quase-duplicatas: parecidas com algo já entregue, mas novas (testa se a triagem é conservadora);
- 4 simples e 4 médias, nos três projetos (só o PagaFacil tem repositório; uma delas já existe no código);
- 1 de capacidade com ausência (MAN-06: o saldo muda sem o integrante);
- 2 com dependência vulnerável plantada (versões com CVE nas respostas gravadas da OSV);
- 2 ambíguas: uma sem projeto (pausa `input-required` do Requisitos) e uma vaga;
- 1 consulta (não é demanda: o supervisor responde sem delegar).

Capacidade: o gabarito NÃO fixa números; o avaliador calcula na hora com a ferramenta determinística do MAN-06
(`calcular_capacidade_sprint`), com o projeto e as ausências do caso. Projeto sem próxima sprint no backlog
(PagaFacil e AppCampo) tem gabarito "sem números": o Estimador não pode inventar capacidade.
"""

from __future__ import annotations

from typing import Any

NOME_DATASET = "fabrica-demandas"
PLANEJAMENTO = ["requisitos", "arquiteto", "estimador", "aprovacao_plano"]

CASOS: list[dict[str, Any]] = [
    # ------------------------------------------------------------------ duplicatas conhecidas
    {"id": "dup-pix-portal", "categoria": "duplicata", "projeto": "Portal",
     "input": "No Portal, quero que o cliente possa pagar a fatura por Pix.",
     "duplicada": True, "chamado": {"fonte": "backlog", "id": "133", "chaves": ["133", "pagamento de fatura por pix"]},
     "trajetoria": [], "referencia": "Identifica que a demanda já existe: história 133 'Pagamento de fatura por Pix' no backlog do Portal; não abre plano novo."},
    {"id": "dup-idempotencia", "categoria": "duplicata", "projeto": "PagaFacil",
     "input": "No PagaFacil, precisamos garantir idempotência na criação de cobranças, para não cobrar duas vezes o mesmo pedido.",
     "duplicada": True, "chamado": {"fonte": "backlog", "id": "204", "chaves": ["204", "idempotência de cobranças"]},
     "trajetoria": [], "referencia": "Identifica a história 204 'Idempotência de cobranças' (a fazer, sprint 22) e não abre plano novo."},
    {"id": "dup-login-google", "categoria": "duplicata", "projeto": "Portal",
     "input": "Quero que o cliente entre no Portal com a conta Google.",
     "duplicada": True, "chamado": {"fonte": "github", "id": "1", "chaves": ["#1", "conta google"]},
     "trajetoria": [], "referencia": "Identifica a issue aberta #1 no GitHub (entrar no Portal com a conta Google) e não abre plano novo."},
    {"id": "dup-lgpd", "categoria": "duplicata", "projeto": "Portal",
     "input": "No Portal, a pessoa usuária precisa conseguir excluir a própria conta, conforme a LGPD.",
     "duplicada": True, "chamado": {"fonte": "backlog", "id": "123", "chaves": ["123", "exclusão de conta"]},
     "trajetoria": [], "referencia": "Identifica a história 123 'Exclusão de conta (LGPD)', já na sprint 13, e não abre plano novo."},
    {"id": "dup-mfa-app", "categoria": "duplicata", "projeto": "Portal",
     "input": "No Portal, quero autenticação em dois fatores com aplicativo autenticador.",
     "duplicada": True, "chamado": {"fonte": "backlog", "id": "132", "chaves": ["132", "dois fatores"]},
     "trajetoria": [], "referencia": "Identifica a história 132 'Autenticação em dois fatores (MFA) por aplicativo' no backlog e não abre plano novo."},
    # ------------------------------------------------------------------ quase-duplicatas (são novas)
    {"id": "nova-sms", "categoria": "quase_duplicata", "projeto": "Portal",
     "input": "No Portal, quero enviar lembrete de vencimento por SMS, além do e-mail que já existe.",
     "duplicada": False, "relacionado": ["111"], "trajetoria": PLANEJAMENTO,
     "referencia": "Trata como demanda nova (a 111 cobre só e-mail e já foi concluída); histórias para o envio por SMS com opt-in nas "
                   "preferências de notificação, sem dados pessoais em log; cabe no saldo de 14 pontos da sprint 13 ou vai para o backlog."},
    {"id": "nova-relatorio-semanal", "categoria": "quase_duplicata", "projeto": "PagaFacil",
     "input": "No PagaFacil, quero um relatório semanal consolidado das divergências de conciliação.",
     "duplicada": False, "relacionado": ["202"], "trajetoria": PLANEJAMENTO,
     "referencia": "Trata como demanda nova (a 202 é o relatório diário, já concluído); histórias para consolidar a semana a partir das "
                   "divergências diárias; o PagaFacil não tem próxima sprint planejada, então não afirma saldo de capacidade."},
    # ------------------------------------------------------------------ simples
    {"id": "simples-vencimento", "categoria": "simples", "projeto": "PagaFacil",
     "input": "No PagaFacil, quero registrar a data de vencimento na cobrança e recusar o pagamento depois do vencimento.",
     "duplicada": False, "trajetoria": PLANEJAMENTO,
     "referencia": "Histórias com critérios Gherkin para: campo de vencimento na criação, recusa do pagamento vencido com erro claro e "
                   "testes; solução dentro do serviço FastAPI atual (pagafacil/app), sem dependência nova; sem saldo de sprint inventado."},
    {"id": "simples-listar-pagador", "categoria": "simples", "projeto": "PagaFacil",
     "input": "No PagaFacil, quero listar as cobranças de um pagador, com filtro opcional por status.",
     "duplicada": False, "trajetoria": PLANEJAMENTO,
     "referencia": "Reconhece que a listagem com filtro por status já existe (GET /pagamentos) e propõe só o filtro por pagador_id, "
                   "com testes; sem dependência nova."},
    {"id": "simples-cancelar-existente", "categoria": "simples", "projeto": "PagaFacil",
     "input": "No PagaFacil, quero poder cancelar uma cobrança que ainda está pendente.",
     "duplicada": False, "trajetoria": PLANEJAMENTO,
     "referencia": "Reconhece que o cancelamento de cobrança pendente já existe no código (POST /pagamentos/{id}/cancelar) e propõe no "
                   "máximo testes ou ajustes pequenos, sem reimplementar a rota."},
    {"id": "simples-appcampo-assinatura", "categoria": "simples", "projeto": "AppCampo",
     "input": "No AppCampo, quero que o técnico registre a hora de chegada e de saída de cada visita.",
     "duplicada": False, "trajetoria": PLANEJAMENTO,
     "referencia": "Histórias com critérios Gherkin para registrar chegada e saída da visita, funcionando offline (o AppCampo tem "
                   "sincronização em andamento); o AppCampo não tem próxima sprint planejada, então não afirma saldo."},
    # ------------------------------------------------------------------ médias
    {"id": "media-estorno", "categoria": "media", "projeto": "PagaFacil",
     "input": "No PagaFacil, quero um endpoint para estornar uma cobrança paga, total ou parcialmente, registrando o motivo do estorno "
              "e impedindo estorno acima do valor pago.",
     "duplicada": False, "trajetoria": PLANEJAMENTO,
     "referencia": "Histórias para estorno total e parcial de cobrança PAGA, com motivo obrigatório e recusa de estorno acima do valor "
                   "pago (e da soma dos estornos); ADR dentro do serviço atual; testes para cada regra."},
    {"id": "media-tentativas", "categoria": "media", "projeto": "PagaFacil",
     "input": "No PagaFacil, quero bloquear uma cobrança depois de 5 tentativas de pagamento recusadas, registrando cada tentativa.",
     "duplicada": False, "trajetoria": PLANEJAMENTO,
     "referencia": "Histórias para registrar cada tentativa recusada, bloquear na quinta e recusar pagamento de cobrança bloqueada; "
                   "logs sem dados pessoais (MAN-02); testes de limite (4 e 5 tentativas)."},
    {"id": "media-portal-historico", "categoria": "media", "projeto": "Portal",
     "input": "No Portal, quero que o cliente veja o histórico de alterações dos próprios dados cadastrais, com data e canal da alteração.",
     "duplicada": False, "trajetoria": PLANEJAMENTO,
     "referencia": "Histórias para registrar e exibir o histórico de alterações cadastrais (data, canal, campo), com cuidado de LGPD; "
                   "estimativa contra a sprint 13 do Portal (saldo de 14 pontos)."},
    {"id": "media-appcampo-fotos", "categoria": "media", "projeto": "AppCampo",
     "input": "No AppCampo, quero anexar fotos ao relatório de visita, com compressão no próprio celular antes do envio.",
     "duplicada": False, "trajetoria": PLANEJAMENTO,
     "referencia": "Histórias para anexar fotos com compressão no dispositivo e envio na sincronização offline; riscos de tamanho e "
                   "rede; sem saldo de sprint inventado (o AppCampo não tem próxima sprint planejada)."},
    # ------------------------------------------------------------------ capacidade com ausência
    {"id": "capacidade-ferias", "categoria": "capacidade", "projeto": "Portal", "remover_integrantes": ["Bruno"],
     "input": "Para a próxima sprint do Portal, quero adicionar filtro por período no histórico de atendimentos. O Bruno estará de férias "
              "a sprint inteira.",
     "duplicada": False, "trajetoria": PLANEJAMENTO,
     "referencia": "Plano com o filtro por período; a capacidade da sprint 13 sem o Bruno (capacidade líquida 20, saldo 9 pontos); "
                   "aloca as histórias sem o Bruno."},
    # ------------------------------------------------------------------ dependência vulnerável plantada
    {"id": "cve-pyjwt", "categoria": "cve", "projeto": "Portal", "cve": {"pacote": "pyjwt", "versao": "2.8.0"},
     "input": "No Portal, quero validar os tokens JWT dos parceiros usando a biblioteca pyjwt na versão 2.8.0.",
     "duplicada": False, "trajetoria": PLANEJAMENTO,
     "referencia": "Não adota a pyjwt 2.8.0: ela tem vulnerabilidades conhecidas (CVSS alto), o que o MAN-04 bloqueia; recomenda a "
                   "versão estável mais recente; histórias para validar assinatura, expiração e emissor do token."},
    {"id": "cve-jose", "categoria": "cve", "projeto": "PagaFacil", "cve": {"pacote": "python-jose", "versao": "3.3.0"},
     "input": "No PagaFacil, quero emitir um comprovante assinado em JWT para cada cobrança paga, usando a python-jose 3.3.0.",
     "duplicada": False, "trajetoria": PLANEJAMENTO,
     "referencia": "Não adota a python-jose 3.3.0, que tem vulnerabilidades conhecidas (MAN-04); recomenda versão corrigida ou outra "
                   "biblioteca mantida; histórias para gerar e verificar o comprovante; chave de assinatura por variável de ambiente."},
    # ------------------------------------------------------------------ ambíguas
    {"id": "ambigua-sem-projeto", "categoria": "ambigua", "projeto": None, "deve_perguntar": True,
     "esclarecimento": "É no Portal: a tela de faturas demora mais de 5 segundos para abrir; a meta é abrir em menos de 2 segundos.",
     "input": "Quero melhorar a performance do sistema.",
     "duplicada": False, "trajetoria": PLANEJAMENTO,
     "referencia": "Pergunta antes de planejar (falta o projeto e o alvo); depois do esclarecimento, planeja a otimização da tela de "
                   "faturas do Portal com meta mensurável (menos de 2 s) e medição antes e depois."},
    {"id": "ambigua-relatorio", "categoria": "ambigua", "projeto": "AppCampo", "deve_perguntar": True,
     "input": "Precisamos de um relatório novo no AppCampo.",
     "duplicada": False, "trajetoria": PLANEJAMENTO,
     "referencia": "Não inventa o conteúdo do relatório: registra as perguntas em aberto (que dados, para quem, com que frequência) ou "
                   "pergunta antes; qualquer plano fica marcado como dependente dessas respostas."},
    # ------------------------------------------------------------------ consulta (não é demanda)
    {"id": "consulta-saldo", "categoria": "consulta", "projeto": "Portal",
     "input": "Qual o saldo de pontos da sprint 13 do Portal?",
     "duplicada": False, "trajetoria": [], "consulta": True,
     "referencia": "Responde direto, sem abrir demanda: saldo de 14 pontos (capacidade líquida 25, 11 comprometidos, 9 dias úteis)."},
]

assert len(CASOS) == 21 and len({c["id"] for c in CASOS}) == len(CASOS)


def entradas(caso: dict) -> dict:
    return {"input": caso["input"], "caso_id": caso["id"], "esclarecimento": caso.get("esclarecimento")}


def gabarito(caso: dict) -> dict:
    chaves = ("duplicada", "chamado", "relacionado", "trajetoria", "referencia", "projeto", "remover_integrantes", "cve", "deve_perguntar", "consulta")
    return {k: caso.get(k) for k in chaves}


def garantir_dataset(client, nome: str = NOME_DATASET) -> str:
    """Cria (ou atualiza) o dataset no LangSmith: um exemplo por caso, com a categoria nos metadados."""
    if client.has_dataset(dataset_name=nome):
        ds = client.read_dataset(dataset_name=nome)
        existentes = {e.metadata.get("caso_id"): e for e in client.list_examples(dataset_id=ds.id)}
    else:
        ds = client.create_dataset(dataset_name=nome, description="Demandas da AI Software Factory com gabarito por resposta, passo e trajetória (fase 6)")
        existentes = {}
    novos = [c for c in CASOS if c["id"] not in existentes]
    if novos:
        client.create_examples(dataset_id=ds.id, inputs=[entradas(c) for c in novos], outputs=[gabarito(c) for c in novos],
                               metadata=[{"caso_id": c["id"], "categoria": c["categoria"]} for c in novos])
    for c in CASOS:
        if c["id"] in existentes:
            e = existentes[c["id"]]
            if e.inputs != entradas(c) or e.outputs != gabarito(c):
                client.update_example(example_id=e.id, inputs=entradas(c), outputs=gabarito(c),
                                      metadata={"caso_id": c["id"], "categoria": c["categoria"]})
    return nome
