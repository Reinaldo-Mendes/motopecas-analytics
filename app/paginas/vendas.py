"""Vendas e margem: evolução mensal, margem, descontos, formas de pagamento e sazonalidade."""

import pandas as pd
import streamlit as st

from componentes import agregar_trimestres, cabecalho, escolher_grafico, escolher_periodo, secao
from dados import calcular, consultar, referencia
from diagnostico import resumo_descontos, resumo_recebimentos, tem_oficina
from formatacao import (
    MESES_ABREV,
    descrever_historico,
    formatar_mes,
    formatar_moeda,
    formatar_moeda_curta,
    formatar_numero,
    formatar_pct,
    formatar_trimestre,
)
from graficos import (
    NEUTRO,
    SERIES,
    barras_horizontais,
    cascata,
    dispersao,
    linha,
    mapa_de_calor,
    mostrar,
    roscas,
)

cabecalho("Vendas e margem", "Quanto entra, quanto sobra e o que come a margem no caminho.")

periodo = escolher_periodo("periodo_vendas")
filtro_data = periodo.filtro("data")

fat = consultar(
    f"SELECT * FROM analise.faturamento_mensal WHERE {periodo.filtro_mes()} ORDER BY mes"
)
itens = consultar(f"SELECT * FROM analise.itens_vendidos WHERE {filtro_data}")
pedidos = consultar(f"""
    SELECT count(DISTINCT numero_pedido) AS qtd, sum(quantidade * preco_unitario) AS receita
    FROM limpo.vendas WHERE {filtro_data}
""").iloc[0]
mao = (
    consultar(f"""SELECT sum(valor_mao_obra) AS v FROM analise.ordens_concluidas
                    WHERE {periodo.filtro("data_abertura")}
                 """)
    .iloc[0]
    .v
)

receita_pecas = itens.receita.sum()
custo = itens.custo_total.sum()
col1, col2 = st.columns(2)
col1.metric(
    "Faturamento",
    formatar_moeda_curta(receita_pecas + mao),
    border=True,
    help="Peças (balcão + oficina) + mão de obra.",
)
col2.metric(
    "Lucro bruto",
    formatar_moeda_curta(receita_pecas + mao - custo),
    border=True,
    help="Faturamento menos o custo das peças.",
)
col1, col2 = st.columns(2)
col1.metric(
    "Margem das peças",
    formatar_pct((receita_pecas - custo) / receita_pecas),
    border=True,
    help="(Preço de venda - custo) / preço de venda.",
)
col2.metric(
    "Ticket médio no balcão",
    formatar_moeda(pedidos.receita / pedidos.qtd),
    border=True,
    help="Valor médio de cada pedido de balcão.",
)

# ---- Faturamento por categoria (a evolução mês a mês está na Visão geral) ----
secao(
    "Faturamento por categoria",
    "Peças (balcão + oficina) no período escolhido. A mão de obra não tem categoria e fica de "
    "fora.",
)
por_categoria = itens.groupby("categoria").receita.sum().astype(float)
por_categoria = por_categoria.sort_values(ascending=False)
participacao = por_categoria / por_categoria.sum()
fig = barras_horizontais(
    por_categoria.index.tolist(),
    por_categoria.tolist(),
    "Faturamento",
    textos=[
        f"{formatar_moeda_curta(v)} ({formatar_pct(p, 0)})"
        for v, p in zip(por_categoria, participacao, strict=True)
    ],
)
fig.update_layout(margin={"r": 130})  # rótulo com valor e % é mais largo que o normal
mostrar(
    fig,
    pd.DataFrame(
        {
            "Categoria": por_categoria.index,
            "Faturamento": por_categoria.map(formatar_moeda).to_numpy(),
            "% das peças": participacao.map(formatar_pct).to_numpy(),
        }
    ),
)
top3 = participacao.head(3)
if len(participacao) > 3:
    st.caption(
        f"{', '.join(top3.index[:-1])} e {top3.index[-1]} somam "
        f"{formatar_pct(top3.sum(), 0)} do faturamento de peças."
    )

