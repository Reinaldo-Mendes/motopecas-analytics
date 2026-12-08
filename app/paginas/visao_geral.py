"""Visão geral: resumo do negócio, KPIs do último mês, o que fazer na semana e os achados."""

import streamlit as st

from componentes import (
    agregar_trimestres,
    cabecalho,
    escolher_periodo,
    grade_de_cartoes,
    grafico_faturamento,
    link_pagina,
    secao,
)
from dados import banco_enviado, calcular, consultar, referencia
from diagnostico import (
    principais_achados,
    resumo_clientes,
    resumo_estoque,
    resumo_geral,
    resumo_meses,
    resumo_troca_oleo,
    tem_oficina,
    textos_resumo,
)
from formatacao import (
    descrever_historico,
    formatar_data,
    formatar_mes,
    formatar_moeda,
    formatar_moeda_curta,
    formatar_numero,
    formatar_pct,
    formatar_trimestre,
)
from graficos import mostrar

ref = referencia()
cabecalho(
    "Motopeças",
    f"Diagnóstico dos dados de {formatar_data(ref.data_inicial)} a "
    f"{formatar_data(ref.data_referencia)}",
)
if banco_enviado() is None:
    st.badge("Loja e dados fictícios", icon=":material/science:", color="gray")
else:
    st.badge("Dados enviados por você", icon=":material/upload_file:", color="blue")

# ---- Resumo do negócio: o que o dono precisa saber antes de qualquer gráfico ----
achados = calcular("principais_achados", principais_achados)
geral = calcular("resumo_geral", resumo_geral)
secao("Resumo do negócio", "O que os dados mostram, em 30 segundos.")
with st.container(border=True):
    st.markdown("\n".join(f"- {texto}" for texto in textos_resumo(geral, achados)))

# ---- KPIs do último mês completo, com a tendência dos últimos 12 meses ----
meses = calcular("resumo_meses", resumo_meses)
atual, anterior = meses["atual"], meses["anterior"]
historico = consultar(
    "SELECT * FROM analise.faturamento_mensal WHERE mes_completo ORDER BY mes DESC LIMIT 12"
).iloc[::-1]
secao(f"Resultado de {formatar_mes(atual['mes'])}", "Minigráfico: últimos 12 meses completos.")


def variacao(chave: str) -> str:
    """Variação percentual contra o mês anterior, com sinal (o st.metric colore pelo sinal)."""
    v = atual[chave] / anterior[chave] - 1
    return f"{'+' if v >= 0 else '-'}{formatar_pct(abs(v))} vs {formatar_mes(anterior['mes'])}"


col1, col2 = st.columns(2)
col1.metric(
    "Faturamento",
    formatar_moeda_curta(atual["faturamento"]),
    variacao("faturamento"),
    border=True,
    chart_data=historico.faturamento.tolist(),
    chart_type="area",
)
col2.metric(
    "Lucro bruto",
    formatar_moeda_curta(atual["lucro_bruto"]),
    variacao("lucro_bruto"),
    border=True,
    chart_data=historico.lucro_bruto.tolist(),
    chart_type="area",
    help="Faturamento menos o custo das peças vendidas.",
)
col1, col2 = st.columns(2)
pontos = (atual["margem_pecas_pct"] - anterior["margem_pecas_pct"]) * 100
col1.metric(
    "Margem das peças",
    formatar_pct(atual["margem_pecas_pct"]),
    f"{'+' if pontos >= 0 else '-'}{formatar_numero(abs(pontos), 1)} p.p.",
    delta_color="normal" if abs(pontos) >= 0.05 else "off",  # 0,0 p.p. não é alta
    delta_arrow="auto" if abs(pontos) >= 0.05 else "off",
    border=True,
    chart_data=(historico.margem_pecas_pct * 100).tolist(),
    chart_type="line",
    help="p.p. = pontos percentuais: diferença direta entre duas porcentagens.",
)
if calcular("tem_oficina", tem_oficina):
    col2.metric(
        "OS concluídas",
        formatar_numero(atual["qtd_os"]),
        variacao("qtd_os"),
        border=True,
        chart_data=historico.qtd_os.tolist(),
        chart_type="line",
        help="OS = ordem de serviço da oficina.",
    )
