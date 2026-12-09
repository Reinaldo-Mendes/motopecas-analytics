"""Equipe: balcão e oficina por pessoa, sempre por mês trabalhado (sem férias e tempo fora)."""

import pandas as pd
import streamlit as st

from componentes import cabecalho, escolher_periodo, secao
from dados import banco_enviado, calcular, consultar, referencia
from diagnostico import tem_oficina
from equipe import (
    INDICADORES_BALCAO,
    INDICADORES_OFICINA,
    SEM_ATENDENTE,
    Indicador,
    destaques,
    dias_trabalhados,
    evolucao,
    jornada,
    media_balcao,
    media_oficina,
    metricas_balcao,
    metricas_oficina,
    pontos_a_desenvolver,
    pontos_fortes,
)
from formatacao import (
    formatar_mes,
    formatar_moeda,
    formatar_moeda_curta,
    formatar_numero,
    formatar_pct,
    formatar_trimestre,
)
from graficos import NEUTRO, SERIES, barras_horizontais, linhas, mostrar

cabecalho(
    "Equipe",
    "Balcão e oficina por pessoa. Tudo por mês trabalhado: sem as férias e sem o tempo em que "
    "a pessoa não estava na loja, para comparar quem entrou ontem com quem está há anos.",
)
if banco_enviado() is None:
    st.badge("Nomes e dados fictícios", icon=":material/science:", color="gray")

periodo = escolher_periodo("periodo_equipe")
ref = referencia()
inicio = periodo.inicio(ref.data_inicial, ref.data_referencia)
fim = ref.data_referencia

cadastro = consultar("SELECT * FROM analise.equipe")
ferias = consultar("SELECT * FROM limpo.ferias")
pessoas = jornada(cadastro, ferias, inicio, fim)
dias = dias_trabalhados(cadastro, ferias, inicio, fim)

if not cadastro.empty and not cadastro.do_cadastro.any():
    st.caption(
        "Sem a planilha da equipe: a entrada e a saída de cada pessoa foram estimadas pela "
        "primeira e pela última venda ou OS, e as férias não são descontadas."
    )

formatar_periodo = formatar_trimestre if periodo.trimestral else formatar_mes


# ---- Peças comuns às duas abas ----------------------------------------------------------------


def nome_com_marcas(nome: str, linha: pd.Series) -> str:
    """'Lucas Ferreira · novo', 'Patrícia Gomes · saiu' (curto: cabe na coluna fixa no celular)."""
    marcas = []
    if linha.novo:
        marcas.append("novo")
    if linha.saiu:
        marcas.append("saiu")
    return " · ".join([nome, *marcas])


def dica_do_nome(tabela: pd.DataFrame, coluna_nome: str) -> str:
    """Dica da coluna do nome: o que é 'novo' e o mês em que saiu cada um que leva 'saiu'."""
    dica = "'novo' = menos de 3 meses no período (fora dos destaques)."
    sairam = [
        f"{linha[coluna_nome]} saiu em {formatar_mes(linha.data_desligamento)}"
        for _, linha in tabela[tabela.saiu].iterrows()
    ]
    return f"{dica} {'; '.join(sairam)}." if sairam else dica


def formatar_indicador(indicador: Indicador, valor: float) -> str:
    """Valor no formato do indicador (R$, %, dias ou número)."""
    if pd.isna(valor):
        return "–"
    if indicador.tipo == "moeda":
        return formatar_moeda(valor, 0)
    if indicador.tipo == "pct":
        return formatar_pct(valor, 1 if valor < 0.1 else 0)
    if indicador.tipo == "dias":
        return f"{formatar_numero(valor, 1)} dias"
    return formatar_numero(valor, 1)