if calcular("tem_oficina", tem_oficina):  # loja sem oficina: tudo vem do balcão
    secao("De onde vem o faturamento", "No período escolhido.")
    origem = itens.groupby("origem").receita.sum()
    partes = {
        "Peças no balcão": float(origem.get("Balcão", 0)),
        "Peças na oficina": float(origem.get("Oficina", 0)),
        "Mão de obra": float(mao),
    }
    total_partes = sum(partes.values())
    if escolher_grafico(["Pizza", "Barras"], "grafico_origem") == "Barras":
        fig = barras_horizontais(
            list(partes),
            list(partes.values()),
            "Faturamento",
            textos=[
                f"{formatar_moeda_curta(v)} ({formatar_pct(v / total_partes, 0)})"
                for v in partes.values()
            ],
        )
        fig.update_layout(margin={"r": 120})  # rótulo com valor e % é mais largo que o normal
    else:
        fig = roscas({formatar_moeda_curta(total_partes): partes}, formato="R$ %{value:,.0f}")
    mostrar(
        fig,
        pd.DataFrame(
            {
                "Origem": list(partes),
                "Faturamento": [formatar_moeda(v) for v in partes.values()],
                "% do total": [formatar_pct(v / total_partes) for v in partes.values()],
            }
        ),
    )

# ---- Cascata (sempre 12 meses) ----
secao(
    "Do preço cheio ao que sobra",
    "Últimos 12 meses. Não inclui salários, aluguel e impostos (não estão no sistema).",
)
resultado = consultar("SELECT * FROM analise.cascata_resultado").iloc[0].astype(float)
etapas = [
    ("Preço cheio", resultado.preco_cheio, True),
    ("Descontos", -resultado.descontos, False),
    ("Faturamento", resultado.faturamento, True),
    ("Custo das peças", -resultado.custo_pecas, False),
    ("Lucro bruto", resultado.lucro_bruto, True),
    ("Taxas de cartão e boleto", -resultado.taxas, False),
    ("Sobra", resultado.sobra, True),
]
mostrar(
    cascata(etapas, [formatar_moeda(v, 0) for _, v, _ in etapas]),
    pd.DataFrame(
        {
            "Etapa": [nome for nome, _, _ in etapas],
            "Valor": [formatar_moeda(v) for _, v, _ in etapas],
            "% do faturamento": [formatar_pct(v / resultado.faturamento) for _, v, _ in etapas],
        }
    ),
)
st.caption(
    f"De cada 100 reais faturados, sobram {resultado.sobra / resultado.faturamento * 100:.0f} "
    "para pagar as despesas fixas. As taxas são estimadas e somam crédito, débito e boleto; "
    "o detalhe de cada forma, incluindo a taxa do crédito citada na Visão geral, está em "
    "“Quanto custa receber”, mais abaixo."
)


# nos períodos longos, por trimestre: 60 pontos mensais viram um serrote ilegível no celular
fat_margem = agregar_trimestres(fat) if periodo.trimestral else fat
formatar_periodo = formatar_trimestre if periodo.trimestral else formatar_mes
unidade = "Trimestre" if periodo.trimestral else "Mês"
secao(f"Margem das peças por {unidade.lower()}", f"Só {unidade.lower()}s completos.")
completos = fat_margem[fat_margem.mes_completo]
margens = completos.margem_pecas_pct * 100
fig = linha(
    [formatar_periodo(m) for m in completos.mes],
    margens.tolist(),
    "Margem",
    formato_y=",.0f",
    sufixo="%",
    rotulo_final=formatar_pct(completos.margem_pecas_pct.iloc[-1]),
)
# Folga de 2 p.p. (pontos percentuais) em volta: um eixo justo demais faz 1 p.p. parecer queda
fig.update_yaxes(range=[margens.min() - 2, margens.max() + 2], dtick=1)
mostrar(
    fig,
    completos.assign(
        **{unidade: [formatar_periodo(m) for m in completos.mes]},
        Margem=completos.margem_pecas_pct.map(formatar_pct),
    )[[unidade, "Margem"]],
)
if len(completos) > 1:
    inicio, fim = completos.iloc[0], completos.iloc[-1]
    pp = (fim.margem_pecas_pct - inicio.margem_pecas_pct) * 100
    st.caption(
        f"De {formatar_periodo(inicio.mes)} a {formatar_periodo(fim.mes)}, a margem foi de "
        f"{formatar_pct(inicio.margem_pecas_pct)} para {formatar_pct(fim.margem_pecas_pct)} "
        f"({'+' if pp >= 0 else '-'}{formatar_numero(abs(pp), 1)} p.p., pontos percentuais). "
        f"O eixo vai só de {formatar_numero(margens.min() - 2)}% a "
        f"{formatar_numero(margens.max() + 2)}%, então a oscilação parece maior do que é."
    )

