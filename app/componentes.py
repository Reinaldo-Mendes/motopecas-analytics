"""Peças de interface reutilizadas pelas páginas: menu, cabeçalho e cartões de achados."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

# dados vem primeiro: ele põe src/ no caminho de importação (diagnostico, formatacao, periodo)
from dados import referencia
from diagnostico import Achado
from formatacao import formatar_mes, formatar_trimestre
from graficos import barras_empilhadas, linhas
from periodo import Periodo, agregar_trimestres, opcoes_periodo

# chave -> (arquivo, título no menu, ícone). Os ícones são do Material Symbols, do Google.
PAGINAS: dict[str, tuple[str, str, str]] = {
    "visao_geral": ("paginas/visao_geral.py", "Visão geral", ":material/space_dashboard:"),
    "estoque": ("paginas/estoque.py", "Estoque", ":material/inventory_2:"),
    "vendas": ("paginas/vendas.py", "Vendas e margem", ":material/payments:"),
    "oficina": ("paginas/oficina.py", "Oficina", ":material/build:"),
    "clientes": ("paginas/clientes.py", "Clientes", ":material/group:"),
    "equipe": ("paginas/equipe.py", "Equipe", ":material/badge:"),
    "dados_brutos": ("paginas/dados_brutos.py", "Dados brutos", ":material/table_view:"),
    "seus_dados": ("paginas/seus_dados.py", "Seus dados", ":material/upload_file:"),
}

# tipo do achado -> (rótulo, ícone, cor do selo). Cor nunca vem sozinha: sempre com rótulo.
TIPOS_ACHADO = {
    "alerta": ("Atenção", ":material/warning:", "orange"),
    "oportunidade": ("Oportunidade", ":material/trending_up:", "green"),
    "info": ("Contexto", ":material/info:", "blue"),
}


def cabecalho(titulo: str, subtitulo: str | None = None) -> None:
    """Título da página com uma linha de contexto logo abaixo."""
    st.title(titulo, anchor=False)
    if subtitulo:
        st.caption(subtitulo)


def secao(titulo: str, subtitulo: str | None = None) -> None:
    """Título de seção (sem a âncora de link que o Streamlit põe nos títulos)."""
    st.subheader(titulo, anchor=False)
    if subtitulo:
        st.caption(subtitulo)


def escolher_grafico(opcoes: list[str], chave: str) -> str:
    """Seletor do tipo de gráfico; a primeira opção é a padrão.

    O Streamlit roda a página de novo a cada toque, então basta devolver a opção escolhida (não
    há um listener como em Java). Tocar na opção ativa a desmarca: nesse caso, vale a padrão.
    """
    escolha = st.segmented_control(
        "Ver como", opcoes, default=opcoes[0], key=chave, label_visibility="collapsed"
    )
    return escolha or opcoes[0]


def escolher_periodo(chave: str) -> Periodo:
    """Filtro de período da página; o padrão é o mais curto (os últimos 12 meses)."""
    ref = referencia()
    opcoes = {p.rotulo: p for p in opcoes_periodo(ref.data_inicial, ref.data_referencia)}
    padrao = next(iter(opcoes))
    escolha = st.segmented_control("Período", list(opcoes), default=padrao, key=chave)
    return opcoes[escolha or padrao]


def grafico_faturamento(fat: pd.DataFrame, chave: str, trimestral: bool = False) -> go.Figure:
    """Faturamento por mês (ou trimestre) em barras ou linhas, conforme o seletor.

    As linhas só usam períodos completos: um mês pela metade pareceria uma queda nas vendas.
    """
    em_linhas = escolher_grafico(["Barras", "Linhas"], chave) == "Linhas"
    if trimestral:
        fat = agregar_trimestres(fat)
    dados = fat[fat.mes_completo] if em_linhas else fat
    formatar = formatar_trimestre if trimestral else formatar_mes
    rotulos = [formatar(m) for m in dados.mes]
    series = {
        "Peças no balcão": dados.pecas_balcao.tolist(),
        "Peças na oficina": dados.pecas_oficina.tolist(),
        "Mão de obra": dados.mao_de_obra.tolist(),
    }
    if em_linhas:
        return linhas(rotulos, series)
    return barras_empilhadas(rotulos, series, completos=dados.mes_completo.tolist())


def link_pagina(chave: str, rotulo: str, icone: str | None = None) -> None:
    """Link para outra página do menu."""
    caminho, _, icone_pagina = PAGINAS[chave]
    st.page_link(caminho, label=rotulo, icon=icone or icone_pagina)


def cartao_achado(achado: Achado, com_link: bool = True) -> None:
    """Cartão com selo do tipo, o número em destaque, a explicação e o link para o detalhe."""
    rotulo, icone, cor = TIPOS_ACHADO[achado.tipo]
    with st.container(border=True):
        st.badge(f"{rotulo} · {achado.tema}", icon=icone, color=cor)
        st.markdown(f"### {achado.valor}")
        st.markdown(achado.texto)
        if com_link:
            link_pagina(achado.pagina, "Ver detalhes", ":material/arrow_forward:")


def grade_de_cartoes(achados: list[Achado], com_link: bool = True) -> None:
    """Cartões em duas colunas (no celular, o Streamlit empilha numa coluna só)."""
    for i in range(0, len(achados), 2):
        colunas = st.columns(2)
        for coluna, achado in zip(colunas, achados[i : i + 2], strict=False):
            with coluna:
                cartao_achado(achado, com_link)
