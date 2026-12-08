"""Indicadores da equipe por pessoa (página Equipe), sem Streamlit, para poder testar.

Comparar pessoas pelo total engana: quem entrou há 4 meses vende menos do que quem está há 5
anos. Por isso os volumes são divididos pelos **meses trabalhados** no período: dias de
contrato dentro do período, menos as férias, divididos por 365/12 (um mês médio).

As bases vêm das views de src/sql/13_metricas_equipe.sql. Somando as pessoas, chega-se ao total
da loja (há teste para isso).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd

DIAS_POR_MES = 365 / 12
MESES_PARA_COMPARAR = 3  # com menos que isso no período, a pessoa é "nova": fora dos destaques
FRACAO_MINIMA_DO_MES = 0.25  # na evolução, mês com menos de 1/4 trabalhado (férias) não entra
SEM_ATENDENTE = "Não identificado"


# ---- Meses trabalhados ----------------------------------------------------------------------


def dias_trabalhados(
    equipe: pd.DataFrame, ferias: pd.DataFrame, inicio: date, fim: date
) -> pd.DataFrame:
    """Um dia por linha (nome, funcao, data) em que cada pessoa trabalhou no período.

    Conta os dias corridos entre a admissão e o desligamento (inclusive), dentro do período, e
    tira as férias. Fim de semana conta como dia de contrato, como no salário.
    """
    inicio, fim = pd.Timestamp(inicio), pd.Timestamp(fim)
    partes = []
    for pessoa in equipe.itertuples():
        de = max(pd.Timestamp(pessoa.data_admissao), inicio)
        saida = pessoa.data_desligamento
        ate = fim if pd.isna(saida) else min(pd.Timestamp(saida), fim)
        if de > ate:
            continue
        dias = pd.date_range(de, ate, freq="D")
        for f in ferias[ferias.id_funcionario == pessoa.id_funcionario].itertuples():
            dias = dias[(dias < pd.Timestamp(f.inicio)) | (dias > pd.Timestamp(f.fim))]
        partes.append(pd.DataFrame({"nome": pessoa.nome, "funcao": pessoa.funcao, "data": dias}))
    if not partes:
        return pd.DataFrame({"nome": [], "funcao": [], "data": pd.to_datetime([])})
    return pd.concat(partes, ignore_index=True)


def jornada(equipe: pd.DataFrame, ferias: pd.DataFrame, inicio: date, fim: date) -> pd.DataFrame:
    """Quem trabalhou no período: meses trabalhados, se saiu e se ainda é novo.

    Só aparece quem trabalhou ao menos um dia no período. `saiu` = desligamento até o fim do
    período; `novo` = menos de 3 meses trabalhados no período.
    """
    dias = dias_trabalhados(equipe, ferias, inicio, fim)
    contagem = dias.groupby("nome").size().rename("dias").reset_index()
    tabela = equipe.merge(contagem, on="nome")
    tabela["meses_trabalhados"] = tabela.dias / DIAS_POR_MES
    tabela["saiu"] = tabela.data_desligamento.notna() & (
        pd.to_datetime(tabela.data_desligamento) <= pd.Timestamp(fim)
    )
    tabela["novo"] = tabela.meses_trabalhados < MESES_PARA_COMPARAR
    return tabela


def inicio_do_periodo(datas: pd.Series, trimestral: bool) -> pd.Series:
    """Primeiro dia do mês (ou do trimestre) de cada data."""
    return pd.to_datetime(datas).dt.to_period("Q" if trimestral else "M").dt.start_time


# ---- Balcão ---------------------------------------------------------------------------------


def somas_balcao(vendas: pd.DataFrame, chave: str = "atendente") -> pd.DataFrame:
    """Somas por pessoa a partir de analise.vendas_atendente (um pedido por linha)."""
    return (
        vendas.assign(
            com_desconto=vendas.desconto_pct > 0,
            margem=vendas.receita - vendas.custo,
        )
        .groupby(chave, as_index=False)
        .agg(
            pedidos=("numero_pedido", "count"),
            receita=("receita", "sum"),
            margem=("margem", "sum"),
            itens=("itens", "sum"),
            com_desconto=("com_desconto", "sum"),
            valor_desconto=("valor_desconto", "sum"),
            identificados=("cliente_identificado", "sum"),
        )
    )


def taxas_balcao(somas: pd.DataFrame) -> pd.DataFrame:
    """Médias e percentuais a partir das somas (por pessoa ou da equipe toda)."""
    t = somas.copy()
    t["margem_pct"] = t.margem / t.receita  # % da receita de peças do balcão
    t["ticket"] = t.receita / t.pedidos
    t["itens_por_pedido"] = t.itens / t.pedidos
    t["desconto_pct"] = t.com_desconto / t.pedidos  # % dos pedidos da pessoa
    t["identificado_pct"] = t.identificados / t.pedidos  # % dos pedidos da pessoa
    for coluna in ("pedidos", "receita", "margem", "valor_desconto"):
        t[f"{coluna}_mes"] = t[coluna] / t.meses_trabalhados
    return t


def metricas_balcao(vendas: pd.DataFrame, pessoas: pd.DataFrame) -> pd.DataFrame:
    """Uma linha por atendente que trabalhou no período, e "Não identificado" se houver.

    `vendas`: linhas de analise.vendas_atendente no período; `pessoas`: a `jornada`.
    """
    atendentes = pessoas[pessoas.funcao == "Atendente"][
        ["nome", "meses_trabalhados", "saiu", "novo", "data_desligamento"]
    ].rename(columns={"nome": "atendente"})
    tabela = atendentes.merge(somas_balcao(vendas), on="atendente", how="outer")
    tabela["novo"] = tabela.novo.astype("boolean").fillna(False).astype(bool)
    tabela["saiu"] = tabela.saiu.astype("boolean").fillna(False).astype(bool)
    numericas = ["pedidos", "receita", "margem", "itens", "com_desconto", "valor_desconto"]
    tabela[[*numericas, "identificados"]] = tabela[[*numericas, "identificados"]].fillna(0)
    return taxas_balcao(tabela).sort_values("receita", ascending=False, ignore_index=True)


def media_balcao(tabela: pd.DataFrame) -> pd.Series:
    """A equipe inteira como se fosse uma pessoa: soma tudo e recalcula as taxas.

    Por mês trabalhado, é o total dividido pelos meses de todos (quem tem cadastro).
    """
    com_meses = tabela[tabela.meses_trabalhados.notna()]
    colunas = ["pedidos", "receita", "margem", "itens", "com_desconto", "valor_desconto"]
    somas = com_meses[[*colunas, "identificados", "meses_trabalhados"]].sum().to_frame().T
    return taxas_balcao(somas).iloc[0]


# ---- Oficina --------------------------------------------------------------------------------


def somas_oficina(os_: pd.DataFrame, orcamentos: pd.DataFrame) -> pd.DataFrame:
    """Somas por mecânico de analise.os_mecanico (OS concluídas) e orcamentos_os (decididos)."""
    casada = os_.levou_item.astype("boolean")
    voltou = os_.voltou.astype("boolean")
    feitas = (
        os_.assign(
            casada_base=casada.notna(),
            casada=casada.fillna(False),
            retrabalho_base=voltou.notna(),
            retrabalho=voltou.fillna(False),
            prazo_dias=os_.dias_na_oficina.where(os_.conta_prazo),
            prazo_base=os_.conta_prazo & os_.dias_na_oficina.notna(),
        )
        .groupby("mecanico", as_index=False)
        .agg(
            os=("numero_os", "count"),
            mao_de_obra=("valor_mao_obra", "sum"),
            pecas=("valor_pecas", "sum"),
            casada_base=("casada_base", "sum"),
            casada=("casada", "sum"),
            retrabalho_base=("retrabalho_base", "sum"),
            retrabalho=("retrabalho", "sum"),
            prazo_soma=("prazo_dias", "sum"),
            prazo_base=("prazo_base", "sum"),
        )
    )
    decididos = orcamentos[orcamentos.status != "Em andamento"]
    recusas = (
        decididos.assign(
            recusado=decididos.status == "Cancelada",
            valor_recusado=decididos.valor_orcamento.where(decididos.status == "Cancelada", 0),
        )
        .groupby("mecanico", as_index=False)
        .agg(
            orcamentos=("numero_os", "count"),
            recusados=("recusado", "sum"),
            valor_recusado=("valor_recusado", "sum"),
        )
    )
    return feitas.merge(recusas, on="mecanico", how="outer")


def taxas_oficina(somas: pd.DataFrame) -> pd.DataFrame:
    """Médias e percentuais a partir das somas (por mecânico ou da equipe toda)."""
    t = somas.copy()

    def dividir(a: pd.Series, b: pd.Series) -> pd.Series:
        return a.astype(float) / b.astype(float).where(b > 0)

    t["casada_pct"] = dividir(t.casada, t.casada_base)  # % das OS com peça combinada
    t["recusa_pct"] = dividir(t.recusados, t.orcamentos)  # % dos orçamentos decididos
    t["retrabalho_pct"] = dividir(t.retrabalho, t.retrabalho_base)  # % das OS que podem voltar
    t["prazo_dias"] = dividir(t.prazo_soma, t.prazo_base)
    for coluna in ("os", "mao_de_obra"):
        t[f"{coluna}_mes"] = t[coluna] / t.meses_trabalhados
    return t


def metricas_oficina(
    os_: pd.DataFrame, orcamentos: pd.DataFrame, pessoas: pd.DataFrame
) -> pd.DataFrame:
    """Uma linha por mecânico que trabalhou no período."""
    mecanicos = pessoas[pessoas.funcao == "Mecânico"][
        ["nome", "meses_trabalhados", "saiu", "novo", "data_desligamento"]
    ].rename(columns={"nome": "mecanico"})
    tabela = mecanicos.merge(somas_oficina(os_, orcamentos), on="mecanico", how="outer")
    tabela["novo"] = tabela.novo.astype("boolean").fillna(False).astype(bool)
    tabela["saiu"] = tabela.saiu.astype("boolean").fillna(False).astype(bool)
    contagens = [
        "os", "mao_de_obra", "pecas", "casada_base", "casada", "retrabalho_base", "retrabalho",
        "prazo_soma", "prazo_base", "orcamentos", "recusados", "valor_recusado",
    ]  # fmt: skip
    tabela[contagens] = tabela[contagens].fillna(0)
    return taxas_oficina(tabela).sort_values("mao_de_obra", ascending=False, ignore_index=True)


def media_oficina(tabela: pd.DataFrame) -> pd.Series:
    """A oficina inteira como se fosse um mecânico (somas recalculadas)."""
    com_meses = tabela[tabela.meses_trabalhados.notna()]
    colunas = [
        "os", "mao_de_obra", "pecas", "casada_base", "casada", "retrabalho_base", "retrabalho",
        "prazo_soma", "prazo_base", "orcamentos", "recusados", "valor_recusado",
        "meses_trabalhados",
    ]  # fmt: skip
    return taxas_oficina(com_meses[colunas].sum().to_frame().T).iloc[0]


# ---- Destaques e pontos a desenvolver -------------------------------------------------------


@dataclass(frozen=True)
class Indicador:
    """Um indicador comparável entre pessoas, com a dica de desenvolvimento quando fica atrás."""

    coluna: str
    rotulo: str
    maior_e_melhor: bool
    tipo: str  # "moeda", "pct", "numero" ou "dias": só para formatar na tela
    dica: str  # o que fazer quando está atrás da média
    elogio: str  # como dizer que está à frente ("dá pouco desconto")
    diferenca_minima: float = 0.10  # relativa: 10% pior que a média da equipe

    def atras(self, valor: float, media: float) -> float:
        """Quanto a pessoa está atrás da média, em fração dela (negativo = à frente)."""
        if pd.isna(valor) or pd.isna(media) or media == 0:
            return 0.0
        diferenca = (media - valor) / abs(media)
        return diferenca if self.maior_e_melhor else -diferenca


INDICADORES_BALCAO = (
    Indicador(
        "receita_mes", "Faturamento por mês trabalhado", True, "moeda",
        "Ficar perto do balcão nos horários de pico e puxar conversa com quem espera.",
        "fatura acima da média",
    ),
    Indicador(
        "ticket", "Ticket médio", True, "moeda",
        "Oferecer o item que completa a compra (filtro com o óleo, câmara com o pneu).",
        "ticket médio alto",
    ),
    Indicador(
        "itens_por_pedido", "Itens por pedido", True, "numero",
        "Perguntar pela moto do cliente ajuda a lembrar do que mais ela precisa.",
        "oferece o item que completa a compra",
    ),
    Indicador(
        "margem_pct", "Margem das peças", True, "pct",
        "Dar desconto só dentro da regra e preferir oferecer itens de maior margem.",
        "boa margem nas peças",
        diferenca_minima=0.03,
    ),
    Indicador(
        "desconto_pct", "Pedidos com desconto", False, "pct",
        "Combinar com a gerência uma regra de desconto (valor mínimo, forma de pagamento).",
        "dá pouco desconto",
        diferenca_minima=0.25,
    ),
    Indicador(
        "identificado_pct", "Pedidos com cliente identificado", True, "pct",
        "Pedir o CPF ou o telefone em toda venda: é o que permite chamar o cliente de volta.",
        "identifica o cliente na venda",
    ),
)  # fmt: skip

INDICADORES_OFICINA = (
    Indicador(
        "os_mes", "OS concluídas por mês trabalhado", True, "numero",
        "Organizar as peças antes de começar e pegar a próxima OS logo que terminar.",
        "conclui muitas OS",
    ),
    Indicador(
        "mao_de_obra_mes", "Mão de obra por mês trabalhado", True, "moeda",
        "Pegar também os serviços mais completos, com acompanhamento de um colega.",
        "fatura bem a mão de obra",
    ),
    Indicador(
        "casada_pct", "OS com a peça combinada (venda casada)", True, "pct",
        "Conferir e oferecer a peça que combina com o serviço (filtro, câmara, vela).",
        "oferece a peça combinada",
    ),
    Indicador(
        "recusa_pct", "Orçamentos recusados", False, "pct",
        "Mostrar a peça gasta ao cliente e oferecer dividir o serviço em etapas.",
        "poucos orçamentos recusados",
        diferenca_minima=0.20,
    ),
    Indicador(
        "retrabalho_pct", "Retrabalho (voltou em 30 dias)", False, "pct",
        "Revisar o serviço com um colega antes de entregar a moto.",
        "pouco retrabalho",
        diferenca_minima=0.30,
    ),
    Indicador(
        "prazo_dias", "Prazo de entrega (sem troca de óleo)", False, "dias",
        "Avisar cedo quando falta peça e acompanhar as OS paradas há mais de 2 dias.",
        "entrega rápido",
        diferenca_minima=0.15,
    ),
)  # fmt: skip


def pode_comparar(tabela: pd.DataFrame, coluna_nome: str) -> pd.DataFrame:
    """Só quem tem cadastro e 3 meses ou mais no período entra nos destaques."""
    return tabela[
        tabela.meses_trabalhados.notna() & ~tabela.novo & (tabela[coluna_nome] != SEM_ATENDENTE)
    ]


def destaques(
    tabela: pd.DataFrame, coluna_nome: str, volume: str, resultado: str
) -> tuple[pd.Series, pd.Series] | None:
    """Quem lidera em volume e quem lidera em resultado (margem ou mão de obra)."""
    comparaveis = pode_comparar(tabela, coluna_nome)
    if comparaveis.empty:
        return None
    return comparaveis.loc[comparaveis[volume].idxmax()], comparaveis.loc[
        comparaveis[resultado].idxmax()
    ]


def pontos_a_desenvolver(
    linha: pd.Series, media: pd.Series, indicadores: tuple[Indicador, ...], maximo: int = 2
) -> list[tuple[Indicador, float, float]]:
    """Até `maximo` indicadores em que a pessoa está atrás da média, o mais distante primeiro."""
    atras = [
        (ind, ind.atras(linha[ind.coluna], media[ind.coluna]))
        for ind in indicadores
        if ind.coluna in linha.index
    ]
    atras = [(ind, gap) for ind, gap in atras if gap > ind.diferenca_minima]
    atras.sort(key=lambda par: -par[1])
    return [(ind, float(linha[ind.coluna]), float(media[ind.coluna])) for ind, _ in atras[:maximo]]


def pontos_fortes(
    linha: pd.Series, media: pd.Series, indicadores: tuple[Indicador, ...], maximo: int = 2
) -> list[Indicador]:
    """Até `maximo` indicadores em que a pessoa está mais à frente da média (pode ensinar)."""
    frente = [
        (ind, -ind.atras(linha[ind.coluna], media[ind.coluna]))
        for ind in indicadores
        if ind.coluna in linha.index
    ]
    frente = [(ind, gap) for ind, gap in frente if gap > ind.diferenca_minima]
    frente.sort(key=lambda par: -par[1])
    return [ind for ind, _ in frente[:maximo]]


# ---- Evolução -------------------------------------------------------------------------------


def evolucao(
    eventos: pd.DataFrame,
    coluna_nome: str,
    coluna_data: str,
    coluna_valor: str | None,
    dias: pd.DataFrame,
    trimestral: bool,
) -> pd.DataFrame:
    """Valor por mês trabalhado em cada mês (ou trimestre), por pessoa e da equipe.

    `dias`: os `dias_trabalhados` só da função comparada (atendentes ou mecânicos): a média
    da equipe divide pelos meses dessas pessoas.

    `coluna_valor=None` conta as linhas (pedidos, OS). Um mês em que a pessoa trabalhou menos
    de 1/4 (férias, admissão no fim do mês) fica de fora: dividir por quase zero explode.
    Devolve: periodo, nome, valor, meses; a equipe vem com nome = "Média da equipe".
    """
    ev = eventos.assign(
        periodo=inicio_do_periodo(eventos[coluna_data], trimestral),
        _valor=1 if coluna_valor is None else eventos[coluna_valor],
    )
    somas = ev.groupby([coluna_nome, "periodo"], as_index=False)._valor.sum()
    somas = somas.rename(columns={coluna_nome: "nome", "_valor": "valor"})
    meses = (
        dias.assign(periodo=inicio_do_periodo(dias.data, trimestral))
        .groupby(["nome", "periodo"])
        .size()
        .div(DIAS_POR_MES)
        .rename("meses")
        .reset_index()
    )
    juntos = meses.merge(somas, on=["nome", "periodo"], how="left").fillna({"valor": 0})
    meses_no_periodo = 3 if trimestral else 1
    juntos = juntos[juntos.meses >= FRACAO_MINIMA_DO_MES * meses_no_periodo]
    equipe = juntos.groupby("periodo", as_index=False)[["valor", "meses"]].sum()
    equipe["nome"] = "Média da equipe"
    tudo = pd.concat([juntos, equipe], ignore_index=True)
    tudo["por_mes"] = tudo.valor / tudo.meses
    return tudo.sort_values(["nome", "periodo"], ignore_index=True)
