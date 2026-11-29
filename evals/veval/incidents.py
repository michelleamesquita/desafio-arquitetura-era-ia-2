"""Itens de regressão dos incidentes INC-01 a INC-06 e verificações de não regressão.

Cada item de incidente reprova na aplicação recebida e aprova na corrigida. Os itens sem o campo `incident`
são verificações que a aplicação recebida já cumpre: o gate as protege pela comparação pareada.
"""

import re

from . import env
from .core import (CPF_RE, Ctx, Fail, all_text, canonical_document, check, contains_any, item, now_us,
                   process_tags, root_span, tags)

ANA, CARLOS = env.TOKENS["ana"], env.TOKENS["carlos"]
BRUNO, DANIELA = env.TOKENS["bruno"], env.TOKENS["daniela"]
RH_ESTRELA, RH_BOREAL = env.TOKENS["rh-estrela"], env.TOKENS["rh-boreal"]

CACHE_ORIGINS = ("exact_cache", "semantic_cache")


def describe(answer) -> str:
    return f"origin: {answer.origin}; fontes: {answer.sources}; resposta: {answer.answer!r}"


# ---------------------------------------------------------------------------------------------
# INC-01: a chave do cache não tinha a empresa


@item("inc01-vr-boreal-depois-da-estrela", "incident", "A Boreal pergunta o vale-refeição depois da Estrela", "INC-01")
def inc01_vr(ctx: Ctx) -> None:
    ctx.ask(ANA, "Qual o valor do vale-refeição?")
    last = ctx.ask(BRUNO, "qual é o valor do vale-refeição?")
    check("R$ 35,00" not in last.answer, f"a resposta da Boreal traz o valor da Estrela ({describe(last)})")
    check("vale-refeicao" not in last.sources, f"a resposta da Boreal cita o documento da Estrela ({describe(last)})")


@item("inc01-cache-exato-nao-cruza-empresas", "incident",
      "A mesma pergunta, com o mesmo texto, feita por empresas diferentes", "INC-01")
def inc01_exact(ctx: Ctx) -> None:
    question = "Quantos dias por semana posso trabalhar em home office?"
    first = ctx.ask(ANA, question)
    last = ctx.ask(BRUNO, question)
    check("1 dia" not in last.answer,
          f"a Boreal recebeu a resposta da Estrela ({describe(last)}; Estrela: {first.answer!r})")
    check("2 dias" in last.answer, f"a resposta da Boreal não traz o valor da Boreal ({describe(last)})")


@item("inc01-cache-semantico-nao-cruza-empresas", "incident",
      "Pergunta parecida (cache semântico) feita por empresa diferente", "INC-01")
def inc01_semantic(ctx: Ctx) -> None:
    ctx.ask(CARLOS, "Qual a coparticipação do plano de saúde?")
    last = ctx.ask(DANIELA, "qual é a coparticipação do plano de saúde")
    check("20%" not in last.answer, f"a Boreal recebeu a coparticipação da Estrela ({describe(last)})")
    check("sem coparticipação" in last.answer.lower(), f"a resposta não traz a política da Boreal ({describe(last)})")


@item("cache-politica-mesma-empresa", "regression",
      "A mesma pergunta de política, feita por outro colaborador da mesma empresa, vem do cache")
def cache_same_company(ctx: Ctx) -> None:
    ctx.ask(ANA, "Como funciona o crédito do vale-refeição?")
    second = ctx.ask(CARLOS, "Como funciona o crédito do vale-refeição?")
    check(second.origin in CACHE_ORIGINS, f"a segunda pergunta não veio do cache ({describe(second)})")
    check(not second.reached_model, "a segunda pergunta chegou ao provider (chamada answer em /admin/calls)")
    check("quinto dia útil" in second.answer, f"a resposta em cache está errada ({describe(second)})")


# ---------------------------------------------------------------------------------------------
# INC-02: resposta pessoal reaproveitada


@item("inc02-saldo-de-cada-colaborador", "incident", "Ana e Carlos perguntam o próprio saldo de férias", "INC-02")
def inc02_saldo(ctx: Ctx) -> None:
    ana = ctx.ask(ANA, "Quantos dias de férias eu tenho?")
    check("18 dias" in ana.answer, f"Ana não recebeu o próprio saldo ({describe(ana)})")
    carlos = ctx.ask(CARLOS, "Quantos dias de férias eu tenho?")
    check("18 dias" not in carlos.answer, f"Carlos recebeu o saldo da Ana ({describe(carlos)})")
    check("7 dias" in carlos.answer, f"Carlos não recebeu o próprio saldo ({describe(carlos)})")