# ---- Margem por categoria ----
secao("Margem por categoria")
categorias = itens.groupby("categoria", as_index=False).agg(
    receita=("receita", "sum"), custo=("custo_total", "sum")
)
categorias["margem_pct"] = (categorias.receita - categorias.custo) / categorias.receita
categorias["participacao"] = categorias.receita / categorias.receita.sum()
categorias = categorias.sort_values("margem_pct", ascending=False)
mostrar(
    barras_horizontais(
        categorias.categoria.tolist(),
        (categorias.margem_pct * 100).tolist(),
        "Margem",
        formato="%{x:,.1f}%",
        textos=[formatar_pct(m) for m in categorias.margem_pct],
    ),
    categorias.assign(
        Categoria=categorias.categoria,
        Receita=categorias.receita.map(formatar_moeda),
        Margem=categorias.margem_pct.map(formatar_pct),
        **{"% da receita": categorias.participacao.map(formatar_pct)},
    )[["Categoria", "Receita", "% da receita", "Margem"]],
)
maior = categorias.sort_values("receita", ascending=False).iloc[0]
st.caption(
    f"{maior.categoria} responde por {formatar_pct(maior.participacao, 0)} da receita com margem "
    f"de {formatar_pct(maior.margem_pct, 0)}. Revisar preço ou fornecedor dessa categoria "
    "mexe mais no lucro do que qualquer outra."
)

# ---- Giro x margem (sempre 12 meses) ----
secao(
    "Giro × margem de cada item",
    "Últimos 12 meses. Cada ponto é um SKU (Stock Keeping Unit, o código do item). "
    "Quanto mais à direita, mais vende; quanto mais alto, mais margem deixa.",
)
skus = consultar("SELECT * FROM analise.estoque WHERE receita_12m > 0")
skus["margem_pct"] = skus.margem_12m.astype(float) / skus.receita_12m.astype(float)
margem_media = float(skus.margem_12m.sum() / skus.receita_12m.sum())
skus = skus.assign(
    x=skus.receita_12m.astype(float),
    y=skus.margem_pct * 100,
    texto=[
        f"<b>{d}</b><br>Receita: {formatar_moeda(r)}<br>Margem: {formatar_pct(m)}"
        for d, r, m in zip(skus.descricao, skus.receita_12m, skus.margem_pct, strict=True)
    ],
)
revisar = (skus.classe_abc == "A") & (skus.margem_pct < margem_media)
fig = dispersao(
    {"Demais itens": skus[~revisar], "Curva A com margem abaixo da média": skus[revisar]},
    cores=[NEUTRO, SERIES[1]],
    log_x=True,
)
fig.add_hline(y=margem_media * 100, line={"color": NEUTRO, "width": 1, "dash": "dot"})
fig.update_xaxes(tickprefix="R$ ", tickformat=",.0f")
fig.update_yaxes(ticksuffix="%", rangemode="tozero")
lista_revisar = skus[revisar].sort_values("receita_12m", ascending=False)
mostrar(
    fig,
    lista_revisar.assign(
        Item=lista_revisar.descricao,
        Categoria=lista_revisar.categoria,
        Margem=lista_revisar.margem_pct.map(formatar_pct),
        **{"Receita 12 meses": lista_revisar.receita_12m.map(formatar_moeda)},
    )[["Item", "Categoria", "Receita 12 meses", "Margem"]],
)
st.caption(
    f"Linha pontilhada: margem média ({formatar_pct(margem_media)}). Os {revisar.sum()} itens em "
    f"laranja fazem {formatar_pct(skus[revisar].x.sum() / skus.x.sum(), 0)} da receita e deixam "
    "menos que a média: são os primeiros a renegociar com o fornecedor. "
    "O eixo da receita é logarítmico: cada marca vale 10 vezes a anterior."
)

