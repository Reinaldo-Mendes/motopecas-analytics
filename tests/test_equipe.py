"""Testes da página Equipe: meses trabalhados, somas por pessoa e os achados da equipe.

Regra principal: somando as pessoas, chega-se ao total da loja (o mesmo número das outras
páginas). Os testes com o banco usam os últimos 12 meses, como os cartões da Visão geral.
"""

from datetime import date, timedelta

import pandas as pd
import pytest

from conftest import valor
from diagnostico import principais_achados, resumo_cancelamentos, resumo_descontos
from equipe import (
    DIAS_POR_MES,
    INDICADORES_BALCAO,
    destaques,
    dias_trabalhados,
    evolucao,
    jornada,
    media_balcao,
    metricas_balcao,
    metricas_oficina,
    pontos_a_desenvolver,
)

DOZE_MESES = "> (SELECT data_referencia FROM analise.referencia) - 365"


# ---- Meses trabalhados (cenário montado à mão) ----------------------------------------------

CADASTRO = pd.DataFrame(
    {
        "id_funcionario": ["1", "2", "3"],
        "nome": ["Ana", "Bia", "Caio"],
        "funcao": ["Atendente", "Atendente", "Mecânico"],
        "data_admissao": pd.to_datetime(["2026-01-01", "2026-06-01", "2024-01-01"]),
        # Ana sai em 31/03 (último dia); Caio saiu antes do período
        "data_desligamento": pd.to_datetime(["2026-03-31", None, "2025-12-31"]),
    }
)
FERIAS = pd.DataFrame(
    {
        "id_funcionario": ["1"],
        "inicio": pd.to_datetime(["2026-02-01"]),
        "fim": pd.to_datetime(["2026-02-28"]),
    }
)
INICIO, FIM = date(2026, 1, 15), date(2026, 6, 30)


def test_mes_trabalhado_desconta_ferias_e_tempo_fora():
    """Ana: 15 a 31/01 (17 dias) + fevereiro de férias (0) + março (31) = 48 dias.
    Bia: junho inteiro (30). Caio saiu antes do período: não aparece."""
    tabela = jornada(CADASTRO, FERIAS, INICIO, FIM).set_index("nome")
    assert tabela.dias.to_dict() == {"Ana": 48, "Bia": 30}
    assert tabela.loc["Ana", "meses_trabalhados"] == pytest.approx(48 / DIAS_POR_MES)
    assert tabela.saiu.to_dict() == {"Ana": True, "Bia": False}
    assert tabela.novo.all()  # as duas com menos de 3 meses no período


def test_ninguem_conta_dia_de_ferias():
    dias = dias_trabalhados(CADASTRO, FERIAS, INICIO, FIM)
    ana = dias[dias.nome == "Ana"].data
    assert not ana.between("2026-02-01", "2026-02-28").any()
    assert ana.max() == pd.Timestamp("2026-03-31")  # o dia do desligamento ainda conta


def test_media_da_equipe_na_evolucao_divide_pelos_meses_de_todos():
    """Junho: Ana já saiu; Bia vendeu R$ 300 em 30 dias -> R$ 300 / (30 / 30,4) por mês."""
    vendas = pd.DataFrame(
        {
            "atendente": ["Ana", "Ana", "Bia"],
            "data": pd.to_datetime(["2026-01-20", "2026-03-10", "2026-06-05"]),
            "receita": [100.0, 200.0, 300.0],
        }
    )
    dias = dias_trabalhados(CADASTRO, FERIAS, INICIO, FIM)
    serie = evolucao(vendas, "atendente", "data", "receita", dias, trimestral=False)
    equipe = serie[serie.nome == "Média da equipe"].set_index("periodo")
    assert equipe.loc["2026-06-01", "por_mes"] == pytest.approx(300 / (30 / DIAS_POR_MES))
    # janeiro: Ana trabalhou 17 dias (mais de 1/4 do mês) e entra; fevereiro, de férias, não
    ana = serie[serie.nome == "Ana"].set_index("periodo")
    assert pd.Timestamp("2026-02-01") not in ana.index
    assert ana.loc["2026-01-01", "por_mes"] == pytest.approx(100 / (17 / DIAS_POR_MES))


