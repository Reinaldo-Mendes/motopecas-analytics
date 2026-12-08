"""Testes do período configurável: textos, opções do filtro e agregação por trimestre."""

from datetime import date

import pandas as pd
import pytest

from config import MESES_HISTORICO, PERIODOS, data_inicio_historico, subtrair_meses
from formatacao import contar_meses, descrever_historico, descrever_meses, formatar_trimestre
from periodo import agregar_trimestres, opcoes_periodo


def test_data_de_inicio_vem_da_configuracao():
    assert data_inicio_historico(date(2026, 12, 7), 60) == date(2021, 12, 8)
    assert data_inicio_historico(date(2026, 12, 7), 24) == date(2024, 12, 8)
    assert contar_meses(data_inicio_historico(), date(2026, 12, 7)) == MESES_HISTORICO
    assert subtrair_meses(date(2026, 11, 26), 24) == date(2024, 11, 26)


@pytest.mark.parametrize(
    ("meses", "texto"),
    [(12, "12 meses"), (24, "24 meses"), (30, "30 meses"), (36, "3 anos"), (60, "5 anos")],
)
def test_descrever_meses(meses, texto):
    assert descrever_meses(meses) == texto


def test_textos_saem_da_data_de_inicio():
    assert descrever_historico(date(2021, 12, 8), date(2026, 12, 7)) == "5 anos (desde dez/2021)"
    assert descrever_historico(date(2024, 12, 8), date(2026, 12, 7)) == "24 meses (desde dez/2024)"
    assert formatar_trimestre(date(2026, 11, 1)) == "4º tri/2026"


def test_opcoes_do_filtro_com_5_anos():
    opcoes = opcoes_periodo(date(2021, 12, 8), date(2026, 12, 7))
    assert [p.rotulo for p in opcoes] == list(PERIODOS)
    assert [p.todo_historico for p in opcoes] == [False, False, True]
    assert [p.trimestral for p in opcoes] == [False, False, True]
    assert opcoes[-1].filtro("data") == "TRUE"  # 5 anos = histórico inteiro, sem corte
    assert "- 365" in opcoes[0].filtro("data")  # 12 meses = 365 dias, como no SQL
    assert "- 730" in opcoes[1].filtro("data")


def test_filtro_nunca_oferece_mais_que_o_historico():
    """Uma planilha com 18 meses: 12 meses e o histórico todo, sem "24 meses" nem "5 anos"."""
    opcoes = opcoes_periodo(date(2025, 6, 8), date(2026, 12, 7))
    assert [p.rotulo for p in opcoes] == ["12 meses", "Tudo (18 meses)"]
    assert opcoes[-1].todo_historico
    curto = opcoes_periodo(date(2026, 3, 1), date(2026, 11, 30))
    assert [p.rotulo for p in curto] == ["Tudo (9 meses)"]


def test_trimestres_somam_os_meses():
    meses = pd.date_range("2025-11-01", "2026-12-01", freq="MS").date
    fat = pd.DataFrame(
        {
            "mes": meses,
            "pecas_balcao": 100.0,
            "pecas_oficina": 50.0,
            "mao_de_obra": 10.0,
            "faturamento": 160.0,
            "custo_pecas": 90.0,
            "margem_pecas": 60.0,
            "lucro_bruto": 70.0,
            "qtd_pedidos": 3,
            "qtd_os": 2,
            "mes_completo": [m != meses[-1] for m in meses],  # dez/2026 pela metade
        }
    )
    tri = agregar_trimestres(fat)
    assert tri.faturamento.sum() == fat.faturamento.sum()
    assert tri.qtd_os.sum() == fat.qtd_os.sum()
    assert tri.mes.tolist() == [
        date(2025, 10, 1),
        *pd.date_range("2026-01-01", periods=4, freq="QS").date,
    ]
    # 4º tri/2025 só tem nov e dez nos dados; 4º tri/2026 tem dezembro pela metade
    assert tri.mes_completo.tolist() == [False, True, True, True, False]
    assert tri.margem_pecas_pct.iloc[1] == pytest.approx(60 * 3 / (150 * 3))
