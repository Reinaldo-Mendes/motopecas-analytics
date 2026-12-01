"""Clientes: troca de óleo prevista, perfil descoberto pela frequência, quem sumiu e quem compra."""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from componentes import cabecalho, secao
from dados import consultar
from formatacao import (
    formatar_data,
    formatar_moeda,
    formatar_moeda_curta,
    formatar_numero,
    formatar_pct,
    formatar_telefone,
)
from graficos import (
    STATUS,
    aplicar_layout,
    dispersao,
    eixo_de_categorias,
    histograma,
    mostrar,
    roscas,
)

cabecalho(
    "Clientes",
    "O sistema da loja não registra se o cliente é motoboy: o perfil foi descoberto pela "
    "frequência de visitas (a cada ~30 dias = motoboy; empresa ou 3+ motos = frota).",
)

clientes = consultar("SELECT * FROM analise.clientes_perfil WHERE perfil <> 'Sem compras'")
ordem_perfis = ["Motoboy", "Uso pessoal", "Frota"]

perfil = st.segmented_control("Perfil", ["Todos", *ordem_perfis], default="Todos") or "Todos"
filtrados = clientes if perfil == "Todos" else clientes[clientes.perfil == perfil]

sumidos = filtrados[
    filtrados.status.isin(["Em risco", "Inativo"]) & (filtrados.dias_desde_ultima_visita <= 365)
]
col1, col2 = st.columns(2)
col1.metric(
    "Clientes ativos",
    formatar_numero((filtrados.status == "Ativo").sum()),
    border=True,
    help="Voltaram dentro do intervalo habitual deles.",
)
col2.metric("Gasto médio em 12 meses", formatar_moeda(filtrados.gasto_12m.mean()), border=True)
col1, col2 = st.columns(2)
col1.metric(
    "Sumiram no último ano",
    formatar_numero(len(sumidos)),
    border=True,
    help="Status 'em risco' ou 'inativo', com última visita há menos de 1 ano.",
)
col2.metric(
    "Gasto desses clientes",
    formatar_moeda_curta(sumidos.gasto_12m.sum()),
    border=True,
    help="Quanto os clientes que sumiram gastaram nos últimos 12 meses.",
)

# ---- Troca de óleo prevista ----
secao(
    "Troca de óleo prevista para esta semana",
    "Pelo ritmo de cada cliente (mediana entre as trocas, com 3+ trocas no histórico). "
    "Mandar uma mensagem antes que ele troque o óleo em outro lugar.",
)
oleo = consultar("""
    SELECT * FROM analise.clientes_troca_oleo
    WHERE situacao IN ('Esta semana', 'Atrasada')
    ORDER BY gasto_12m DESC
""")
oleo = oleo if perfil == "Todos" else oleo[oleo.perfil == perfil]
ticket_troca = consultar(
    "SELECT avg(valor_total) AS v FROM analise.ordens_concluidas WHERE servico = 'Troca de óleo'"
).v.iloc[0]
col1, col2 = st.columns(2)
col1.metric(
    "Clientes para chamar",
    formatar_numero(len(oleo)),
    f"{(oleo.situacao == 'Atrasada').sum()} já atrasados",
    delta_color="off",
    delta_arrow="off",
    border=True,
)
col2.metric(
    "Receita em jogo",
    formatar_moeda_curta(len(oleo) * ticket_troca),
    border=True,
    help="Clientes da lista x ticket médio de uma OS de troca de óleo.",
)
if oleo.empty:
    st.success("Ninguém com troca prevista neste perfil.")
else:
    st.dataframe(
        oleo.assign(
            Cliente=oleo.nome,
            Telefone=oleo.telefone.map(formatar_telefone),
            Perfil=oleo.perfil,
            Moto=oleo.moto_principal.fillna("—"),
            Situação=oleo.situacao,
            **{
                "Última troca": oleo.ultima_troca.map(formatar_data),
                "Previsão": oleo.proxima_troca.map(formatar_data),
                "Troca a cada": oleo.intervalo_dias.map(lambda d: f"{d} dias"),
            },
        )[
            [
                "Cliente",
                "Telefone",
                "Situação",
                "Previsão",
                "Última troca",
                "Troca a cada",
                "Perfil",
                "Moto",
            ]
        ],
        hide_index=True,
    )

