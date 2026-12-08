"""Oficina: volume, orçamentos recusados, serviços e venda casada (mecânicos: página Equipe)."""

import streamlit as st

from componentes import agregar_trimestres, cabecalho, escolher_periodo, link_pagina, secao
from dados import calcular, consultar
from diagnostico import resumo_cancelamentos, tem_oficina
from formatacao import (
    formatar_mes,
    formatar_moeda,
    formatar_moeda_curta,
    formatar_numero,
    formatar_pct,
    formatar_trimestre,
)
from graficos import barras_horizontais, linha, mapa_de_calor, mostrar

cabecalho("Oficina", "OS (ordens de serviço): volume, recusas, prazo e o que vender junto.")

if not calcular("tem_oficina", tem_oficina):  # planilha enviada por uma loja sem oficina
    st.info(
        "A planilha enviada não tem ordens de serviço concluídas, então não há dados da oficina "
        "para mostrar. As outras páginas usam só as vendas do balcão.",
        icon=":material/info:",
    )
    st.stop()  # encerra a página aqui, como um return no meio de um método

periodo = escolher_periodo("periodo_oficina")
os_ = consultar(f"SELECT * FROM analise.ordens_concluidas WHERE {periodo.filtro('data_abertura')}")

col1, col2 = st.columns(2)
col1.metric("OS concluídas", formatar_numero(len(os_)), border=True, help="OS = ordem de serviço.")
col2.metric(
    "Ticket médio da OS",
    formatar_moeda(os_.valor_total.mean()),
    border=True,
    help="Peças + mão de obra, em média por OS.",
)
col1, col2 = st.columns(2)
col1.metric("Mão de obra faturada", formatar_moeda_curta(os_.valor_mao_obra.sum()), border=True)
col2.metric(
    "Tempo médio na oficina",
    f"{formatar_numero(os_.dias_na_oficina.mean(), 1)} dias",
    border=True,
    help="Da abertura à conclusão da OS.",
)

# ---- OS por mês (por trimestre nos períodos longos) ----
unidade = "trimestre" if periodo.trimestral else "mês"
secao(f"OS concluídas por {unidade}", f"Só {unidade}s completos.")
mensal = consultar(
    f"SELECT * FROM analise.faturamento_mensal WHERE {periodo.filtro_mes()} ORDER BY mes"
)
if periodo.trimestral:
    mensal = agregar_trimestres(mensal)
mensal = mensal[mensal.mes_completo]
rotulos = [(formatar_trimestre if periodo.trimestral else formatar_mes)(m) for m in mensal.mes]
mostrar(
    linha(
        rotulos, mensal.qtd_os.tolist(), "OS", rotulo_final=formatar_numero(mensal.qtd_os.iloc[-1])
    ),
    mensal.assign(**{unidade.capitalize(): rotulos}, OS=mensal.qtd_os)[
        [unidade.capitalize(), "OS"]
    ],
)
if len(mensal) > 1 and mensal.qtd_os.iloc[0]:
    os_inicio, os_fim = int(mensal.qtd_os.iloc[0]), int(mensal.qtd_os.iloc[-1])
    v = os_fim / os_inicio - 1
    sinal = "+" if v >= 0 else "-"
    st.caption(
        f"De {rotulos[0]} a {rotulos[-1]}: de {formatar_numero(os_inicio)} para "
        f"{formatar_numero(os_fim)} OS por {unidade} ({sinal}{formatar_pct(abs(v), 0)}). "
        "O eixo não começa em zero, então a oscilação parece maior do que é."
    )

# ---- Dia da semana (sempre 12 meses) ----
secao(
    "Que dia a oficina enche",
    "OS por dia aberto, nos últimos 12 meses completos. Quanto mais azul, mais cheio.",
)
movimento = consultar("""
    SELECT d.*
    FROM analise.oficina_dia_semana AS d
    JOIN (SELECT mes FROM analise.faturamento_mensal WHERE mes_completo
          ORDER BY mes DESC LIMIT 12) AS m USING (mes)
    ORDER BY d.mes, d.dia_semana
""")
DIAS_SEMANA = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]
grade = movimento.pivot(index="mes", columns="dia_semana", values="media_os").astype(float)
grade.index = [formatar_mes(m) for m in grade.index]
grade.columns = [DIAS_SEMANA[d - 1] for d in grade.columns]
textos = grade.map(lambda v: formatar_numero(v, 1))
mostrar(
    mapa_de_calor(grade, "%{z:.1f} OS por dia", textos=textos),
    textos.rename_axis("Mês").reset_index(),
)
por_dia = movimento.groupby("dia_semana")[["qtd_os", "dias_abertos"]].sum()
por_dia = por_dia.qtd_os / por_dia.dias_abertos
cheio = por_dia.idxmax()
st.caption(
    f"O dia mais cheio é {DIAS_SEMANA[cheio - 1]}, com {formatar_numero(por_dia[cheio], 1)} OS em "
    f"média, contra {formatar_numero(por_dia.drop(cheio).mean(), 1)} nos outros dias. Agendar os "
    "serviços que podem esperar (revisão, por exemplo) para os dias vazios reduz a fila."
)