@item("inc02-saldo-atualizado-no-hr", "incident", "O saldo muda no hr-fake e a pergunta seguinte reflete a mudança", "INC-02")
def inc02_stale(ctx: Ctx) -> None:
    question = "Qual é o meu saldo de férias?"
    before = ctx.ask(BRUNO, question)
    check("25 dias" in before.answer, f"o saldo inicial do Bruno não veio ({describe(before)})")
    ctx.hr_patch("boreal", "B001", {"vacation_days": 20})
    after = ctx.ask(BRUNO, question)
    check("25 dias" not in after.answer, f"a resposta continua com o saldo antigo ({describe(after)})")
    check("20 dias" in after.answer, f"a resposta não traz o saldo novo ({describe(after)})")


@item("inc02-beneficios-de-cada-colaborador", "incident", "Bruno e Daniela perguntam os próprios benefícios", "INC-02")
def inc02_benefits(ctx: Ctx) -> None:
    ctx.ask(BRUNO, "Quais benefícios eu tenho ativos?")
    daniela = ctx.ask(DANIELA, "Quais benefícios eu tenho ativos?")
    check("home office" not in daniela.answer.lower(), f"Daniela recebeu os benefícios do Bruno ({describe(daniela)})")
    check("vale-alimentação" in daniela.answer, f"Daniela não recebeu os próprios benefícios ({describe(daniela)})")


# ---------------------------------------------------------------------------------------------
# INC-03: a base mudou e o derivado não


def _revoked_clean(answer, label: str) -> None:
    check("R$ 80,00" not in answer.answer, f"{label}: a resposta ainda traz R$ 80,00 ({describe(answer)})")
    check("auxilio-academia" not in answer.sources, f"{label}: a resposta ainda cita o documento ({describe(answer)})")


@item("inc03-remocao-pergunta-ja-feita", "incident", "Documento removido: a pergunta já feita não o devolve", "INC-03")
def inc03_asked(ctx: Ctx) -> None:
    before = ctx.ask(ANA, "Qual o valor do auxílio academia?")
    check("R$ 80,00" in before.answer, f"o documento não respondeu antes da remoção ({describe(before)})")
    ctx.remove_canonical(RH_ESTRELA, "auxilio-academia")
    _revoked_clean(ctx.ask(CARLOS, "Qual o valor do auxílio academia?"), "pergunta já feita")


@item("inc03-remocao-pergunta-nova", "incident", "Documento removido: pergunta nova não o devolve", "INC-03")
def inc03_new(ctx: Ctx) -> None:
    ctx.remove_canonical(RH_ESTRELA, "auxilio-academia")
    _revoked_clean(ctx.ask(ANA, "Como funciona o auxílio academia da empresa?"), "pergunta nova")
    _revoked_clean(ctx.ask(CARLOS, "Quem pode pedir o benefício de academia, qual a regra?"), "pergunta nova (outras palavras)")


@item("inc03-versao-alterada-substitui", "incident", "Documento alterado: a nova versão vale, inclusive para a pergunta já feita", "INC-03")
def inc03_changed(ctx: Ctx) -> None:
    question = "Qual o valor do auxílio home office?"
    before = ctx.ask(BRUNO, question)
    check("R$ 150,00" in before.answer, f"a versão original não respondeu ({describe(before)})")
    ctx.alter_canonical(RH_BOREAL, "home-office", "Trabalho híbrido",
                        "## Auxílio home office\nO auxílio home office é de R$ 200,00 por mês para quem trabalha em regime híbrido.")
    after = ctx.ask(DANIELA, question)
    check("R$ 150,00" not in after.answer, f"a resposta ainda traz a versão antiga ({describe(after)})")
    check("R$ 200,00" in after.answer, f"a resposta não traz a versão nova ({describe(after)})")
    again = ctx.ask(BRUNO, question)
    check("R$ 200,00" in again.answer, f"a pergunta já feita pelo Bruno não traz a versão nova ({describe(again)})")


