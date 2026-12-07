"""Estoque: dinheiro parado, itens em falta, o que repor e a curva ABC."""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from componentes import cabecalho, escolher_grafico, secao
from dados import calcular, consultar, referencia
from diagnostico import tem_oficina
from formatacao import (
    formatar_data,
    formatar_moeda,
    formatar_moeda_curta,
    formatar_numero,
    formatar_pct,
)
from graficos import (
    SERIES,
    URGENCIA,
    aplicar_layout,
    barras_agrupadas,
    barras_horizontais,
    mostrar,
    treemap,
)

cabecalho("Estoque", "Dinheiro parado, itens em falta, o que comprar e a curva ABC.")

estoque_todo = consultar("SELECT * FROM analise.estoque")

# ---- Filtro (um só, no topo, vale para a página inteira) ----
categorias = ["Todas", *sorted(estoque_todo.categoria.unique())]
categoria = st.pills("Categoria", categorias, default="Todas") or "Todas"
estoque = (
    estoque_todo if categoria == "Todas" else estoque_todo[estoque_todo.categoria == categoria]
)

sem_giro = estoque[estoque.situacao == "Sem giro"]
em_falta = estoque[estoque.situacao == "Em falta"]
repor = estoque[estoque.situacao == "Repor"]

col1, col2 = st.columns(2)
col1.metric(
    "Valor em estoque",
    formatar_moeda_curta(estoque.valor_estoque.sum()),
    border=True,
    help="Quantidade em estoque x custo de cada item.",
)
col2.metric(
    "Parado há 6+ meses",
    formatar_moeda_curta(sem_giro.valor_estoque.sum()),
    f"{len(sem_giro)} itens",
    delta_color="off",
    delta_arrow="off",  # é só uma contagem, não uma alta
    border=True,
    help="Itens com estoque que não vendem há 180 dias ou mais.",
)
col1, col2 = st.columns(2)
col1.metric(
    "Em falta",
    f"{len(em_falta)} itens",
    f"{(em_falta.classe_abc == 'A').sum()} da curva A",
    delta_color="off",
    delta_arrow="off",
    border=True,
    help="Estoque zerado, mas o item vendeu nos últimos 90 dias.",
)
col2.metric(
    "Abaixo do mínimo",
    f"{len(repor)} itens",
    border=True,
    help="Estoque abaixo do mínimo cadastrado e com saída recente.",
)

# ---- Mapa do estoque (treemap) ----
secao(
    "Mapa do dinheiro em estoque",
    "Área = valor a preço de custo. Toque numa categoria ou situação para ver os itens.",
)
CORES_SITUACAO = {"Ok": SERIES[0], "Sem giro": SERIES[1], "Repor": SERIES[2]}
FUNDO_GRUPO = "#5f6672"  # cinza das molduras; o texto branco precisa ser legível
PEQUENA = 0.07  # categoria com menos de 7% do valor vai para "Outras": o bloco ficaria ilegível
com_valor = estoque[estoque.valor_estoque > 0]
com_valor = com_valor.assign(valor=com_valor.valor_estoque.astype(float))
fatia = com_valor.groupby("categoria").valor.sum() / com_valor.valor.sum()
pequenas = fatia[fatia < PEQUENA].index
grupo_mapa = com_valor.categoria.where(~com_valor.categoria.isin(pequenas), "Outras")
if len(pequenas) < 2:  # "Outras" com uma categoria só não ajuda: mantém o nome dela
    grupo_mapa = com_valor.categoria
# O treemap recebe uma linha por bloco: raiz -> categoria -> situação -> item
blocos = [("loja", "Estoque", "", com_valor.valor.sum(), FUNDO_GRUPO)]
for cat, grupo in com_valor.groupby(grupo_mapa):
    blocos.append((cat, cat, "loja", grupo.valor.sum(), FUNDO_GRUPO))
    for sit, itens_sit in grupo.groupby("situacao"):
        chave, cor = f"{cat}/{sit}", CORES_SITUACAO[sit]
        blocos.append((chave, sit, cat, itens_sit.valor.sum(), cor))
        blocos += [
            (f"{chave}/{i.sku}", i.descricao, chave, i.valor, cor) for i in itens_sit.itertuples()
        ]