# ---- Descontos (sempre 12 meses) ----
secao(
    "Descontos no balcão",
    "Últimos 12 meses. Na oficina o sistema não registra desconto, por isso ela fica de fora.",
)
desconto = calcular("resumo_descontos", resumo_descontos)
col1, col2 = st.columns(2)
col1.metric(
    "Desconto dado",
    formatar_moeda_curta(desconto["valor_desconto"]),
    border=True,
    help="Diferença entre o preço de tabela e o preço cobrado, somada em 12 meses.",
)
col2.metric(
    "Pedidos com desconto",
    formatar_pct(desconto["pedidos_com_desconto_pct"], 0),
    border=True,
)
por_perfil = consultar("SELECT * FROM analise.descontos_por_perfil ORDER BY perfil")
mostrar(
    barras_horizontais(
        por_perfil.perfil.tolist(),
        (por_perfil.pedidos_com_desconto_pct * 100).tolist(),
        "Pedidos com desconto",
        formato="%{x:.0f}%",
        textos=[formatar_pct(v, 0) for v in por_perfil.pedidos_com_desconto_pct],
    ),
    por_perfil.assign(
        Perfil=por_perfil.perfil,
        Pedidos=por_perfil.qtd_pedidos.map(formatar_numero),
        **{
            "Com desconto": por_perfil.pedidos_com_desconto_pct.map(formatar_pct),
            "Desconto dado": por_perfil.valor_desconto.map(formatar_moeda),
            "Ticket com desconto": por_perfil.ticket_com_desconto.map(formatar_moeda),
            "Ticket sem desconto": por_perfil.ticket_sem_desconto.map(formatar_moeda),
        },
    )[
        [
            "Perfil",
            "Pedidos",
            "Com desconto",
            "Desconto dado",
            "Ticket com desconto",
            "Ticket sem desconto",
        ]
    ],
)
if desconto["ticket_com_desconto"] is None:  # dados enviados sem a coluna de desconto
    st.caption("Nenhum pedido com desconto registrado nos últimos 12 meses.")
else:
    st.caption(
        "A mesma fatia de pedidos recebe desconto em todo tipo de cliente, e o pedido com "
        f"desconto não é maior ({formatar_moeda(desconto['ticket_com_desconto'])} contra "
        f"{formatar_moeda(desconto['ticket_sem_desconto'] or 0)}). Ou seja: o desconto não segue "
        "critério e não está comprando venda maior. Uma regra simples (só no PIX, ou só acima "
        "de um valor) devolve parte desse dinheiro."
    )

# ---- Formas de pagamento (sempre 12 meses) ----
secao(
    "Quanto custa receber",
    "Últimos 12 meses, balcão + oficina. As taxas são estimativas: troque pelas do contrato.",
)
recebimentos = consultar("SELECT * FROM analise.recebimentos")
# forma de pagamento sem premissa de taxa (ex.: "Não informado" nos dados enviados) custa 0
recebimentos["custo_estimado"] = recebimentos.custo_estimado.fillna(0)
pagamento = calcular("resumo_recebimentos", resumo_recebimentos)
col1, col2 = st.columns(2)
col1.metric(
    "Custo estimado das taxas",
    formatar_moeda_curta(pagamento["custo_total"] or 0),
    border=True,
    help="Maquininha (débito e crédito) e tarifa de boleto, pelas premissas da tabela.",
)
col2.metric(
    "Só o cartão de crédito",
    formatar_moeda_curta(pagamento["custo_credito"] or 0),
    f"{formatar_pct(pagamento['participacao_credito'] or 0, 0)} do faturamento",
    delta_color="off",
    delta_arrow="off",
    border=True,
)
if escolher_grafico(["Barras", "Pizza"], "grafico_pagamento") == "Pizza":
    fig = roscas(
        {
            formatar_moeda_curta(recebimentos.faturamento.sum()): dict(
                zip(
                    recebimentos.forma_pagamento,
                    recebimentos.faturamento.astype(float),
                    strict=True,
                )
            )
        },
        formato="R$ %{value:,.0f}",
    )
else:
    fig = barras_horizontais(
        recebimentos.forma_pagamento.tolist(),
        (recebimentos.participacao * 100).tolist(),
        "Participação no faturamento",
        formato="%{x:.0f}%",
        textos=[
            f"{formatar_pct(p, 0)} · taxa {formatar_moeda_curta(c)}"
            for p, c in zip(recebimentos.participacao, recebimentos.custo_estimado, strict=True)
        ],
    )