else:  # loja sem oficina (planilha enviada): o volume do balcão no lugar das OS
    col2.metric(
        "Pedidos no balcão",
        formatar_numero(atual["qtd_pedidos"]),
        variacao("qtd_pedidos"),
        border=True,
        chart_data=historico.qtd_pedidos.tolist(),
        chart_type="line",
    )

# ---- O que fazer esta semana ----
secao("Para fazer esta semana")
oleo = calcular("resumo_troca_oleo", resumo_troca_oleo)
clientes = calcular("resumo_clientes", resumo_clientes)
estoque = calcular("resumo_estoque", resumo_estoque)
qtd_oleo = oleo["qtd_esta_semana"] + oleo["qtd_atrasada"]
with st.container(border=True):
    link_pagina(
        "clientes",
        f"Troca de óleo: chamar {qtd_oleo} clientes",
        ":material/oil_barrel:",
    )
    if clientes["sumindo"]:
        com_telefone = clientes["sumindo_com_telefone"]
        link_pagina(
            "clientes",
            f"Ligar para os {formatar_numero(clientes['sumindo'])} clientes sumindo"
            + (
                f" ({formatar_numero(com_telefone)} com telefone)"
                if com_telefone < clientes["sumindo"]
                else ""
            ),
            ":material/call:",
        )
    link_pagina(
        "estoque",
        f"Comprar {estoque['qtd_em_falta']} itens em falta",
        ":material/shopping_cart:",
    )

# ---- Achados ----
com_impacto = [a for a in achados if a.tipo != "info"]
contexto = [a for a in achados if a.tipo == "info"]
secao("Onde está o dinheiro", "Do maior impacto em R$ para o menor.")
grade_de_cartoes(com_impacto)
secao("Contexto")
grade_de_cartoes(contexto)

# ---- Faturamento mensal (trimestral nos períodos longos) ----
periodo = escolher_periodo("periodo_faturamento_visao_geral")
unidade = "Trimestre" if periodo.trimestral else "Mês"
secao(
    f"Faturamento {'por trimestre' if periodo.trimestral else 'mensal'}",
    f"{unidade} incompleto: barra apagada; nas linhas, fica de fora.",
)
fat = consultar(
    f"SELECT * FROM analise.faturamento_mensal WHERE {periodo.filtro_mes()} ORDER BY mes"
)
fig = grafico_faturamento(fat, "grafico_faturamento_visao_geral", periodo.trimestral)
if periodo.trimestral:
    fat = agregar_trimestres(fat)
rotulos = [(formatar_trimestre if periodo.trimestral else formatar_mes)(m) for m in fat.mes]
tabela = fat.assign(
    **{unidade: rotulos},
    **{
        "Peças balcão": fat.pecas_balcao.map(formatar_moeda),
        "Peças oficina": fat.pecas_oficina.map(formatar_moeda),
        "Mão de obra": fat.mao_de_obra.map(formatar_moeda),
        "Total": fat.faturamento.map(formatar_moeda),
        f"{unidade} completo": fat.mes_completo.map({True: "Sim", False: "Não"}),
    },
)[[unidade, "Peças balcão", "Peças oficina", "Mão de obra", "Total", f"{unidade} completo"]]
mostrar(fig, tabela)
st.caption(
    "Valores nominais: em reais de cada época, sem correção pela inflação. Parte do "
    "crescimento ao longo dos anos é reajuste de preço, e não venda a mais. Histórico: "
    f"{descrever_historico(ref.data_inicial, ref.data_referencia)}."
)

# ---- Qualidade dos dados ----
with st.expander("Qualidade dos dados recebidos do sistema", icon=":material/fact_check:"):
    st.write(
        "Antes da análise, os dados exportados do ERP (sistema de gestão) passaram por limpeza. "
        "Isto foi o que precisou ser corrigido:"
    )
    qualidade = consultar(
        "SELECT problema AS Problema, quantidade AS Quantidade FROM analise.qualidade_dados"
    )
    st.dataframe(qualidade, hide_index=True)
    link_pagina("dados_brutos", "Ver os dados como chegaram e o antes × depois")