def cartoes_destaque(
    tabela: pd.DataFrame,
    coluna_nome: str,
    volume: tuple[str, str, str],
    resultado: tuple[str, str, str],
) -> tuple[pd.Series, pd.Series] | None:
    """Dois cartões: quem lidera em volume e quem lidera em resultado (sem os novos).

    `volume` e `resultado`: (coluna, rótulo do cartão, explicação do "?").
    """
    lideres = destaques(tabela, coluna_nome, volume[0], resultado[0])
    if lideres is None:
        st.info("Ninguém com 3 meses ou mais no período para comparar.", icon=":material/info:")
        return None
    col1, col2 = st.columns(2)
    for coluna, (campo, rotulo, ajuda), lider in (
        (col1, volume, lideres[0]),
        (col2, resultado, lideres[1]),
    ):
        valor = lider[campo]
        texto = formatar_moeda_curta(valor) if valor >= 1000 else formatar_numero(valor, 0)
        coluna.metric(rotulo, lider[coluna_nome], f"{texto} por mês", border=True, help=ajuda,
                      delta_color="off", delta_arrow="off")  # fmt: skip
    return lideres


def cartoes_desenvolvimento(
    tabela: pd.DataFrame,
    coluna_nome: str,
    media: pd.Series,
    indicadores: tuple[Indicador, ...],
) -> None:
    """Um cartão por pessoa ativa: o que já faz bem e onde pode melhorar, contra a média."""
    ativas = tabela[
        ~tabela.saiu & tabela.meses_trabalhados.notna() & (tabela[coluna_nome] != SEM_ATENDENTE)
    ]
    linhas_cartoes = [ativas.iloc[i : i + 2] for i in range(0, len(ativas), 2)]
    for par in linhas_cartoes:
        colunas = st.columns(2)
        for coluna, (_, linha) in zip(colunas, par.iterrows(), strict=False):
            with coluna.container(border=True):
                st.markdown(f"**{linha[coluna_nome]}**")
                if linha.novo:
                    st.badge("novo", icon=":material/fiber_new:", color="blue")
                    st.caption(
                        "Menos de 3 meses no período: os números ainda oscilam. Vale olhar de "
                        "novo daqui a alguns meses."
                    )
                fortes = pontos_fortes(linha, media, indicadores)
                if fortes:
                    st.markdown(
                        ":material/thumb_up: **Já faz bem:** "
                        + "; ".join(ind.elogio for ind in fortes)
                        + ". Pode ensinar os colegas."
                    )
                pontos = pontos_a_desenvolver(linha, media, indicadores)
                if not pontos:
                    st.markdown("Na média da equipe ou acima em todos os indicadores.")
                for ind, valor, valor_medio in pontos:
                    st.markdown(
                        f":material/trending_up: **{ind.rotulo}:** "
                        f"{formatar_indicador(ind, valor)} (média da equipe: "
                        f"{formatar_indicador(ind, valor_medio)}). {ind.dica}"
                    )


def grafico_evolucao(
    eventos: pd.DataFrame,
    coluna_nome: str,
    coluna_data: str,
    opcoes: dict[str, tuple[str | None, bool]],
    nomes: list[str],
    funcao: str,
    chave: str,
) -> None:
    """Linha da pessoa escolhida contra a média da equipe, por mês trabalhado.

    `opcoes`: rótulo -> (coluna somada, ou None para contar; True se é em reais).
    """
    col1, col2 = st.columns(2)
    pessoa = col1.selectbox("Pessoa", nomes, key=f"{chave}_pessoa")
    rotulo = col2.selectbox("Indicador", list(opcoes), key=f"{chave}_indicador")
    coluna_valor, em_reais = opcoes[rotulo]
    dias_da_funcao = dias[dias.funcao == funcao]
    serie = evolucao(
        eventos, coluna_nome, coluna_data, coluna_valor, dias_da_funcao, periodo.trimestral
    )
    pivo = serie.pivot(index="periodo", columns="nome", values="por_mes").sort_index()
    # o período corrente está pela metade: entra, mas por mês trabalhado ele não distorce
    rotulos = [formatar_periodo(p) for p in pivo.index]
    valores = {
        pessoa: pivo.get(pessoa, pd.Series(index=pivo.index, dtype=float)).tolist(),
        "Média da equipe": pivo["Média da equipe"].tolist(),
    }
    valores = {k: [None if pd.isna(v) else v for v in vs] for k, vs in valores.items()}
    figura = linhas(rotulos, valores, "R$ " if em_reais else "", ",.0f")
    unidade = "Trimestre" if periodo.trimestral else "Mês"
    mostrar(
        figura,
        pd.DataFrame(
            {
                unidade: rotulos,
                pessoa: [
                    "–" if v is None else (formatar_moeda(v, 0) if em_reais else formatar_numero(v))
                    for v in valores[pessoa]
                ],
                "Média da equipe": [
                    "–" if v is None else (formatar_moeda(v, 0) if em_reais else formatar_numero(v))
                    for v in valores["Média da equipe"]
                ],
            }
        ),
    )
    st.caption(
        f"{rotulo} por mês trabalhado em cada {unidade.lower()}. Buraco na linha: a pessoa "
        "trabalhou menos de um quarto do período (férias, entrada ou saída)."
    )