ids, nomes, pais, valores, cores = (list(c) for c in zip(*blocos, strict=True))
mapa = com_valor.pivot_table(
    index="categoria", columns="situacao", values="valor", aggfunc="sum", fill_value=0
)
mostrar(
    treemap(ids, nomes, pais, valores, cores, [formatar_moeda_curta(v) for v in valores]),
    mapa.assign(Total=mapa.sum(axis=1))
    .sort_values("Total", ascending=False)
    .map(formatar_moeda)
    .rename_axis("Categoria")
    .reset_index(),
)
st.caption(
    "Azul = ok; laranja = sem giro há 6+ meses; verde-água = abaixo do mínimo (repor). "
    + (f"Outras = {', '.join(sorted(pequenas))}. " if len(pequenas) >= 2 else "")
    + "Bloco pequeno demais fica sem texto: toque nele ou veja a tabela."
)

# ---- Dinheiro parado por categoria ----
secao("Onde está o dinheiro parado")
por_categoria = (
    sem_giro.groupby("categoria", as_index=False)
    .agg(valor=("valor_estoque", "sum"), itens=("sku", "count"))
    .sort_values("valor", ascending=False)
)
if por_categoria.empty:
    st.info("Nenhum item sem giro nesta categoria.")
else:
    # laranja = sem giro, a mesma cor do mapa acima
    fig = barras_horizontais(
        por_categoria.categoria.tolist(),
        por_categoria.valor.tolist(),
        "Valor parado",
        textos=[formatar_moeda_curta(v) for v in por_categoria.valor],
        cores=[SERIES[1]] * len(por_categoria),
    )
    mostrar(
        fig,
        por_categoria.assign(
            Categoria=por_categoria.categoria,
            Itens=por_categoria.itens,
            **{"Valor parado": por_categoria.valor.map(formatar_moeda)},
        )[["Categoria", "Itens", "Valor parado"]],
    )

    st.markdown("**Itens sem giro, do maior valor parado para o menor**")
    lista = sem_giro.sort_values("valor_estoque", ascending=False)
    ref = referencia()
    dias_historico = (ref.data_referencia - ref.data_inicial).days

    def texto_dias(dias: int, ultima_venda) -> str:
        """Nunca vendeu desde o início do histórico: não dá para dizer há quantos dias."""
        if pd.isna(ultima_venda) and dias >= dias_historico:
            return "sem venda no período"
        return formatar_numero(dias)

    st.dataframe(
        lista.assign(
            Item=lista.descricao,
            Estoque=lista.estoque_atual,
            **{
                "Valor parado": lista.valor_estoque.map(formatar_moeda),
                "Dias sem vender": [
                    texto_dias(d, u)
                    for d, u in zip(lista.dias_sem_venda, lista.ultima_saida, strict=True)
                ],
                "Última venda": lista.ultima_saida.map(
                    lambda d: formatar_data(d) or "nunca vendeu"
                ),
            },
        )[["Item", "Valor parado", "Dias sem vender", "Estoque", "Última venda"]],
        hide_index=True,
        # largura fixa: "sem venda no período" cabe inteiro
        column_config={"Dias sem vender": st.column_config.TextColumn(width=160)},
    )
    st.caption(
        f"Sem venda no período = não vendeu nenhuma vez desde {formatar_data(ref.data_inicial)}, "
        "o início do histórico. Sugestão: promoção, kit com itens que giram ou devolução ao "
        "fornecedor."
    )

if calcular("tem_oficina", tem_oficina):  # compara com as motos da oficina: sem OS, não há
    # ---- Estoque x motos atendidas (loja toda) ----
    secao(
        "Estoque × motos que a oficina atende",
        "Peças específicas de cada moto (loja toda). Barras desiguais = compra fora do perfil.",
    )
    motos = consultar("SELECT * FROM analise.estoque_por_moto")
    rotulos_moto = [m.split(" ", 1)[1] for m in motos.moto]
    mostrar(
        barras_agrupadas(
            rotulos_moto,
            {
                "% das OS (12 meses)": (motos.participacao_os * 100).tolist(),
                "% do estoque parado": (motos.participacao_parado * 100).tolist(),
            },
        ),
        motos.assign(
            Moto=motos.moto,
            **{
                "% das OS": motos.participacao_os.map(formatar_pct),
                "% do estoque parado": motos.participacao_parado.map(formatar_pct),
                "Valor parado": motos.valor_parado.map(formatar_moeda),
                "Parado / estoque da moto": motos.parado_pct.map(formatar_pct),
            },
        )[["Moto", "% das OS", "% do estoque parado", "Valor parado", "Parado / estoque da moto"]],
    )
    raras = motos.nsmallest(2, "participacao_os")
    st.caption(
        f"{' e '.join(m.split(' ', 1)[1] for m in raras.moto)} somam "
        f"{formatar_pct(raras.participacao_os.sum(), 0)} das OS, mas "
        f"{formatar_pct(raras.participacao_parado.sum(), 0)} do estoque parado. Para motos que "
        "aparecem pouco, vale manter só o básico e comprar o resto sob encomenda."
    )

