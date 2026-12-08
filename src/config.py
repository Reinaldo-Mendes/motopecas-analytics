"""Configuração do período dos dados: o ÚNICO lugar onde o tamanho do histórico é definido.

O gerador usa estas constantes para criar os dados de demonstração. O painel, por sua vez, lê
as datas dos próprios dados (`analise.referencia`), porque a página "Seus dados" aceita
planilhas de qualquer período; um teste garante que as duas coisas batem na demonstração.
"""

from __future__ import annotations

from datetime import date, timedelta

# Tamanho do histórico gerado, em meses, terminando em DATA_FIM_PADRAO.
MESES_HISTORICO = 60

# Último dia dos dados de demonstração. É fixo (e não date.today()) porque os CSVs ficam no
# git: os mesmos arquivos precisam dar sempre os mesmos números. Para "rejuvenescer" os dados,
# mude esta data e rode src/gerar_dados.py de novo.
DATA_FIM_PADRAO = date(2026, 12, 7)

# "Últimos 12 meses" dos cartões e achados (no SQL: 365 dias).
MESES_INDICADORES = 12

# Janela das notas F (frequência) e M (valor monetário) do RFM. Com 5 anos de histórico,
# contar tudo favoreceria quem é cliente há mais tempo, e não quem compra mais hoje.
MESES_RFM = 24

# Opções do filtro de período das páginas: rótulo -> meses.
PERIODOS = {"12 meses": 12, "24 meses": 24, "5 anos": 60}


def subtrair_meses(d: date, meses: int) -> date:
    """Volta `meses` meses a partir de `d` (ajusta o dia para meses mais curtos)."""
    ano, mes = divmod(d.year * 12 + d.month - 1 - meses, 12)
    mes += 1
    ultimo_dia = (date(ano + mes // 12, mes % 12 + 1, 1) - timedelta(days=1)).day
    return date(ano, mes, min(d.day, ultimo_dia))


def data_inicio_historico(fim: date = DATA_FIM_PADRAO, meses: int = MESES_HISTORICO) -> date:
    """Primeiro dia do histórico: `meses` meses antes de `fim`, contando o dia seguinte.

    07/12/2026 com 60 meses -> 08/12/2021 (exatamente 5 anos de dados).
    """
    return subtrair_meses(fim, meses) + timedelta(days=1)


def meses_para_dias(meses: int) -> int:
    """Meses do filtro em dias, como o SQL conta: 12 meses = 365 dias, 24 = 730."""
    return round(meses * 365 / 12)