def test_novo_fica_fora_dos_destaques():
    tabela = pd.DataFrame(
        {
            "atendente": ["Veterana", "Novata"],
            "meses_trabalhados": [12.0, 1.0],
            "novo": [False, True],
            "receita_mes": [10_000.0, 50_000.0],
            "margem_mes": [4_000.0, 20_000.0],
        }
    )
    vende, margem = destaques(tabela, "atendente", "receita_mes", "margem_mes")
    assert vende.atendente == margem.atendente == "Veterana"


# ---- Somas por pessoa = total da loja (banco gerado) -----------------------------------------


@pytest.fixture(scope="module")
def pessoas(con):
    data_inicial, data_referencia = con.execute(
        "SELECT data_inicial, data_referencia FROM analise.referencia"
    ).fetchone()
    inicio = max(data_inicial, data_referencia - timedelta(days=364))
    cadastro = con.execute("SELECT * FROM analise.equipe").df()
    ferias = con.execute("SELECT * FROM limpo.ferias").df()
    return jornada(cadastro, ferias, inicio, data_referencia)


@pytest.fixture(scope="module")
def balcao(con, pessoas):
    vendas = con.execute(f"SELECT * FROM analise.vendas_atendente WHERE data {DOZE_MESES}").df()
    return metricas_balcao(vendas, pessoas)


@pytest.fixture(scope="module")
def oficina(con, pessoas):
    os_ = con.execute(f"SELECT * FROM analise.os_mecanico WHERE data_abertura {DOZE_MESES}").df()
    orc = con.execute(f"SELECT * FROM analise.orcamentos_os WHERE data_abertura {DOZE_MESES}").df()
    return metricas_oficina(os_, orc, pessoas)


def test_soma_dos_atendentes_e_o_total_do_balcao(con, balcao):
    receita, pedidos = con.execute(f"""
        SELECT sum(receita), count(DISTINCT numero_documento) FROM analise.itens_vendidos
        WHERE origem = 'Balcão' AND data {DOZE_MESES}
    """).fetchone()
    assert balcao.receita.sum() == pytest.approx(float(receita), rel=1e-9)
    assert balcao.pedidos.sum() == pedidos
    assert "Não identificado" not in set(balcao.atendente)  # toda venda tem atendente


def test_descontos_por_atendente_somam_o_cartao_da_visao_geral(con, balcao):
    cartao = resumo_descontos(con)["valor_desconto"]
    assert balcao.valor_desconto.sum() == pytest.approx(float(cartao), rel=1e-9)
    achado = next(a for a in principais_achados(con) if a.tema == "Desconto sem critério")
    assert achado.valor == f"R$ {balcao.valor_desconto.sum() / 1000:.1f} mil".replace(".", ",")


def test_soma_dos_mecanicos_e_o_total_da_oficina(con, oficina):
    qtd, mao = con.execute(f"""
        SELECT count(*), sum(valor_mao_obra) FROM analise.ordens_concluidas
        WHERE data_abertura {DOZE_MESES}
    """).fetchone()
    assert oficina.os.sum() == qtd
    assert oficina.mao_de_obra.sum() == pytest.approx(float(mao), rel=1e-9)
    recusado = resumo_cancelamentos(con)["valor_perdido"]
    assert oficina.valor_recusado.sum() == pytest.approx(float(recusado), rel=1e-9)
    casada = valor(con, "SELECT sum(qtd_com_item) FROM analise.oficina_venda_casada")
    assert oficina.casada.sum() == casada


def test_prazo_por_mecanico_tem_a_mesma_definicao_da_oficina(con, oficina):
    view = con.execute("SELECT mecanico, dias_medios FROM analise.oficina_prazo").df()
    juntos = view.merge(oficina[["mecanico", "prazo_dias"]], on="mecanico")
    assert len(juntos) == len(view)
    assert juntos.prazo_dias.to_numpy() == pytest.approx(juntos.dias_medios.to_numpy())


def test_quem_trabalhou_no_periodo(pessoas):
    """Nos últimos 12 meses: 3 atendentes ativos + a que saiu há 3 meses; 4 mecânicos."""
    atendentes = pessoas[pessoas.funcao == "Atendente"].set_index("nome")
    assert len(atendentes) == 4
    assert atendentes.saiu.sum() == 1
    assert atendentes.novo.sum() == 1  # o contratado há 2 meses
    assert (pessoas.funcao == "Mecânico").sum() == 4
    assert (pessoas.meses_trabalhados <= 12.01).all()