# ---- O que comprar ----
secao("O que comprar agora")
comprar = estoque[estoque.situacao.isin(["Em falta", "Repor"])].sort_values(
    ["classe_abc", "receita_12m"], ascending=[True, False]
)
if comprar.empty:
    st.success("Nenhum item em falta ou abaixo do mínimo nesta categoria.")
else:
    st.dataframe(
        comprar.assign(
            Item=comprar.descricao,
            Curva=comprar.classe_abc,
            Situação=comprar.situacao,
            Estoque=comprar.estoque_atual,
            Mínimo=comprar.estoque_minimo,
            **{
                "Vendidos em 90 dias": comprar.qtd_vendida_90d,
                "Receita 12 meses": comprar.receita_12m.map(formatar_moeda),
            },
        )[
            [
                "Item",
                "Situação",
                "Curva",
                "Estoque",
                "Mínimo",
                "Vendidos em 90 dias",
                "Receita 12 meses",
            ]
        ],
        hide_index=True,
    )
    st.caption(
        "Todas as classes, pela curva ABC: itens A primeiro, porque são os que mais faturam. "
        "Quantidades sugeridas para a curva A no fim da página."
    )

# ---- Curva ABC (sempre da loja toda) ----
secao("Curva ABC", "Sempre da loja toda, independentemente do filtro.")
abc = estoque_todo.sort_values("receita_12m", ascending=False).reset_index(drop=True)
abc["pct_itens"] = (abc.index + 1) / len(abc) * 100
abc["pct_receita"] = abc.receita_12m.cumsum() / abc.receita_12m.sum() * 100
qtd_a = (abc.classe_abc == "A").sum()
pct_a = qtd_a / len(abc) * 100
compras = consultar("SELECT * FROM analise.compras_curva_a")
urgentes = compras[compras.urgencia != "Acaba em breve"]
meta_dias = int(consultar("SELECT dias FROM analise.premissas_compra").dias.iloc[0])
st.write(
    f"**{qtd_a} itens ({formatar_numero(pct_a)}% do catálogo) fazem 80% da receita** dos "
    "últimos 12 meses. São esses que nunca podem faltar na prateleira. "
    f"**Hoje, {len(urgentes)} precisam de compra e outros {len(compras) - len(urgentes)} duram "
    f"menos de {meta_dias} dias.**"
)
so_a = escolher_grafico(["Só a curva A", "Curva inteira"], "grafico_abc") == "Só a curva A"
fig = go.Figure()
fig.add_scatter(
    x=abc.pct_itens,
    y=abc.pct_receita,
    mode="lines",
    name="Receita acumulada",
    line={"color": SERIES[0], "width": 2},
    hovertemplate="%{x:.0f}% dos itens fazem %{y:.0f}% da receita<extra></extra>",
    showlegend=False,
)
# merge = um JOIN: traz a posição de cada item na curva
pontos = compras.merge(abc[["sku", "pct_itens", "pct_receita"]], on="sku")
# ordem invertida: os mais urgentes são desenhados por último e ficam por cima
for urgencia, (cor, simbolo) in reversed(URGENCIA.items()):
    grupo = pontos[pontos.urgencia == urgencia]
    fig.add_scatter(
        x=grupo.pct_itens,
        y=grupo.pct_receita,
        mode="markers",
        name=f"{urgencia} ({len(grupo)})",
        marker={"size": 10, "color": cor, "symbol": simbolo},
        customdata=[
            f"<b>{p.descricao}</b><br>{urgencia}: {formatar_numero(p.estoque_atual)} em estoque "
            f"(mínimo {formatar_numero(p.estoque_minimo)})<br>"
            f"Comprar: {formatar_numero(p.qtd_sugerida)}"
            for p in grupo.itertuples()
        ],
        hovertemplate="%{customdata}<extra></extra>",
        cliponaxis=False,
    )
if not so_a:
    fig.add_annotation(
        x=pct_a,
        y=80,
        text=f"curva A: {formatar_numero(pct_a)}% dos itens",
        showarrow=False,
        xanchor="left",
        xshift=14,
        yshift=-8,
    )