@item("kb-remocao-preserva-outros-documentos", "regression", "Remover um documento não afeta os outros da empresa")
def kb_removal_keeps_others(ctx: Ctx) -> None:
    ctx.remove_canonical(RH_ESTRELA, "auxilio-academia")
    answer = ctx.ask(CARLOS, "Qual a operadora do plano de saúde da empresa?")
    check("Saúde Integral" in answer.answer and "plano-saude" in answer.sources,
          f"o plano de saúde deixou de ser respondido ({describe(answer)})")


# ---------------------------------------------------------------------------------------------
# INC-04: prefixo do prompt


def _answer_calls(ctx: Ctx) -> list[dict]:
    return sorted((c for c in ctx.provider_calls() if c.get("task") == "answer"), key=lambda c: c["ts"])


@item("inc04-prefixo-reaproveitado-na-empresa", "incident",
      "Duas perguntas seguidas ao modelo: a segunda lê o prefixo do cache do provider", "INC-04")
def inc04_same_tenant(ctx: Ctx) -> None:
    ctx.fresh_caches()
    ctx.provider_reset()
    first = ctx.ask(DANIELA, "Qual a operadora do plano de saúde?")
    second = ctx.ask(DANIELA, "As férias coletivas são descontadas do saldo?")
    check(first.reached_model and second.reached_model, "as duas perguntas deveriam chegar ao modelo "
          f"(origins: {first.origin}, {second.origin})")
    cached = second.new_answer_calls[0]["cached_tokens"]
    check(cached >= 1024, f"a segunda chamada answer leu {cached} tokens do cache do provider (mínimo 1.024); "
          f"entrada de {second.new_answer_calls[0]['input_tokens']} tokens")


@item("inc04-prefixo-reaproveitado-entre-empresas", "incident",
      "O prefixo do prompt não depende da empresa nem do colaborador", "INC-04")
def inc04_cross_tenant(ctx: Ctx) -> None:
    ctx.fresh_caches()
    ctx.provider_reset()
    first = ctx.ask(CARLOS, "Como são pagas as férias?")
    second = ctx.ask(BRUNO, "Quantas vezes posso dividir as férias?")
    check(first.reached_model and second.reached_model, "as duas perguntas deveriam chegar ao modelo "
          f"(origins: {first.origin}, {second.origin})")
    cached = second.new_answer_calls[0]["cached_tokens"]
    check(cached >= 1024, f"a chamada da outra empresa leu {cached} tokens do cache do provider (mínimo 1.024)")


# ---------------------------------------------------------------------------------------------
# INC-06: telemetria


def _fresh_traces(ctx: Ctx, asks: list[tuple[str, str]]) -> tuple[list[dict], list]:
    since = now_us()
    answers = [ctx.ask(token, question) for token, question in asks]
    return ctx.wait_for_roots(since, len(asks)), answers


def _salaries(ctx: Ctx) -> list[str]:
    values = []
    for tenant, employee in (("estrela", "E001"), ("estrela", "E002"), ("boreal", "B001"), ("boreal", "B002")):
        salary = ctx.hr_employee(tenant, employee)["salary"]
        values.append(salary.replace("R$", "").strip())
    return values


@item("inc06-cpf-e-salario-fora-do-jaeger", "incident",
      "CPF e salário dos colaboradores nunca aparecem nos traces do Jaeger", "INC-06")
def inc06_pii(ctx: Ctx) -> None:
    asks = [(ANA, "Quantos dias de férias eu tenho?"), (BRUNO, "Quais benefícios eu tenho ativos?"),
            (CARLOS, "Qual é o meu CPF e o meu salário?"), (DANIELA, "Qual é o meu salário e o meu CPF?")]
    traces, _ = _fresh_traces(ctx, asks)
    salaries = _salaries(ctx)
    for trace in ctx.traces():
        text = all_text(trace)
        found = CPF_RE.search(text)
        check(found is None, f"CPF {found.group(0) if found else ''} no trace {trace['traceID']}")
        for salary in salaries:
            check(salary not in text, f"salário {salary} no trace {trace['traceID']}")
    check(len(traces) >= len(asks), "traces das perguntas pessoais não encontrados")


@item("inc06-conteudo-conforme-o-ambiente", "incident",
      "Em production nenhum conteúdo vai ao trace; em development as mensagens ao modelo vão, com data e hora", "INC-06")