# ---- Perfil x status ----
secao("Status dos clientes em cada perfil")
contagem = (
    clientes.groupby(["perfil", "status"])
    .size()
    .unstack(fill_value=0)
    .reindex(index=ordem_perfis, columns=list(STATUS), fill_value=0)
)
fig = go.Figure()
for status, cor in STATUS.items():
    fig.add_bar(
        y=contagem.index,
        x=contagem[status],
        name=status,
        orientation="h",
        marker={"color": cor},
        customdata=contagem[status],
        hovertemplate=(
            f"<b>%{{y}}</b><br>{status}: %{{customdata}} clientes (%{{x:.0f}}%)<extra></extra>"
        ),
    )
# barnorm="percent": cada perfil vira 100%, assim a frota (poucos clientes) também aparece
fig.update_layout(barmode="stack", barnorm="percent", bargap=0.35)
fig = eixo_de_categorias(aplicar_layout(fig, altura=240))
fig.update_xaxes(ticksuffix="%", range=[0, 100], dtick=25, tickangle=0)
tabela = contagem.reset_index().rename(columns={"perfil": "Perfil"})
tabela["Total"] = contagem.sum(axis=1).to_numpy()
gasto = clientes.groupby("perfil").gasto_12m.sum().reindex(ordem_perfis)
tabela["% do gasto 12m"] = (gasto / gasto.sum()).map(formatar_pct).to_numpy()
mostrar(fig, tabela)

secao(
    "Poucos clientes, muito dinheiro",
    "Quantos clientes há em cada perfil e quanto eles gastaram nos últimos 12 meses.",
)
qtd_perfil = clientes.perfil.value_counts().reindex(ordem_perfis, fill_value=0)
mostrar(
    roscas({"Clientes": qtd_perfil.to_dict(), "Gasto": gasto.astype(float).to_dict()}),
    pd.DataFrame(
        {
            "Perfil": ordem_perfis,
            "Clientes": qtd_perfil.map(formatar_numero).tolist(),
            "% dos clientes": (qtd_perfil / qtd_perfil.sum()).map(formatar_pct).tolist(),
            "Gasto 12 meses": gasto.map(formatar_moeda).tolist(),
            "% do gasto": (gasto / gasto.sum()).map(formatar_pct).tolist(),
        }
    ),
)
motoboys = clientes[clientes.perfil == "Motoboy"]
st.caption(
    f"Motoboys são {formatar_pct(len(motoboys) / len(clientes), 0)} dos clientes, mas fazem "
    f"{formatar_pct(motoboys.gasto_12m.sum() / clientes.gasto_12m.sum(), 0)} do gasto dos "
    "clientes cadastrados nos últimos 12 meses."
)

# ---- Frequência x gasto ----
secao(
    "Visitas × gasto de cada cliente",
    "Cada ponto é um cliente, nos 24 meses de histórico.",
)
pontos = clientes.assign(
    x=clientes.qtd_visitas,
    y=clientes.gasto_total.astype(float),
    texto=[
        f"<b>{nome}</b><br>{tipo} · {visitas} visitas<br>Gasto: {formatar_moeda(total)}"
        for nome, tipo, visitas, total in zip(
            clientes.nome, clientes.perfil, clientes.qtd_visitas, clientes.gasto_total, strict=True
        )
    ],
)
pontos = pontos[pontos.y > 0]  # a escala logarítmica não tem zero
fig = dispersao({p: pontos[pontos.perfil == p] for p in ordem_perfis}, log_y=True)
fig.update_yaxes(tickprefix="R$ ", tickformat=",.0f")
fig.update_xaxes(title="visitas")
resumo_visitas = (
    pontos.groupby("perfil")
    .agg(visitas=("x", "median"), gasto=("y", "median"), maior=("y", "max"))
    .reindex(ordem_perfis)
)
mostrar(
    fig,
    pd.DataFrame(
        {
            "Perfil": ordem_perfis,
            "Visitas (mediana)": resumo_visitas.visitas.map(formatar_numero).tolist(),
            "Gasto (mediana)": resumo_visitas.gasto.map(formatar_moeda).tolist(),
            "Maior gasto": resumo_visitas.maior.map(formatar_moeda).tolist(),
        }
    ),
)
st.caption(
    "O eixo do gasto é logarítmico: cada marca vale 10 vezes a anterior. Mediana = o cliente do "
    "meio da fila: metade gasta mais, metade gasta menos."
)

