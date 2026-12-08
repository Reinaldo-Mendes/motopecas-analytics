"""Clientes: troca de óleo prevista, perfil, segmentos RFM, quem sumiu e quem compra."""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from componentes import cabecalho, escolher_grafico, secao
from dados import banco_enviado, configuracao, consultar, referencia
from formatacao import (
    contar_meses,
    descrever_meses,
    formatar_data,
    formatar_mes,
    formatar_moeda,
    formatar_moeda_curta,
    formatar_numero,
    formatar_pct,
    formatar_telefone,
)
from graficos import (
    NEUTRO,
    SERIES,
    STATUS,
    aplicar_layout,
    barras_horizontais,
    dispersao,
    eixo_de_categorias,
    histograma,
    mapa_de_calor,
    mostrar,
    roscas,
)

cabecalho(
    "Clientes",
    "O sistema da loja não registra se o cliente é motoboy: o perfil foi descoberto pela "
    "frequência de visitas (a cada ~30 dias = motoboy; empresa ou 3+ motos = frota).",
)

clientes = consultar("SELECT * FROM analise.clientes_perfil WHERE perfil <> 'Sem compras'")
if clientes.empty:  # dados enviados sem o código do cliente nas vendas e nas OS
    st.info(
        "Nenhuma venda ou OS está ligada a um cliente cadastrado, então não há o que mostrar "
        "aqui. Para ver esta página, ligue a coluna id_cliente de Vendas (ou das Ordens de "
        "serviço) na página Seus dados.",
        icon=":material/info:",
    )
    st.stop()
ordem_perfis = ["Motoboy", "Uso pessoal", "Frota"]

perfil = st.segmented_control("Perfil", ["Todos", *ordem_perfis], default="Todos") or "Todos"
filtrados = clientes if perfil == "Todos" else clientes[clientes.perfil == perfil]
rfm = consultar("SELECT * FROM analise.clientes_rfm")
rfm = rfm if perfil == "Todos" else rfm[rfm.perfil == perfil]