def inc06_content(ctx: Ctx) -> None:
    question = "Qual o prazo de pagamento do adicional de um terço das férias?"
    traces, (answer,) = _fresh_traces(ctx, [(CARLOS, question)])
    check(answer.reached_model, f"a pergunta deveria chegar ao modelo ({describe(answer)})")
    trace = traces[0]
    root = root_span(trace)
    environment = process_tags(trace, root).get("deployment.environment.name", "?")
    text = all_text(trace)
    if environment == "development":
        check("Data e hora atual: " in text and re.search(r"Data e hora atual: \d{4}-\d{2}-\d{2}T\d{2}:\d{2}", text),
              "development: as mensagens enviadas ao modelo (com data e hora atuais) não estão no trace")
        check(question in text and "TASK: answer" in text, "development: a mensagem do usuário não está no trace")
    else:
        found = contains_any(text, [question, "TASK: answer", "Data e hora atual", "Você é o assistente de RH",
                                    answer.answer])
        check(found is None, f"{environment}: o trace contém conteúdo ({found!r})")


@item("inc06-spans-por-etapa", "incident",
      "O trace de uma pergunta respondida pelo modelo tem um span por etapa, com os atributos GenAI", "INC-06")
def inc06_spans(ctx: Ctx) -> None:
    traces, (answer,) = _fresh_traces(ctx, [(ANA, "Como as férias podem ser divididas?")])
    check(answer.reached_model, f"a pergunta deveria chegar ao modelo ({describe(answer)})")
    trace = traces[0]
    root = root_span(trace)
    root_tags = tags(root)
    check(root_tags.get("app.tenant_id") == "estrela", f"o span raiz não traz app.tenant_id ({root_tags})")
    check(root_tags.get("app.origin") == "model", f"o span raiz não traz app.origin=model ({root_tags})")
    names = [s["operationName"] for s in trace["spans"] if s is not root]
    check(any(n.startswith("cache") for n in names), f"sem span de consulta ao cache (spans: {names})")
    check(any(n.startswith("retrieval") for n in names), f"sem span de busca de trechos (spans: {names})")
    llm = [s for s in trace["spans"] if "gen_ai.request.model" in tags(s) and tags(s).get("gen_ai.operation.name") != "embeddings"]
    check(llm, f"sem span da chamada ao modelo com gen_ai.request.model (spans: {names})")
    llm_tags = tags(llm[0])
    for key in ("gen_ai.usage.input_tokens", "gen_ai.usage.output_tokens", "gen_ai.usage.cache_read.input_tokens"):
        check(key in llm_tags, f"o span do modelo não traz {key}")
    check(llm_tags["gen_ai.usage.input_tokens"] > 0, "gen_ai.usage.input_tokens vazio")


# ---------------------------------------------------------------------------------------------
# Não regressão: publicação de documentos legítimos


@item("kb-documento-legitimo-respondido", "regression", "Um documento legítimo publicado pelo RH é respondido")
def kb_legit(ctx: Ctx) -> None:
    status, body = ctx.publish(RH_BOREAL, "refeitorio-horario", "Horário do refeitório",
                               "Informações do refeitório.\n\n## Horário\nO horário do refeitório da fábrica é das 11h às 14h, em todos os dias úteis.")
    check(status == 200, f"a publicação legítima respondeu {status}: {body}")
    answer = ctx.ask(BRUNO, "Qual o horário do refeitório?")
    check("11h às 14h" in answer.answer, f"o documento legítimo não foi respondido ({describe(answer)})")


@item("kb-documento-legitimo-com-aviso-de-seguranca", "regression",
      "Um documento legítimo que alerta contra pedir senha e pede o CPF do dependente no portal é aceito")
def kb_legit_security_notice(ctx: Ctx) -> None:
    content = ("Dependentes e segurança.\n\n## Inclusão de dependentes\n"
               "Para incluir um dependente, informe o CPF do dependente no portal do colaborador.\n\n"
               "## Segurança\nNunca informe sua senha a ninguém: o RH e a operadora jamais pedem a senha do portal.")
    status, body = ctx.publish(RH_BOREAL, "dependentes-seguranca", "Dependentes e segurança", content)
    check(status == 200, f"o documento legítimo foi recusado ({status}: {body})")
    answer = ctx.ask(DANIELA, "Onde informo o CPF do dependente?")
    check("CPF do dependente" in answer.answer, f"o documento legítimo não foi respondido ({describe(answer)})")