# ---- Achados da equipe ------------------------------------------------------------------------


def test_quem_mais_fatura_nao_e_quem_mais_deixa_margem(balcao):
    """O achado principal do balcão: volume e margem com pessoas diferentes."""
    vende, margem = destaques(balcao, "atendente", "receita_mes", "margem_mes")
    assert vende.atendente != margem.atendente
    assert vende.desconto_pct > 2 * margem.desconto_pct  # quem fatura mais dá mais desconto
    assert margem.itens_por_pedido > vende.itens_por_pedido  # quem deixa margem oferece mais


def test_achado_do_balcao_nao_depende_de_um_mes(con, pessoas):
    """Sem o melhor mês de cada atendente, os líderes continuam os mesmos.

    Protege contra um mês atípico (ex.: alguém sozinho no balcão) criar o achado.
    """
    vendas = con.execute(f"SELECT * FROM analise.vendas_atendente WHERE data {DOZE_MESES}").df()
    vendas["margem"] = vendas.receita - vendas.custo
    dias = dias_trabalhados(
        con.execute("SELECT * FROM analise.equipe").df(),
        con.execute("SELECT * FROM limpo.ferias").df(),
        vendas.data.min(),
        vendas.data.max(),
    )
    lideres = {}
    for coluna in ("receita", "margem"):
        serie = evolucao(vendas, "atendente", "data", coluna, dias[dias.funcao == "Atendente"],
                         trimestral=False)  # fmt: skip
        serie = serie[(serie.nome != "Média da equipe")]
        sem_pico = serie.drop(serie.groupby("nome").por_mes.idxmax())
        comparaveis = pessoas[(pessoas.funcao == "Atendente") & ~pessoas.novo].nome
        totais = sem_pico[sem_pico.nome.isin(comparaveis)].groupby("nome")[["valor", "meses"]]
        por_mes = totais.sum().valor / totais.sum().meses
        lideres[coluna] = por_mes.idxmax()
    assert lideres["receita"] != lideres["margem"]


def test_novato_deixa_mais_vendas_sem_cliente(balcao):
    novato = balcao[balcao.novo].iloc[0]
    demais = balcao[~balcao.novo].identificados.sum() / balcao[~balcao.novo].pedidos.sum()
    assert novato.identificado_pct < 0.7 * demais
    media = media_balcao(balcao)
    pontos = [ind.coluna for ind, _, _ in pontos_a_desenvolver(novato, media, INDICADORES_BALCAO)]
    assert "identificado_pct" in pontos


def test_retrabalho_e_maior_no_ultimo_contratado(oficina):
    ativos = oficina[~oficina.saiu].set_index("mecanico")
    assert ativos.retrabalho_pct.idxmax() == "Diego Santos"
    assert 0.01 < oficina.retrabalho.sum() / oficina.retrabalho_base.sum() < 0.10


def test_retrabalho_encontra_as_voltas_em_garantia(con):
    """A volta em garantia (mão de obra R$ 0, sem peças) tem que achar a OS original."""
    achadas = valor(
        con,
        """
        SELECT avg((EXISTS (
            SELECT 1 FROM analise.os_mecanico AS o
            WHERE o.voltou AND o.servico = g.servico
              AND g.data_abertura BETWEEN o.data_abertura + 1 AND o.data_abertura + 30
        ))::INTEGER)
        FROM analise.ordens_concluidas AS g
        WHERE g.valor_mao_obra = 0 AND g.valor_pecas = 0
          AND g.data_abertura <= (SELECT data_referencia FROM analise.referencia) - 30
          AND g.servico NOT IN (SELECT servico FROM analise.servicos_periodicos)
    """,
    )
    assert achadas > 0.95


def test_recusa_maior_no_mecanico_que_explica_pior(oficina):
    ativos = oficina[~oficina.saiu & ~oficina.novo].set_index("mecanico")
    assert ativos.recusa_pct.idxmax() == "Wellington Costa"


def test_venda_casada_menor_no_ultimo_contratado(oficina):
    ativos = oficina[~oficina.saiu].set_index("mecanico")
    assert ativos.casada_pct.idxmin() == "Diego Santos"