# ---- Orçamentos recusados (sempre 12 meses) ----
secao(
    "Orçamentos recusados",
    "Últimos 12 meses. OS cancelada = o cliente não aprovou o orçamento.",
)
cancel = calcular("resumo_cancelamentos", resumo_cancelamentos)
col1, col2 = st.columns(2)
col1.metric(
    "Deixou de entrar",
    formatar_moeda_curta(cancel["valor_perdido"]),
    f"{formatar_numero(cancel['qtd_canceladas'])} OS canceladas",
    delta_color="off",
    delta_arrow="off",
    border=True,
    help="Mão de obra + peças orçadas nas OS canceladas.",
)
col2.metric(
    "Recusa acima de R$ 500",
    formatar_pct(cancel["taxa_caro"], 0),
    f"até R$ 150: {formatar_pct(cancel['taxa_barato'], 0)}",
    delta_color="off",
    delta_arrow="off",
    border=True,
)
faixas = consultar("SELECT * FROM analise.cancelamento_por_faixa")
rotulos_faixa = [f.split(". ", 1)[1] for f in faixas.faixa_orcamento]
mostrar(
    barras_horizontais(
        rotulos_faixa,
        (faixas.taxa_cancelamento * 100).tolist(),
        "OS canceladas",
        formato="%{x:.1f}%",
        textos=[formatar_pct(v) for v in faixas.taxa_cancelamento],
    ),
    faixas.assign(
        Orçamento=rotulos_faixa,
        OS=faixas.qtd_os.map(formatar_numero),
        Canceladas=faixas.qtd_canceladas,
        **{
            "% canceladas": faixas.taxa_cancelamento.map(formatar_pct),
            "Valor perdido": faixas.valor_perdido.map(formatar_moeda),
        },
    )[["Orçamento", "OS", "Canceladas", "% canceladas", "Valor perdido"]],
)
st.caption(
    "Quanto mais caro o orçamento, mais o cliente desiste. Parcelar no cartão, dividir o serviço "
    "em etapas (o urgente agora, o resto no mês seguinte) ou mostrar a peça gasta ajuda a "
    "segurar essas vendas."
)

# ---- Mecânicos: ficam na página Equipe, por mês trabalhado ----
with st.container(border=True):
    st.markdown(
        "**Produção, prazo, venda casada e retrabalho por mecânico** estão na página Equipe, "
        "por mês trabalhado (sem férias), para comparar quem entrou há pouco com quem está há "
        "anos."
    )
    link_pagina("equipe", "Ver a equipe", ":material/arrow_forward:")

# ---- Serviços ----
secao("Serviços")
servicos = (
    os_.groupby("servico", as_index=False)
    .agg(
        qtd=("numero_os", "count"),
        ticket=("valor_total", "mean"),
        mao=("valor_mao_obra", "mean"),
        pecas=("valor_pecas", "mean"),
        total=("valor_total", "sum"),
    )
    .sort_values("total", ascending=False)
)
mostrar(
    barras_horizontais(
        servicos.servico.tolist(),
        servicos.total.tolist(),
        "Faturamento",
        textos=[formatar_moeda_curta(v) for v in servicos.total],
    ),
    servicos.assign(
        Serviço=servicos.servico,
        OS=servicos.qtd,
        **{
            "Ticket médio": servicos.ticket.map(formatar_moeda),
            "Mão de obra média": servicos.mao.map(formatar_moeda),
            "Peças em média": servicos.pecas.map(formatar_moeda),
        },
    )[["Serviço", "OS", "Ticket médio", "Mão de obra média", "Peças em média"]],
)
oleo = servicos[servicos.servico == "Troca de óleo"]
if not oleo.empty:
    st.caption(
        f"A troca de óleo é o serviço mais frequente ({formatar_numero(oleo.qtd.iloc[0])} OS), "
        "mas com ticket baixo: é a porta de entrada para oferecer revisão, relação e pneus."
    )

# ---- Venda casada (sempre 12 meses) ----
secao(
    "Venda casada: o que oferecer junto com cada serviço",
    "Últimos 12 meses. Potencial = se 60% das OS levassem o item (meta usada como premissa).",
)
casada = consultar("SELECT * FROM analise.oficina_venda_casada")
st.metric(
    "Receita extra possível por ano",
    formatar_moeda_curta(casada.receita_potencial_12m.sum()),
    f"{formatar_moeda_curta(casada.margem_potencial_12m.sum())} de margem",
    delta_color="off",
    delta_arrow="off",
    border=True,
)
st.dataframe(
    casada.assign(
        **{
            "Serviço + item": casada.servico + " + " + casada.item.str.lower(),
            "Levaram o item": (casada.taxa_atual * 100).round(),
            "Receita extra": casada.receita_potencial_12m.map(formatar_moeda_curta),
            "OS no período": casada.qtd_os.map(formatar_numero),
        },
    )[["Serviço + item", "Levaram o item", "Receita extra", "OS no período"]],
    hide_index=True,
    column_config={
        "Levaram o item": st.column_config.ProgressColumn(
            "Levaram o item", min_value=0, max_value=100, format="%.0f%%", width="small"
        ),
    },
)
st.caption(
    'Um lembrete no balcão ("trocou o óleo? e o filtro?") ou um kit com preço fechado '
    "resolve a maior parte disso sem desconto."
)
