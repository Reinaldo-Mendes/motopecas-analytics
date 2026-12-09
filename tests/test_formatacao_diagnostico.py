"""Testes da formatação brasileira e dos textos do diagnóstico."""

import re
from datetime import date

import pandas as pd
import pytest

from diagnostico import (
    principais_achados,
    resumo_estoque,
    resumo_geral,
    resumo_meses,
    resumo_troca_oleo,
    textos_resumo,
    troca_oleo_semana,
)
from formatacao import (
    formatar_data,
    formatar_mes,
    formatar_moeda,
    formatar_moeda_curta,
    formatar_numero,
    formatar_pct,
    formatar_telefone,
)


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [(1234.56, "R$ 1.234,56"), (0, "R$ 0,00"), (-10, "-R$ 10,00"), (1_000_000, "R$ 1.000.000,00")],
)
def test_formatar_moeda(valor, esperado):
    assert formatar_moeda(valor) == esperado


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [(950, "R$ 950"), (12_345, "R$ 12,3 mil"), (1_234_567, "R$ 1,2 mi"), (-4_000, "-R$ 4,0 mil")],
)
def test_formatar_moeda_curta(valor, esperado):
    assert formatar_moeda_curta(valor) == esperado


def test_formatar_numero_pct_data_mes():
    assert formatar_numero(1234567.8) == "1.234.568"
    assert formatar_pct(0.3934) == "39,3%"
    assert formatar_data(date(2026, 11, 26)) == "26/11/2026"
    assert formatar_data(None) == ""
    assert formatar_data(pd.NaT) == ""
    assert formatar_mes(date(2026, 3, 1)) == "mar/2026"
    assert formatar_mes(date(2026, 3, 1), ano_curto=True) == "mar/26"
    assert formatar_mes(date(2005, 9, 1), ano_curto=True) == "set/05"


def test_formatar_telefone():
    assert formatar_telefone("35912345678") == "(35) 91234-5678"
    assert formatar_telefone(None) == "sem telefone"


def test_resumo_meses_usa_so_meses_completos(con):
    from config import DATA_FIM_PADRAO, subtrair_meses

    meses = resumo_meses(con)
    # os dados terminam no meio do mês (ex.: 07/12/2026): esse mês fica de fora
    mes_final = DATA_FIM_PADRAO.replace(day=1)
    assert meses["atual"]["mes"] == subtrair_meses(mes_final, 1)
    assert meses["anterior"]["mes"] == subtrair_meses(mes_final, 2)


def test_resumo_estoque_consistente(con):
    estoque = resumo_estoque(con)
    assert 0 < estoque["valor_parado"] < estoque["valor_total"]
    assert estoque["qtd_em_falta_a"] <= estoque["qtd_em_falta"]


def test_achados_estruturados_e_ordenados_pelo_impacto(con):
    achados = principais_achados(con)
    assert len(achados) >= 8
    assert {a.tipo for a in achados} <= {"alerta", "oportunidade", "info"}
    assert {a.pagina for a in achados} <= {"estoque", "vendas", "oficina", "clientes", "equipe"}
    com_impacto = [a for a in achados if a.tipo != "info"]
    assert achados[: len(com_impacto)] == com_impacto  # contexto sempre no fim
    impactos = [a.impacto for a in com_impacto]
    assert impactos == sorted(impactos, reverse=True)
    textos = [f"{a.valor} {a.texto}" for a in achados]
    assert not any(re.search(r"\d\.\d mil", t) for t in textos)  # nada de '1.0 mil'
    assert not any("None" in t or "nan" in t for t in textos)


def test_troca_de_oleo_da_semana(con):
    lista = troca_oleo_semana(con, limite=None)
    resumo = resumo_troca_oleo(con)
    assert len(lista) == resumo["qtd_esta_semana"] + resumo["qtd_atrasada"]
    assert all(-15 <= c["dias_para_troca"] <= 7 for c in lista)
    assert len(troca_oleo_semana(con, limite=3)) == 3


def test_resumo_geral_bate_com_o_faturamento_mensal(con):
    """Os dois períodos de 12 meses somam o faturamento dos últimos 730 dias."""
    geral = resumo_geral(con)
    total = con.execute("""
        WITH movimento AS (
            SELECT data, receita FROM analise.itens_vendidos
            UNION ALL
            SELECT data_abertura, valor_mao_obra FROM analise.ordens_concluidas
        )
        SELECT sum(receita) FROM movimento
        WHERE data > (SELECT data_referencia FROM analise.referencia) - 730
    """).fetchone()[0]
    assert geral["faturamento_12m"] + geral["faturamento_anterior"] == pytest.approx(total)
    origens = geral["pct_balcao"] + geral["pct_pecas_oficina"] + geral["pct_mao_de_obra"]
    assert origens == pytest.approx(1)
    assert 0 < geral["lucro_12m"] < geral["faturamento_12m"]


def test_textos_do_resumo(con):
    textos = textos_resumo(resumo_geral(con), principais_achados(con))
    assert [t.split(":**")[0] for t in textos] == [
        "**Vendas",
        "**De onde vem",
        "**Clientes",
        "**Onde agir primeiro",
    ]
    assert "a mais que nos 12 meses anteriores" in textos[0]
    assert not any("None" in t or "nan" in t for t in textos)


def test_resumo_sem_dois_anos_nao_compara():
    geral = {
        "faturamento_12m": 1000,
        "lucro_12m": 400,
        "faturamento_anterior": None,
        "pct_balcao": 0.6,
        "pct_pecas_oficina": 0.3,
        "pct_mao_de_obra": 0.1,
        "clientes_ativos": 10,
        "clientes_total": 20,
        "qtd_campeoes": 4,
        "pct_gasto_campeoes": 0.5,
        "qtd_sumindo": 0,
        "qtd_nao_pode_perder": 0,
        "meses_historico": 11,
    }
    textos = textos_resumo(geral, [])
    assert textos[0].startswith(
        "**Vendas:** R$\u00a01,0\u00a0mil faturados nos últimos 12 meses. Sobraram"
    )
    assert textos[2] == (
        "**Clientes:** 20 compraram nos 11 meses de histórico, 10 deles ativos. Os 4 melhores "
        "(20% de quem comprou) fazem 50% do gasto dos clientes identificados."
    )
    assert len(textos) == 3  # sem achados, sem a linha "Onde agir primeiro"