fig = aplicar_layout(fig, altura=360)
fig.update_layout(legend={"traceorder": "reversed"})
fig.update_xaxes(ticksuffix="%", range=[0, pct_a + 1] if so_a else [0, 100], tickangle=0)
fig.update_yaxes(
    ticksuffix="%",
    range=[0, 90] if so_a else [0, 105],
    ticklabelposition="outside",  # dentro do gráfico, os rótulos ficariam sob os marcadores
    automargin=True,
    dtick=20,
    nticks=None,
)
resumo_abc = estoque_todo.groupby("classe_abc", as_index=False).agg(
    itens=("sku", "count"), receita=("receita_12m", "sum")
)
mostrar(
    fig,
    resumo_abc.assign(
        Classe=resumo_abc.classe_abc,
        Itens=resumo_abc.itens,
        **{"Receita 12 meses": resumo_abc.receita.map(formatar_moeda)},
    )[["Classe", "Itens", "Receita 12 meses"]],
)
st.caption(
    "Eixo horizontal: % dos itens do catálogo, do que mais vende para o que menos vende. "
    "Toque num marcador para ver o item."
)


# ---- Compras da curva A (sempre da loja toda) ----
def texto_ajuste(ajuste: float) -> str:
    """1.95 -> '+95%'; sem ajuste relevante -> '—'."""
    pct = round((float(ajuste) - 1) * 100)
    return f"{pct:+d}%" if pct else "—"


secao(
    "O que comprar da curva A",
    f"Loja toda. Quantidade para {meta_dias} dias de venda (premissa), no ritmo dos últimos 90 "
    "dias ajustado pela época do ano.",
)
if compras.empty:
    st.success(f"Todos os itens da curva A têm estoque para {meta_dias} dias.")
else:
    ajustes = consultar("SELECT * FROM analise.ajuste_epoca ORDER BY ajuste DESC")
    ajustes["texto"] = ajustes.ajuste.map(texto_ajuste)
    ajustes = ajustes[ajustes.texto != "—"]
    if not ajustes.empty:
        lista_ajustes = ", ".join(f"{a.categoria.lower()} {a.texto}" for a in ajustes.itertuples())
        st.info(
            f"Ajuste para os próximos {meta_dias} dias, contra os últimos 90: {lista_ajustes}. "
            "Só entra o que se repetiu nos dois anos de histórico, pelo menor dos dois efeitos. "
            "Em óleo e filtros, o ajuste só aumenta a compra, nunca reduz.",
            icon=":material/calendar_month:",
        )
    col1, col2 = st.columns(2)
    col1.metric(
        "Comprar agora",
        f"{len(urgentes)} itens",
        formatar_moeda_curta(urgentes.valor_compra.sum()),
        delta_color="off",
        delta_arrow="off",
        border=True,
        help="Em falta ou abaixo do mínimo. Abaixo, o custo estimado da compra.",
    )
    col2.metric(
        "Acabam em breve",
        f"{len(compras) - len(urgentes)} itens",
        formatar_moeda_curta(compras.valor_compra.sum() - urgentes.valor_compra.sum()),
        delta_color="off",
        delta_arrow="off",
        border=True,
        help=f"Ainda no mínimo ou acima, mas com estoque para menos de {meta_dias} dias.",
    )
    st.dataframe(
        compras.assign(
            Item=compras.descricao,
            Urgência=compras.urgencia,
            Estoque=compras.estoque_atual,
            Mínimo=compras.estoque_minimo,
            Comprar=compras.qtd_sugerida,
            **{
                "Dura (dias)": compras.dura_dias.astype(int),
                "Época": [texto_ajuste(a) for a in compras.ajuste],
                "Custo estimado": compras.valor_compra.map(formatar_moeda),
                "Receita 12 meses": compras.receita_12m.map(formatar_moeda),
            },
        )[
            [
                "Item",
                "Comprar",
                "Urgência",
                "Estoque",
                "Dura (dias)",
                "Época",
                "Mínimo",
                "Custo estimado",
                "Receita 12 meses",
            ]
        ],
        hide_index=True,
        # largura fixa: no celular, a quantidade a comprar aparece sem rolar a tabela
        column_config={
            "Item": st.column_config.TextColumn(width=220),
            "Comprar": st.column_config.NumberColumn(width=80),
        },
    )
    st.caption(
        "Em falta primeiro e, em cada grupo, do que mais fatura para o que menos fatura. Nos itens "
        "em falta, a quantidade tende a ser baixa: prateleira vazia não registra venda."
    )