# ---- Intervalo entre visitas ----
secao(
    "De quanto em quanto tempo o cliente volta",
    "Clientes por intervalo médio entre visitas, em faixas de 10 dias (2+ visitas).",
)
LIMITE_DIAS = 200
com_intervalo = clientes[clientes.intervalo_medio_dias.notna()]
no_grafico = com_intervalo[com_intervalo.intervalo_medio_dias < LIMITE_DIAS]
fig = histograma(
    {p: no_grafico[no_grafico.perfil == p].intervalo_medio_dias.tolist() for p in ordem_perfis},
    inicio=0,
    fim=LIMITE_DIAS,
    passo=10,
    sufixo=" dias",
)
fig.update_xaxes(dtick=50)
faixa = (no_grafico.intervalo_medio_dias // 10 * 10).astype(int)
por_faixa = pd.crosstab(faixa, no_grafico.perfil).reindex(columns=ordem_perfis, fill_value=0)
por_faixa.insert(0, "Intervalo", [f"{f} a {f + 9} dias" for f in por_faixa.index])
mostrar(fig, por_faixa)
mediana = com_intervalo.groupby("perfil").intervalo_medio_dias.median()
st.caption(
    f"São dois públicos: motoboys voltam a cada {formatar_numero(mediana['Motoboy'])} dias e o uso "
    f"pessoal a cada {formatar_numero(mediana['Uso pessoal'])}. Foi essa diferença que permitiu "
    f"descobrir o perfil. {len(com_intervalo) - len(no_grafico)} clientes com intervalo de "
    f"{LIMITE_DIAS}+ dias ficam fora do gráfico."
)

# ---- Lista de retorno ----
secao(
    "Para ligar: clientes que começaram a sumir",
    "Pararam de vir no último ano, dos que mais gastavam para os que menos.",
)
lista = sumidos.sort_values("gasto_12m", ascending=False)
if lista.empty:
    st.success("Nenhum cliente sumido neste perfil.")
else:
    st.dataframe(
        lista.assign(
            Cliente=lista.nome,
            Perfil=lista.perfil,
            Status=lista.status,
            Telefone=lista.telefone.map(formatar_telefone),
            Moto=lista.moto_principal.fillna("—"),
            **{
                "Última visita": lista.ultima_visita.map(formatar_data),
                "Gasto 12 meses": lista.gasto_12m.map(formatar_moeda),
            },
        )[["Cliente", "Telefone", "Gasto 12 meses", "Perfil", "Status", "Última visita", "Moto"]],
        hide_index=True,
    )
    st.caption("Nomes e telefones fictícios.")

# ---- Melhores clientes ----
secao("Quem mais comprou nos últimos 12 meses")
top = filtrados.sort_values("gasto_12m", ascending=False).head(10)
st.dataframe(
    top.assign(
        Cliente=top.nome,
        Perfil=top.perfil,
        Visitas=top.qtd_visitas,
        **{
            "Gasto 12 meses": top.gasto_12m.map(formatar_moeda),
            "Vem a cada": top.intervalo_medio_dias.map(
                lambda d: "—" if pd.isna(d) else f"{formatar_numero(d)} dias"
            ),
        },
    )[["Cliente", "Gasto 12 meses", "Perfil", "Visitas", "Vem a cada"]],
    hide_index=True,
)