# ---- Abas ---------------------------------------------------------------------------------------

aba_balcao, aba_oficina = st.tabs(["Balcão", "Oficina"])

# ================================ Balcão ================================
with aba_balcao:
    vendas = consultar(f"SELECT * FROM analise.vendas_atendente WHERE {periodo.filtro('data')}")
    balcao = metricas_balcao(vendas, pessoas)
    com_nome = balcao[balcao.atendente != SEM_ATENDENTE]
    if com_nome.pedidos.sum() == 0:
        st.info(
            "Os dados não dizem quem atendeu cada venda do balcão (coluna do vendedor), então "
            "não há comparação entre atendentes.",
            icon=":material/info:",
        )
    else:
        media_b = media_balcao(balcao)
        lideres = cartoes_destaque(
            balcao,
            "atendente",
            (
                "receita_mes",
                "Quem mais fatura",
                "Faturamento de peças no balcão por mês trabalhado. Sem quem tem menos de "
                "3 meses no período.",
            ),
            (
                "margem_mes",
                "Quem mais deixa margem",
                "Margem das peças (venda menos custo) por mês trabalhado: é o que sobra "
                "para pagar as contas da loja.",
            ),
        )
        if lideres is not None:
            vende, margem = lideres
            if vende.atendente != margem.atendente:
                st.markdown(
                    f"**{vende.atendente} fatura mais, mas quem deixa mais margem é "
                    f"{margem.atendente}.** {margem.atendente} tem ticket médio de "
                    f"{formatar_moeda(margem.ticket, 0)} com "
                    f"{formatar_numero(margem.itens_por_pedido, 1)} itens por pedido e dá "
                    f"desconto em {formatar_pct(margem.desconto_pct, 0)} dos seus pedidos; "
                    f"{vende.atendente}, em {formatar_pct(vende.desconto_pct, 0)}. Vender "
                    "mais nem sempre é ganhar mais."
                )
            else:
                st.markdown(
                    f"**{vende.atendente} lidera em faturamento e em margem** por mês "
                    "trabalhado no período."
                )

        secao("Comparação entre atendentes", "Passe o dedo ou o mouse no título da coluna.")
        tabela = pd.DataFrame(
            {
                "Atendente": balcao.apply(lambda r: nome_com_marcas(r.atendente, r), axis=1),
                "Meses": balcao.meses_trabalhados.map(
                    lambda m: "–" if pd.isna(m) else formatar_numero(m, 1)),
                "Pedidos/mês": balcao.pedidos_mes.round(),
                "Faturamento/mês": balcao.receita_mes.map(
                    lambda v: "–" if pd.isna(v) else formatar_moeda(v, 0)),
                "Margem/mês": balcao.margem_mes.map(
                    lambda v: "–" if pd.isna(v) else formatar_moeda(v, 0)),
                "Margem %": balcao.margem_pct * 100,
                "Ticket médio": balcao.ticket.map(lambda v: formatar_moeda(v, 2)),
                "Itens/pedido": balcao.itens_por_pedido.map(lambda v: formatar_numero(v, 2)),
                "Com desconto": balcao.desconto_pct * 100,
                "Desconto dado": balcao.valor_desconto.map(lambda v: formatar_moeda(v, 0)),
                "Cliente identificado": balcao.identificado_pct * 100,
            }
        )  # fmt: skip
        st.dataframe(
            tabela,
            hide_index=True,
            column_config={
                "Atendente": st.column_config.TextColumn(
                    width=150, pinned=True, help=dica_do_nome(balcao, "atendente"),
                ),
                "Meses": st.column_config.TextColumn(
                    help="Meses trabalhados no período: dias de contrato menos as férias."
                ),
                "Pedidos/mês": st.column_config.NumberColumn(
                    format="%d", help="Pedidos do balcão por mês trabalhado."
                ),
                "Faturamento/mês": st.column_config.TextColumn(
                    help="Faturamento de peças no balcão por mês trabalhado."
                ),
                "Margem/mês": st.column_config.TextColumn(
                    help="Venda menos o custo das peças, por mês trabalhado."
                ),
                "Margem %": st.column_config.ProgressColumn(
                    format="%.0f%%", min_value=0, max_value=100,
                    help="Margem das peças, em % do faturamento da pessoa.",
                ),
                "Ticket médio": st.column_config.TextColumn(
                    help="Valor médio de um pedido (pedido = uma venda no balcão)."
                ),
                "Itens/pedido": st.column_config.TextColumn(
                    help="Produtos diferentes por pedido. Mais itens = ofereceu o que completa."
                ),
                "Com desconto": st.column_config.ProgressColumn(
                    format="%.0f%%", min_value=0, max_value=100,
                    help="% dos pedidos da pessoa que tiveram desconto.",
                ),
                "Desconto dado": st.column_config.TextColumn(
                    help="Total em reais que deixou de entrar com descontos no período."
                ),
                "Cliente identificado": st.column_config.ProgressColumn(
                    format="%.0f%%", min_value=0, max_value=100,
                    help="% dos pedidos da pessoa com o cliente cadastrado (dá para chamar de "
                    "volta). Venda a consumidor final sem cadastro conta como não identificada.",
                ),
            },
        )  # fmt: skip
        doze_meses = not periodo.todo_historico and periodo.meses == 12
        st.caption(
            f"Somando as linhas: {formatar_numero(balcao.pedidos.sum())} pedidos, "
            f"{formatar_moeda(balcao.receita.sum(), 0)} em peças e "
            f"{formatar_moeda(balcao.valor_desconto.sum(), 0)} em descontos"
            + (
                ", o mesmo valor do cartão “Desconto sem critério” da Visão geral."
                if doze_meses
                else "."
            )
        )

        secao(
            "Evolução por pessoa",
            "Por mês trabalhado, contra a média da equipe. "
            + ("Por trimestre." if periodo.trimestral else "Por mês."),
        )
        grafico_evolucao(
            vendas.assign(margem=vendas.receita - vendas.custo),
            "atendente",
            "data",
            {
                "Faturamento": ("receita", True),
                "Margem": ("margem", True),
                "Pedidos": (None, False),
            },
            com_nome.atendente.tolist(),
            "Atendente",
            "evolucao_balcao",
        )

        secao(
            "Onde cada um pode melhorar",
            "Comparado com a média da equipe no período. Só quem está na loja hoje.",
        )
        cartoes_desenvolvimento(balcao, "atendente", media_b, INDICADORES_BALCAO)