# "Sumindo" é um conceito só no painel todo (definido em 12_metricas_rfm.sql)
sumidos = rfm[rfm.sumindo]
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
    "Clientes sumindo",
    formatar_numero(len(sumidos)),
    border=True,
    help="Passaram do dobro do tempo em que costumavam voltar, com a última visita há menos "
    "de 1 ano. Quem não vem há mais de 1 ano está em 'Perdidos' e fica fora desta conta.",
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
# mesma janela das notas F e M do RFM (src/config.py), em meses
janela_rfm = descrever_meses(round(configuracao().dias_rfm * 12 / 365))
secao(
    "Visitas × gasto de cada cliente",
    f"Cada ponto é um cliente, com as visitas e o gasto dos últimos {janela_rfm} (a mesma "
    "janela das notas F e M, mais abaixo).",
)
pontos = clientes.assign(
    x=clientes.qtd_visitas_rfm,
    y=clientes.gasto_rfm.astype(float),
    texto=[
        f"<b>{nome}</b><br>{tipo} · {visitas} visitas<br>Gasto: {formatar_moeda(total)}"
        for nome, tipo, visitas, total in zip(
            clientes.nome,
            clientes.perfil,
            clientes.qtd_visitas_rfm,
            clientes.gasto_rfm,
            strict=True,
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
fora = f"{len(com_intervalo) - len(no_grafico)} clientes com intervalo de {LIMITE_DIAS}+ dias "
if {"Motoboy", "Uso pessoal"} <= set(mediana.index):  # com poucos meses, pode faltar um perfil
    st.caption(
        f"São dois públicos: motoboys voltam a cada {formatar_numero(mediana['Motoboy'])} dias e "
        f"o uso pessoal a cada {formatar_numero(mediana['Uso pessoal'])}. Foi essa diferença que "
        f"permitiu descobrir o perfil. {fora}ficam fora do gráfico."
    )
else:
    st.caption(f"{fora}ficam fora do gráfico.")

# ---- RFM: segmentos ----
secao(
    "Segmentos RFM: quem vale mais e quem está sumindo",
    "RFM = Recência, Frequência e valor Monetário. Cada cliente ganha uma nota de 1 a 5 em cada "
    "letra, e a combinação define o segmento e o que fazer com ele.",
)
segmentos = consultar("SELECT * FROM analise.segmentos_rfm ORDER BY prioridade")
SUMINDO = segmentos.segmento[segmentos.sumindo].tolist()
por_segmento = (
    rfm.groupby("segmento")
    .agg(clientes=("id_cliente", "size"), gasto=("gasto_12m", "sum"))
    .reindex(segmentos.segmento, fill_value=0)
)
por_segmento["gasto"] = por_segmento.gasto.astype(float)

visao = escolher_grafico(["Segmentos", "Grade R × F"], "grafico_rfm")
if visao == "Segmentos":
    fig = barras_horizontais(
        por_segmento.index.tolist(),
        por_segmento.clientes.tolist(),
        "Clientes",
        formato="%{x} clientes",
        textos=[
            f"{formatar_numero(n)} · {formatar_moeda_curta(g)}"
            for n, g in zip(por_segmento.clientes, por_segmento.gasto, strict=True)
        ],
        # laranja = sumindo; cinza = perdidos (não vêm há mais de 1 ano); azul = o resto
        cores=[
            SERIES[1] if s in SUMINDO else NEUTRO if s == "Perdidos" else SERIES[0]
            for s in por_segmento.index
        ],
    )
    fig.update_layout(margin={"r": 130})  # o texto "415 · R$ 168,9 mil" é mais longo
    legenda_rfm = (
        "Na ponta da barra: clientes · gasto nos últimos 12 meses. Em laranja, os "
        f"{formatar_numero(len(sumidos))} clientes sumindo ({', '.join(SUMINDO)}). "
        "Em cinza, os Perdidos: não vêm há mais de 1 ano."
    )
else:
    grade = (
        pd.crosstab(rfm.nota_r, rfm.nota_f)
        .reindex(index=[5, 4, 3, 2, 1], columns=[1, 2, 3, 4, 5], fill_value=0)
        .rename(index=lambda r: f"R{r}", columns=lambda f: f"F{f}")
    )
    fig = mapa_de_calor(grade, "%{z} clientes", textos=grade)
    fig.update_xaxes(title="F: frequência (5 = vem mais)")
    fig.update_yaxes(title="R: recência (5 = no ritmo)")
    legenda_rfm = (
        "Cada célula conta os clientes com aquela nota de recência e de frequência. O canto de "
        "baixo à direita (R1 e R2 com F4 e F5) é quem vinha muito e parou."
    )
mostrar(
    fig,
    pd.DataFrame(
        {
            "Segmento": por_segmento.index,
            "Clientes": por_segmento.clientes.map(formatar_numero).to_numpy(),
            "Gasto 12 meses": por_segmento.gasto.map(formatar_moeda).to_numpy(),
            "O que fazer": segmentos.acao.to_numpy(),
        }
    ),
)
st.caption(legenda_rfm)
with st.expander("Como as notas são calculadas"):
    st.markdown(
        "- **R (recência)** compara o tempo sem vir com o intervalo habitual **de cada "
        "cliente**: 60 dias sem aparecer é normal para quem usa a moto no fim de semana, mas "
        "grave para um motoboy. 5 = dentro do ritmo; 4 = até 1,5x; 3 = até 2x; 2 = até 4x; "
        "1 = mais que isso.\n"
        "- **F (frequência)** e **M (valor monetário)**: visitas e gasto nos "
        f"últimos {janela_rfm} (e não no histórico todo, que favoreceria o cliente mais "
        "antigo), com a posição do cliente entre todos em 5 faixas iguais (5 = os 20% maiores).\n"
        "- **Segmento**: R 1 ou 2 sem vir há mais de 1 ano = *Perdidos*; R 1 ou 2 com F e M "
        "altos = *Não pode perder*; R 2 = *Esfriando*; R 1 = *Quase perdidos*; R 4+ com F e M "
        "4+ = *Campeões*; primeira visita há menos de 90 dias = *Novos*; média de F e M 3+ = "
        "*Fiéis*; o resto = *Ocasionais*.\n"
        "- **Clientes sumindo** = *Não pode perder* + *Esfriando* + *Quase perdidos*: é o "
        "mesmo número que aparece na Visão geral e no topo desta página.\n"
        "- O **código RFM** junta as três notas: 255 = sumindo, mas vinha muito e gastava bem."
    )

# ---- Lista de retorno ----
secao(
    "Para ligar: os clientes sumindo",
    "Primeiro os que a loja não pode perder, depois os que estão esfriando e os quase "
    "perdidos; dentro de cada grupo, de quem mais gastava para quem menos.",
)
lista = sumidos.sort_values(["prioridade", "gasto_12m"], ascending=[True, False])
if lista.empty:
    st.success("Nenhum cliente sumido neste perfil.")
else:
    valiosos = lista[lista.segmento == "Não pode perder"]
    col1, col2 = st.columns(2)
    col1.metric(
        "Não pode perder",
        formatar_numero(len(valiosos)),
        border=True,
        help="Vinham muito e gastavam bem (F e M altos), mas pararam de vir.",
    )
    col2.metric(
        "Gasto deles em 12 meses",
        formatar_moeda_curta(valiosos.gasto_12m.sum()),
        border=True,
    )
    # a ação é a mesma para todo o segmento: fica acima da tabela, e não repetida em cada linha
    acoes = lista.drop_duplicates("segmento")[["segmento", "acao"]]
    st.markdown("\n".join(f"- **{s}:** {a}" for s, a in acoes.itertuples(index=False)))
    st.dataframe(
        lista.assign(
            Cliente=lista.nome,
            Telefone=lista.telefone.map(formatar_telefone),
            Segmento=lista.segmento,
            RFM=lista.codigo_rfm,
            Moto=lista.moto_principal.fillna("—"),
            **{
                "Dias sem vir": lista.dias_desde_ultima_visita,
                "Atraso": [f"{formatar_numero(a, 1)}×" for a in lista.atraso],
                "Gasto 12 meses": lista.gasto_12m.map(formatar_moeda),
                "Última visita": lista.ultima_visita.map(formatar_data),
            },
        )[
            [
                "Cliente",
                "Telefone",
                "Segmento",
                "Dias sem vir",
                "Atraso",
                "Gasto 12 meses",
                "RFM",
                "Última visita",
                "Moto",
            ]
        ],
        hide_index=True,
        # larguras fixas: telefone e segmento aparecem inteiros, também no celular
        column_config={
            "Cliente": st.column_config.TextColumn(width=170),
            "Telefone": st.column_config.TextColumn(width=130),
            "Segmento": st.column_config.TextColumn(width=130),
            "Dias sem vir": st.column_config.NumberColumn(width=90),
            "Atraso": st.column_config.TextColumn(
                width=65,
                help="Quantas vezes o intervalo habitual do cliente: 2× = já devia ter vindo "
                "duas vezes.",
            ),
        },
    )
    if banco_enviado() is None:
        st.caption("Nomes e telefones fictícios.")

# ---- Melhores clientes ----
ref = referencia()
historico = descrever_meses(contar_meses(ref.data_inicial, ref.data_referencia))
visitas = f"Visitas ({historico})"
secao(
    "Quem mais comprou nos últimos 12 meses",
    "Ordem pelo gasto em 12 meses. As visitas e o intervalo entre elas contam todo o "
    f"histórico ({historico}); frota conta uma visita por dia, não por moto.",
)
top = filtrados.sort_values("gasto_12m", ascending=False).head(10)
st.dataframe(
    top.assign(
        Cliente=top.nome,
        Perfil=top.perfil,
        **{
            "Cliente desde": top.cliente_desde,
            visitas: top.qtd_visitas,
            "Gasto 12 meses": top.gasto_12m.map(formatar_moeda),
            "Vem a cada": top.intervalo_medio_dias.map(
                lambda d: "—" if pd.isna(d) else f"{formatar_numero(d)} dias"
            ),
        },
    )[["Cliente", "Gasto 12 meses", "Perfil", "Cliente desde", visitas, "Vem a cada"]],
    hide_index=True,
)
st.caption(
    "Cliente desde = mês da primeira compra no balcão ou da primeira OS concluída; "
    f"“{formatar_mes(ref.data_inicial)} ou antes” quando ela cai no primeiro mês do "
    "histórico, porque o cliente pode ser mais antigo que os dados."
)