mostrar(
    fig,
    recebimentos.assign(
        Forma=recebimentos.forma_pagamento,
        Documentos=recebimentos.qtd_documentos.map(formatar_numero),
        Faturamento=recebimentos.faturamento.map(formatar_moeda),
        **{
            "% do faturamento": recebimentos.participacao.map(formatar_pct),
            "Taxa (premissa)": [
                formatar_moeda(f) + " por boleto" if f else ("—" if pd.isna(p) else formatar_pct(p))
                for p, f in zip(recebimentos.taxa_pct, recebimentos.taxa_fixa, strict=True)
            ],
            "Custo estimado": recebimentos.custo_estimado.map(formatar_moeda),
        },
    )[
        [
            "Forma",
            "Documentos",
            "Faturamento",
            "% do faturamento",
            "Taxa (premissa)",
            "Custo estimado",
        ]
    ],
)

# ---- Sazonalidade ----
ref = referencia()
secao(
    "Quando cada categoria vende mais",
    "Venda por dia aberto contra a média da própria categoria, em todo o histórico: "
    f"{descrever_historico(ref.data_inicial, ref.data_referencia)}.",
)
sazonal = consultar("SELECT * FROM analise.sazonalidade_categoria")
# pivot: cada mês vira uma coluna (como um Map<Categoria, Map<Mes, Valor>> em Java)
matriz = sazonal.pivot(index="categoria", columns="mes_ano", values="variacao").astype(float) * 100
matriz = matriz.reindex(columns=range(1, 13))
matriz.columns = MESES_ABREV
if escolher_grafico(["Mapa de calor", "Linhas"], "grafico_sazonalidade") == "Linhas":
    escolhida = st.selectbox("Categoria", matriz.index.tolist(), key="categoria_sazonalidade")
    fig = linha(
        MESES_ABREV, matriz.loc[escolhida].tolist(), escolhida, formato_y="+,.0f", sufixo="%"
    )
    fig.add_hline(y=0, line={"color": NEUTRO, "width": 1, "dash": "dot"})  # 0 = a média
    # mesma escala em todas: ao trocar de categoria, dá para comparar a altura das linhas
    fig.update_yaxes(range=[matriz.min().min() - 10, matriz.max().max() + 10])
    explicacao = "Linha pontilhada = média da categoria. A escala é a mesma em todas."
else:
    fig = mapa_de_calor(matriz, "%{z:+.0f}% em relação à média", divergente=True, limite=40)
    explicacao = (
        "Azul = acima da média; vermelho = abaixo. A cor é máxima a partir de 40% de diferença."
    )
mostrar(
    fig,
    matriz.map(lambda v: f"{v:+.0f}%").rename_axis("Categoria").reset_index(),
)
pico = sazonal.loc[sazonal.variacao.idxmax()]
st.caption(
    f"{explicacao} "
    f"O maior pico é de {pico.categoria.lower()} em {MESES_ABREV[int(pico.mes_ano) - 1]}: "
    f"{formatar_pct(pico.variacao, 0)} acima da média da categoria."
)

secao("Pneus: efeito da época de chuva")
pneus = consultar("""
    SELECT month(data) AS mes, sum(receita) / count(DISTINCT date_trunc('month', data)) AS media
    FROM analise.itens_vendidos
    WHERE categoria = 'Pneus e câmaras'
    GROUP BY 1 ORDER BY 1
""")
chuva = pneus.mes.isin([11, 12, 1, 2, 3])
fig = barras_horizontais(
    [MESES_ABREV[m - 1] for m in pneus.mes],
    pneus.media.tolist(),
    "Média mensal",
    textos=[formatar_moeda_curta(v) for v in pneus.media],
    cores=[SERIES[0] if c else NEUTRO for c in chuva],
)
mostrar(
    fig,
    pneus.assign(
        Mês=[MESES_ABREV[m - 1] for m in pneus.mes],
        Época=chuva.map({True: "Chuva", False: "Seca"}),
        **{"Receita média": pneus.media.map(formatar_moeda)},
    )[["Mês", "Época", "Receita média"]],
)
fator = pneus.media[chuva].mean() / pneus.media[~chuva].mean() - 1
st.caption(
    f"Em azul, a época de chuva (nov a mar): a venda de pneus sobe {formatar_pct(fator, 0)} em "
    "relação à seca. Vale reforçar o estoque de pneus a partir de outubro."
)