# ================================ Oficina ================================
with aba_oficina:
    if not calcular("tem_oficina", tem_oficina):
        st.info(
            "Os dados não têm ordens de serviço concluídas: não há mecânicos para comparar.",
            icon=":material/info:",
        )
    else:
        os_ = consultar(
            f"SELECT * FROM analise.os_mecanico WHERE {periodo.filtro('data_abertura')}"
        )
        orcamentos = consultar(
            f"SELECT * FROM analise.orcamentos_os WHERE {periodo.filtro('data_abertura')}"
        )
        oficina = metricas_oficina(os_, orcamentos, pessoas)
        media_o = media_oficina(oficina)
        lideres = cartoes_destaque(
            oficina,
            "mecanico",
            (
                "os_mes",
                "Mais OS concluídas",
                "OS (ordens de serviço) concluídas por mês trabalhado. Sem quem tem menos de "
                "3 meses no período.",
            ),
            (
                "mao_de_obra_mes",
                "Mais mão de obra",
                "Mão de obra faturada por mês trabalhado (retorno em garantia entra com R$ 0).",
            ),
        )
        if lideres is not None:
            volume, mao = lideres
            if volume.mecanico != mao.mecanico:
                st.markdown(
                    f"**{volume.mecanico} conclui mais OS, mas quem fatura mais mão de obra é "
                    f"{mao.mecanico}**: faz serviços mais completos."
                )
            else:
                st.markdown(
                    f"**{volume.mecanico} lidera em OS concluídas e em mão de obra** por mês "
                    "trabalhado no período."
                )

        secao("Comparação entre mecânicos", "Passe o dedo ou o mouse no título da coluna.")
        tabela = pd.DataFrame(
            {
                "Mecânico": oficina.apply(lambda r: nome_com_marcas(r.mecanico, r), axis=1),
                "Meses": oficina.meses_trabalhados.map(
                    lambda m: "–" if pd.isna(m) else formatar_numero(m, 1)),
                "OS/mês": oficina.os_mes.round(),
                "Mão de obra/mês": oficina.mao_de_obra_mes.map(
                    lambda v: "–" if pd.isna(v) else formatar_moeda(v, 0)),
                "Venda casada": oficina.casada_pct * 100,
                "Orçamentos recusados": oficina.recusa_pct * 100,
                "Valor recusado": oficina.valor_recusado.map(lambda v: formatar_moeda(v, 0)),
                "Retrabalho": oficina.retrabalho_pct * 100,
                "Prazo": oficina.prazo_dias.map(
                    lambda d: "–" if pd.isna(d) else f"{formatar_numero(d, 1)} dias"),
            }
        )  # fmt: skip
        st.dataframe(
            tabela,
            hide_index=True,
            column_config={
                "Mecânico": st.column_config.TextColumn(
                    width=150, pinned=True, help=dica_do_nome(oficina, "mecanico"),
                ),
                "Meses": st.column_config.TextColumn(
                    help="Meses trabalhados no período: dias de contrato menos as férias."
                ),
                "OS/mês": st.column_config.NumberColumn(
                    format="%d", help="OS concluídas por mês trabalhado (canceladas não contam)."
                ),
                "Mão de obra/mês": st.column_config.TextColumn(
                    help="Mão de obra faturada por mês trabalhado."
                ),
                "Venda casada": st.column_config.ProgressColumn(
                    format="%.0f%%", min_value=0, max_value=100,
                    help="% das OS de serviços com peça combinada (troca de óleo, pneu, "
                    "relação, freio, revisão) que levaram essa peça.",
                ),
                "Orçamentos recusados": st.column_config.NumberColumn(
                    format="%.1f%%",
                    help="% dos orçamentos do mecânico que o cliente recusou (OS cancelada), "
                    "entre os já decididos (sem as OS em andamento).",
                ),
                "Valor recusado": st.column_config.TextColumn(
                    help="Peças + mão de obra dos orçamentos recusados no período."
                ),
                "Retrabalho": st.column_config.NumberColumn(
                    format="%.1f%%",
                    help="% das OS que voltaram: mesmo cliente, mesma moto e mesmo serviço em "
                    "até 30 dias. Sem troca de óleo e revisão (voltam por natureza) e sem as "
                    "OS dos últimos 30 dias (ainda podem voltar).",
                ),
                "Prazo": st.column_config.TextColumn(
                    help="Dias médios da abertura à entrega, sem a troca de óleo."
                ),
            },
        )  # fmt: skip
        st.caption(
            f"Somando as linhas: {formatar_numero(oficina.os.sum())} OS concluídas, "
            f"{formatar_moeda(oficina.mao_de_obra.sum(), 0)} de mão de obra e "
            f"{formatar_moeda(oficina.valor_recusado.sum(), 0)} em orçamentos recusados: "
            "os totais da oficina no período."
        )

        # ---- Produção e prazo (vieram da página Oficina) ----
        secao(
            "Produção por mecânico",
            "Mão de obra por mês trabalhado: quem entrou no meio do período não sai prejudicado.",
        )
        producao = oficina[oficina.meses_trabalhados.notna()].sort_values(
            "mao_de_obra_mes", ascending=False
        )
        mostrar(
            barras_horizontais(
                producao.mecanico.tolist(),
                producao.mao_de_obra_mes.tolist(),
                "Mão de obra por mês",
                textos=[formatar_moeda_curta(v) for v in producao.mao_de_obra_mes],
            ),
            pd.DataFrame(
                {
                    "Mecânico": producao.mecanico,
                    "OS no período": producao.os.astype(int),
                    "Mão de obra no período": producao.mao_de_obra.map(formatar_moeda),
                    "Meses trabalhados": producao.meses_trabalhados.map(
                        lambda m: formatar_numero(m, 1)
                    ),
                    "Mão de obra por mês": producao.mao_de_obra_mes.map(formatar_moeda),
                }
            ),
        )

        secao("Prazo de entrega por mecânico", "Sem a troca de óleo (rápida para todo mundo).")
        prazo = oficina[oficina.prazo_dias.notna()].sort_values("prazo_dias", ascending=False)
        if len(prazo) >= 2:
            mais_lento = prazo.iloc[0]
            mostrar(
                barras_horizontais(
                    prazo.mecanico.tolist(),
                    prazo.prazo_dias.tolist(),
                    "Dias médios",
                    formato="%{x:.1f} dias",
                    textos=[f"{formatar_numero(d, 1)} dias" for d in prazo.prazo_dias],
                    cores=[SERIES[1] if i == 0 else NEUTRO for i in range(len(prazo))],
                ),
                pd.DataFrame(
                    {
                        "Mecânico": prazo.mecanico,
                        "OS (sem troca de óleo)": prazo.prazo_base.astype(int),
                        "Dias médios": prazo.prazo_dias.map(lambda d: formatar_numero(d, 1)),
                    }
                ),
            )
            demais = prazo.iloc[1:]
            st.caption(
                f"Em laranja, o mais lento: {mais_lento.mecanico}, com "
                f"{formatar_numero(mais_lento.prazo_dias, 1)} dias, contra "
                f"{formatar_numero(demais.prazo_soma.sum() / demais.prazo_base.sum(), 1)} dos "
                "colegas. Moto parada é cliente sem trabalhar (principalmente motoboy): vale "
                "parear com um mecânico mais experiente."
            )

        secao(
            "Evolução por pessoa",
            "Por mês trabalhado, contra a média da equipe. "
            + ("Por trimestre." if periodo.trimestral else "Por mês."),
        )
        grafico_evolucao(
            os_,
            "mecanico",
            "data_abertura",
            {"Mão de obra": ("valor_mao_obra", True), "OS concluídas": (None, False)},
            oficina[oficina.meses_trabalhados.notna()].mecanico.tolist(),
            "Mecânico",
            "evolucao_oficina",
        )

        secao(
            "Onde cada um pode melhorar",
            "Comparado com a média da oficina no período. Só quem está na loja hoje.",
        )
        cartoes_desenvolvimento(oficina, "mecanico", media_o, INDICADORES_OFICINA)
