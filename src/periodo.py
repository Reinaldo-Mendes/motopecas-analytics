"""Filtro de período das páginas e agregação por trimestre (sem Streamlit, para testar)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd

from config import PERIODOS, meses_para_dias
from formatacao import contar_meses, descrever_meses


@dataclass(frozen=True)
class Periodo:
    """Uma opção do filtro de período.

    `meses` = tamanho do período; `todo_historico` = sem corte (a opção mais longa, quando o
    histórico inteiro cabe nela). Filtrar "5 anos" por dias perderia o 29 de fevereiro.
    """

    rotulo: str
    meses: int
    todo_historico: bool = False

    @property
    def trimestral(self) -> bool:
        """Mais de 24 meses: barras por trimestre (60 barras mensais ficam ilegíveis)."""
        return self.meses > 24

    def filtro(self, coluna: str = "data") -> str:
        """Condição SQL para uma coluna de data: os últimos N meses até a data de referência."""
        if self.todo_historico:
            return "TRUE"
        return (
            f"{coluna} > (SELECT data_referencia FROM analise.referencia) "
            f"- {meses_para_dias(self.meses)}"
        )

    def inicio(self, data_inicial: date, data_referencia: date) -> date:
        """Primeiro dia do período (o mesmo corte de `filtro`: data > referência - dias)."""
        if self.todo_historico:
            return data_inicial
        return max(data_inicial, data_referencia - timedelta(days=meses_para_dias(self.meses) - 1))

    def filtro_mes(self, coluna: str = "mes") -> str:
        """Condição SQL para uma coluna de mês (1º dia do mês), contando o mês atual."""
        if self.todo_historico:
            return "TRUE"
        return (
            f"{coluna} > (SELECT date_trunc('month', data_referencia) FROM analise.referencia) "
            f"- INTERVAL {self.meses} MONTH"
        )


def opcoes_periodo(inicio: date, fim: date) -> list[Periodo]:
    """Opções do filtro que os dados cobrem (config.PERIODOS), a última sem corte.

    5 anos de dados -> 12 meses, 24 meses, 5 anos. Uma planilha com 18 meses -> 12 meses e
    "Tudo (18 meses)": nunca se oferece um período maior que o histórico.
    """
    disponivel = contar_meses(inicio, fim)
    opcoes = []
    for rotulo, meses in PERIODOS.items():
        if meses < disponivel:
            opcoes.append(Periodo(rotulo, meses))
        elif meses == disponivel:
            return [*opcoes, Periodo(rotulo, meses, todo_historico=True)]
    return [*opcoes, Periodo(f"Tudo ({descrever_meses(disponivel)})", disponivel, True)]


def agregar_trimestres(fat: pd.DataFrame) -> pd.DataFrame:
    """Faturamento mensal somado por trimestre; a coluna `mes` vira o 1º dia do trimestre.

    Margem recalculada pelas somas (e não a média das margens mensais). Trimestre completo =
    os 3 meses completos.
    """
    datas = pd.to_datetime(fat.mes)
    trimestre = datas.dt.to_period("Q").dt.start_time.dt.date
    somas = [
        "pecas_balcao",
        "pecas_oficina",
        "mao_de_obra",
        "faturamento",
        "custo_pecas",
        "margem_pecas",
        "lucro_bruto",
        "qtd_pedidos",
        "qtd_os",
    ]
    agregado = fat.groupby(trimestre)[somas].sum()
    agregado["mes_completo"] = fat.groupby(trimestre).mes_completo.agg(
        lambda s: bool(s.all()) and len(s) == 3
    )
    agregado["margem_pecas_pct"] = agregado.margem_pecas / (
        agregado.pecas_balcao + agregado.pecas_oficina
    )
    return agregado.rename_axis("mes").reset_index()
