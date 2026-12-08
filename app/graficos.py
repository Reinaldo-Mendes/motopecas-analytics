"""Gráficos Plotly no padrão visual do projeto.

Regras seguidas em todos os gráficos:
- texto, grade e fundo vêm do tema do Streamlit (`theme="streamlit"`), que sabe se a página
  está clara ou escura; aqui só fixamos as cores das SÉRIES;
- as cores das séries (azul, laranja, verde-água, nessa ordem) foram validadas para daltonismo
  e contraste nos fundos claro E escuro, por isso uma paleta só serve para os dois;
- status (ativo/em risco/inativo) usa cores próprias, sempre com rótulo na legenda;
- um único eixo Y por gráfico (nada de eixo duplo);
- todo gráfico tem uma tabela "Ver tabela" logo abaixo (acessibilidade).
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

SERIES = ["#338ced", "#e76624", "#00a888"]  # ordem fixa: nunca reordenar nem gerar cores novas
# só para a rosca de 4 ou 5 fatias: validada entre fatias VIZINHAS (a última encosta na primeira)
FATIAS = [*SERIES, "#8b5fe0", "#c98500"]
NEUTRO = "#8c8c8c"  # para o "resto" quando um destaque é colorido
STATUS = {"Ativo": "#0aac23", "Em risco": "#fbb315", "Inativo": "#dc3c3d"}
# urgência da compra -> (cor, símbolo): a forma também muda, para ninguém depender só da cor
URGENCIA = {
    "Em falta": ("#dc3c3d", "x"),
    "Repor": ("#fbb315", "diamond"),
    "Acaba em breve": (NEUTRO, "circle"),
}
FONTE = 'Inter, system-ui, -apple-system, "Segoe UI", sans-serif'  # Inter vem do tema
CONFIG_PLOTLY = {"displayModeBar": False, "scrollZoom": False}


def aplicar_layout(fig: go.Figure, altura: int = 320, legenda: bool = True) -> go.Figure:
    """Layout comum: margens enxutas, separadores brasileiros, eixos discretos."""
    fig.update_layout(
        height=altura,
        separators=",.",  # decimal com vírgula, milhar com ponto
        font={"family": FONTE, "size": 13},
        margin={"l": 8, "r": 8, "t": 8, "b": 8},
        showlegend=legenda,
        legend={
            "orientation": "h",
            "yanchor": "bottom",
            "y": 1.02,
            "x": 0,
            "title": None,
            "traceorder": "normal",  # mesma ordem em que as séries foram adicionadas
        },
        hoverlabel={"font": {"family": FONTE}},
        barcornerradius=4,
    )
    # meses na vertical: no celular, na diagonal eles se sobrepõem
    fig.update_xaxes(showgrid=False, title=None, fixedrange=True, automargin=True, tickangle=-90)
    fig.update_yaxes(
        zeroline=False,
        title=None,
        fixedrange=True,
        # rótulo do valor dentro do gráfico, acima da linha de grade: sobra largura no celular
        ticklabelposition="inside top",
        nticks=5,
    )
    return fig


def eixo_de_categorias(fig: go.Figure) -> go.Figure:
    """Eixo Y de categorias (barras horizontais): um rótulo por barra, maior em cima, sem grade."""
    fig.update_yaxes(
        autorange="reversed",
        showgrid=False,
        ticklabelposition="outside",
        automargin=True,  # abre espaço à esquerda para o nome das categorias
        tickmode="linear",  # força um rótulo por categoria (o padrão pula quando acha apertado)
        dtick=1,
        nticks=None,
    )
    return fig


def mostrar(fig: go.Figure, tabela: pd.DataFrame | None = None) -> None:
    """Exibe o gráfico com o tema do Streamlit e, logo abaixo, a mesma informação em tabela."""
    st.plotly_chart(fig, config=CONFIG_PLOTLY, theme="streamlit")
    if tabela is not None:
        with st.expander("Ver tabela"):
            st.dataframe(tabela, hide_index=True)


def barras_empilhadas(
    rotulos: list[str],
    series: dict[str, list[float]],
    completos: list[bool] | None = None,
    formato: str = "R$ %{y:,.0f}",
) -> go.Figure:
    """Barras empilhadas por mês; meses incompletos aparecem esmaecidos."""
    opacidade = [1.0 if c else 0.4 for c in completos] if completos else 1.0
    fig = go.Figure()
    for (nome, valores), cor in zip(series.items(), SERIES, strict=False):
        fig.add_bar(
            x=rotulos,
            y=valores,
            name=nome,
            marker={"color": cor, "opacity": opacidade, "line": {"width": 0}},
            hovertemplate=f"<b>%{{x}}</b><br>{nome}: {formato}<extra></extra>",
        )
    fig.update_layout(barmode="stack", bargap=0.25)
    fig.update_yaxes(tickprefix="R$ ", tickformat=",.0f")
    return aplicar_layout(fig)


def linha(
    rotulos: list[str],
    valores: list[float],
    nome: str,
    formato_y: str = ",.0f",
    prefixo: str = "",
    sufixo: str = "",
    rotulo_final: str | None = None,
) -> go.Figure:
    """Linha única de 2px com marcadores, rotulando só o último ponto."""
    fig = go.Figure()
    fig.add_scatter(
        x=rotulos,
        y=valores,
        name=nome,
        mode="lines+markers",
        line={"color": SERIES[0], "width": 2},
        marker={"size": 8, "color": SERIES[0]},
        hovertemplate=(
            f"<b>%{{x}}</b><br>{nome}: {prefixo}%{{y:{formato_y}}}{sufixo}<extra></extra>"
        ),
    )
    if rotulo_final:
        fig.add_annotation(
            x=rotulos[-1], y=valores[-1], text=rotulo_final, showarrow=False, yshift=16
        )
    fig.update_yaxes(tickprefix=prefixo, ticksuffix=sufixo, tickformat=formato_y)
    return aplicar_layout(fig, legenda=False)


def linhas(
    rotulos: list[str],
    series: dict[str, list[float | None]],
    prefixo: str = "R$ ",
    formato_y: str = ",.0f",
) -> go.Figure:
    """Uma linha por série (até 3), em reais por padrão, com legenda.

    Valor None vira um buraco na linha (mês sem dado), em vez de ligar os vizinhos.
    """
    fig = go.Figure()
    for (nome, valores), cor in zip(series.items(), SERIES, strict=False):
        fig.add_scatter(
            x=rotulos,
            y=valores,
            name=nome,
            mode="lines+markers",
            line={"color": cor, "width": 2},
            marker={"size": 8, "color": cor},
            hovertemplate=f"<b>%{{x}}</b><br>{nome}: {prefixo}%{{y:{formato_y}}}<extra></extra>",
        )
    fig.update_yaxes(tickprefix=prefixo, tickformat=formato_y, rangemode="tozero")
    return aplicar_layout(fig)


def barras_agrupadas(
    categorias: list[str],
    series: dict[str, list[float]],
    formato: str = "%{x:.0f}%",
    sufixo_texto: str = "%",
) -> go.Figure:
    """Barras horizontais lado a lado para comparar 2 ou 3 medidas na mesma escala.

    Cada barra leva o valor na ponta (rótulo direto) e a legenda fica no topo: a cor nunca é
    a única forma de saber qual série é qual.
    """
    fig = go.Figure()
    for (nome, valores), cor in zip(series.items(), SERIES, strict=False):
        fig.add_bar(
            y=categorias,
            x=valores,
            orientation="h",
            name=nome,
            marker={"color": cor},
            text=[f"{v:.0f}{sufixo_texto}" for v in valores],
            textposition="outside",
            cliponaxis=False,
            hovertemplate=f"<b>%{{y}}</b><br>{nome}: {formato}<extra></extra>",
        )
    fig.update_xaxes(showticklabels=False, showgrid=False, showline=False)
    altura = max(260, 34 * len(series) * len(categorias) + 60)
    fig = aplicar_layout(fig, altura=altura)
    fig.update_layout(
        barmode="group", bargap=0.25, bargroupgap=0.1, margin={"l": 8, "r": 48, "t": 8, "b": 8}
    )
    return eixo_de_categorias(fig)


def barras_horizontais(
    categorias: list[str],
    valores: list[float],
    nome: str,
    formato: str = "R$ %{x:,.0f}",
    textos: list[str] | None = None,
    cores: list[str] | None = None,
) -> go.Figure:
    """Barras horizontais de uma série só, maior em cima, com o valor na ponta da barra."""
    fig = go.Figure()
    fig.add_bar(
        y=categorias,
        x=valores,
        orientation="h",
        name=nome,
        marker={"color": cores or SERIES[0]},
        text=textos,
        textposition="outside",
        cliponaxis=False,
        hovertemplate=f"<b>%{{y}}</b><br>{nome}: {formato}<extra></extra>",
    )
    fig.update_xaxes(showticklabels=False, showgrid=False, showline=False)
    altura = max(220, 44 * len(categorias))
    fig = aplicar_layout(fig, altura=altura, legenda=False)
    fig.update_layout(margin={"l": 8, "r": 90, "t": 8, "b": 8}, bargap=0.3)
    return eixo_de_categorias(fig)


def roscas(grupos: dict[str, dict[str, float]], formato: str = "%{value:,.0f}") -> go.Figure:
    """Uma ou mais roscas (pizza com furo) lado a lado, com as mesmas fatias e cores.

    `grupos` = {título no centro: {fatia: valor}}. Até 5 fatias: acima disso, use barras.
    Com 4 ou 5, o nome vai escrito na própria fatia, para ninguém depender só da cor.
    """
    fig = go.Figure()
    largura = 1 / len(grupos)
    nome_na_fatia = max(len(fatias) for fatias in grupos.values()) > len(SERIES)
    folga = 0.2 if nome_na_fatia else 0.06  # espaço dos lados para os rótulos
    for i, (titulo, fatias) in enumerate(grupos.items()):
        if len(fatias) > len(FATIAS):
            raise ValueError("Rosca aceita no máximo 5 fatias; use barras_horizontais.")
        x0, x1 = i * largura, (i + 1) * largura
        fig.add_pie(
            labels=list(fatias),
            values=list(fatias.values()),
            hole=0.6,
            sort=False,  # a cor e a posição seguem a fatia, não o tamanho dela
            direction="clockwise",
            domain={"x": [x0 + folga, x1 - folga]},
            marker={"colors": FATIAS},
            texttemplate="%{label}<br>%{percent:.0%}" if nome_na_fatia else "%{percent:.0%}",
            textposition="outside",
            hovertemplate=f"<b>%{{label}}</b><br>{formato} (%{{percent:.1%}})<extra></extra>",
        )
        fig.add_annotation(
            text=f"<b>{titulo}</b>",
            x=(x0 + x1) / 2,
            y=0.5,
            xref="paper",
            yref="paper",
            xanchor="center",
            showarrow=False,
        )
    fig = aplicar_layout(fig, altura=300, legenda=not nome_na_fatia)
    return fig.update_layout(margin={"l": 8, "r": 8, "t": 40, "b": 24}, legend={"y": 1.1})


def dispersao(
    grupos: dict[str, pd.DataFrame],
    cores: list[str] | None = None,
    log_x: bool = False,
    log_y: bool = False,
) -> go.Figure:
    """Dispersão: um ponto por linha. Cada DataFrame traz as colunas x, y e texto (do toque)."""
    fig = go.Figure()
    for (nome, pontos), cor in zip(grupos.items(), cores or SERIES, strict=False):
        fig.add_scatter(
            x=pontos.x,
            y=pontos.y,
            mode="markers",
            name=nome,
            marker={"size": 8, "color": cor, "opacity": 0.7, "line": {"width": 0}},
            customdata=pontos[["texto"]],
            hovertemplate="%{customdata[0]}<extra></extra>",
        )
    fig = aplicar_layout(fig, altura=380)
    fig.update_xaxes(tickangle=0)
    if log_x:
        fig.update_xaxes(type="log", dtick=1)  # um rótulo por potência de 10
    if log_y:
        fig.update_yaxes(type="log", dtick=1, nticks=None)
    return fig


def mapa_de_calor(
    matriz: pd.DataFrame,
    formato: str,
    divergente: bool = False,
    textos: pd.DataFrame | None = None,
    limite: float | None = None,
) -> go.Figure:
    """Grade em que a cor é o valor (linhas e colunas = índice e colunas da matriz).

    `divergente=True`: azul acima de zero, vermelho abaixo e o meio transparente (some no fundo
    claro ou escuro); `limite` é o valor em que a cor chega ao máximo, para um pico isolado não
    apagar o resto. Sem isso, vai do azul-claro ao escuro em cores sólidas, e o Plotly escolhe
    texto branco ou preto conforme a célula, legível nos dois temas.
    """
    if divergente:
        escala = [
            [0, "rgba(220,60,61,0.9)"],
            [0.5, "rgba(140,140,140,0.15)"],
            [1, "rgba(37,125,224,0.95)"],
        ]
        extremo = limite or matriz.abs().max().max()
        limites = {"zmin": -extremo, "zmax": extremo}
    else:
        escala = [[0, "#cce3fd"], [0.5, "#519ced"], [1, "#1757ac"]]
        limites = {"zmin": matriz.min().min(), "zmax": matriz.max().max()}
    fig = go.Figure()
    fig.add_heatmap(
        z=matriz.to_numpy(),
        x=list(matriz.columns),
        y=list(matriz.index),
        colorscale=escala,
        showscale=False,
        xgap=2,
        ygap=2,
        hovertemplate=f"<b>%{{y}} · %{{x}}</b><br>{formato}<extra></extra>",
        **limites,
    )
    if textos is not None:
        fig.update_traces(text=textos.to_numpy(), texttemplate="%{text}", textfont={"size": 12})
    fig = aplicar_layout(fig, altura=max(260, 30 * len(matriz) + 50), legenda=False)
    muitas = len(matriz.columns) > 7  # no celular, 12 rótulos deitados se sobrepõem
    fig.update_xaxes(side="top", tickangle=-90 if muitas else 0, type="category", dtick=1)
    fig.update_yaxes(type="category")
    return eixo_de_categorias(fig)


def treemap(
    ids: list[str],
    rotulos: list[str],
    pais: list[str],
    valores: list[float],
    cores: list[str],
    textos: list[str],
    niveis: int = 3,
) -> go.Figure:
    """Retângulos dentro de retângulos: a área é o valor. Tocar num bloco abre o nível seguinte."""
    fig = go.Figure()
    fig.add_treemap(
        ids=ids,
        labels=rotulos,
        parents=pais,
        values=valores,
        branchvalues="total",  # o valor do pai já é a soma dos filhos
        maxdepth=niveis,
        marker={"colors": cores, "cornerradius": 4, "line": {"width": 1}},
        text=textos,
        texttemplate="%{label}<br>%{text}",
        hovertemplate="<b>%{label}</b><br>%{text}<extra></extra>",
        tiling={"pad": 2},
        textfont={"color": "#ffffff"},
        outsidetextfont={"color": "#ffffff"},
    )
    fig = aplicar_layout(fig, altura=460, legenda=False)
    # bloco em que o texto ficaria menor que 10px fica sem texto (o toque ainda mostra o item)
    return fig.update_layout(uniformtext={"minsize": 10, "mode": "hide"})


def cascata(etapas: list[tuple[str, float, bool]], textos: list[str]) -> go.Figure:
    """Cascata horizontal. Cada etapa é (nome, valor, é_total): totais em azul, saídas em laranja.

    Para os totais, o valor é o acumulado; para as demais etapas, a variação (negativa = saída).
    """
    fig = go.Figure()
    fig.add_waterfall(
        y=[nome for nome, _, _ in etapas],
        x=[valor for _, valor, _ in etapas],
        measure=["absolute" if total else "relative" for _, _, total in etapas],
        orientation="h",
        totals={"marker": {"color": SERIES[0]}},
        decreasing={"marker": {"color": SERIES[1]}},
        connector={"line": {"color": NEUTRO, "width": 1}},
        customdata=textos,
        hovertemplate="<b>%{y}</b><br>%{customdata}<extra></extra>",
    )
    # rótulo sempre à direita da barra: o padrão põe o das saídas à esquerda, sobre as categorias
    anterior = 0.0
    for (nome, valor, total), texto in zip(etapas, textos, strict=True):
        fig.add_annotation(
            x=valor if total else max(anterior, anterior + valor),
            y=nome,
            text=texto,
            showarrow=False,
            xanchor="left",
            xshift=4,
        )
        anterior = valor if total else anterior + valor
    # eixo fixo: os rótulos ocupam a margem direita em vez de encolher as barras
    maior = max(valor for _, valor, _ in etapas)
    fig.update_xaxes(showticklabels=False, showgrid=False, showline=False, range=[0, maior])
    fig = aplicar_layout(fig, altura=44 * len(etapas) + 20, legenda=False)
    fig.update_layout(margin={"l": 8, "r": 100, "t": 8, "b": 8}, waterfallgap=0.3)
    return eixo_de_categorias(fig)


def histograma(
    series: dict[str, list[float]], inicio: int, fim: int, passo: int, sufixo: str = ""
) -> go.Figure:
    """Histograma empilhado: quantos casos caem em cada faixa de valor."""
    fig = go.Figure()
    for (nome, valores), cor in zip(series.items(), SERIES, strict=False):
        fig.add_histogram(
            x=valores,
            name=nome,
            xbins={"start": inicio, "end": fim, "size": passo},
            autobinx=False,
            marker={"color": cor, "line": {"width": 0}},
            hovertemplate=f"<b>%{{x}}</b><br>{nome}: %{{y}}<extra></extra>",
        )
    fig.update_layout(barmode="stack", bargap=0.08)
    fig = aplicar_layout(fig)
    return fig.update_xaxes(tickangle=0, ticksuffix=sufixo, range=[inicio, fim])
