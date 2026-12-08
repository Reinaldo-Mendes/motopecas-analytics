"""Testes das views de métricas (src/sql/04 a 12).

Parte 1: um cenário pequeno, montado à mão, em que cada resultado esperado foi calculado
"na ponta do lápis" (ver comentários). Parte 2: conferência contra o gabarito do gerador.

Cenário (data de referência = 30/06/2026, a última data com movimento):

Produtos   custo  preço  estoque  mínimo  vendas
P-B          50    100      20       2    7 un. em 30/06/26 (balcão) + 1 un. na OS de 01/01/26
P-A          10     20       2       5    10 un. em 01/06/26
P-E          10     20       0       1    3 un. em 20/06/26
P-C           5     10      10       1    4 un. em 12/12/25 (200 dias antes da referência)
P-D          20     40       3       1    nunca vendeu (cadastro 01/01/25)

Clientes
1 João (PF)      7 OS de troca de óleo a cada 30 dias, de 01/01/26 a 30/06/26 -> motoboy ativo
2 Ana (PF)       3 compras no balcão (12/12/25, 01/06/26 com 10% de desconto, 20/06/26)
                 + 1 OS CANCELADA de R$ 999 (orçamento caro)
3 Transp. (PJ)   1 compra no balcão (30/06/26), paga no cartão de crédito -> frota
4 Pedro (PF)     6 OS a cada 30 dias, de 03/08/25 a 31/12/25 -> motoboy que sumiu
"""

from datetime import date, timedelta

import duckdb
import pandas as pd
import pytest

from conftest import valor
from pipeline import PASTA_SQL, construir_banco

REFERENCIA = date(2026, 6, 30)


def data_br(d: date) -> str:
    """Data no formato que o ERP exporta."""
    return d.strftime("%d/%m/%Y")


def montar_csvs(pasta) -> None:
    """Escreve os 5 CSVs do cenário no mesmo formato 'sujo' do ERP."""
    produtos = pd.DataFrame(
        [
            ("P-B", "50,00", "100,00", 20, 2),
            ("P-A", "10,00", "20,00", 2, 5),
            ("P-E", "10,00", "20,00", 0, 1),
            ("P-C", "5,00", "10,00", 10, 1),
            ("P-D", "20,00", "40,00", 3, 1),
        ],
        columns=["sku", "custo", "preco_venda", "estoque_atual", "estoque_minimo"],
    )
    produtos = produtos.assign(
        descricao=produtos.sku,
        categoria="Teste",
        marca="X",
        compatibilidade="Universal",
        data_cadastro="2025-01-01",
    )
    clientes = pd.DataFrame(
        {
            "id_cliente": [1, 2, 3, 4],
            "nome": ["João Motoboy", "Ana Pessoal", "Transportes X Ltda", "Pedro Sumido"],
            "cpf_cnpj": [
                "111.111.111-11",
                "222.222.222-22",
                "33.333.333/0001-33",
                "444.444.444-44",
            ],
            "tipo_pessoa": ["PF", "PF", "PJ", "PF"],
            "telefone": ["35911111111", "35922222222", "35933333333", "35944444444"],
            "email": "",
            "cidade": "Serra Alta",
            "uf": "MG",
            "data_cadastro": "01/01/2025",
        }
    )
    vendas = pd.DataFrame(
        [
            (1, data_br(date(2026, 6, 30)), 3, "P-B", 7, "100,00"),
            (2, data_br(date(2026, 6, 1)), 2, "P-A", 10, "20,00"),
            (3, data_br(date(2026, 6, 20)), 2, "P-E", 3, "20,00"),
            (4, data_br(date(2025, 12, 12)), 2, "P-C", 4, "10,00"),
        ],
        columns=["numero_pedido", "data", "id_cliente", "sku", "quantidade", "preco_unitario"],
    ).assign(
        desconto_pct=["0,00", "0,10", "0,00", "0,00"],
        forma_pagamento=["Cartão de crédito", "PIX", "PIX", "PIX"],
    )

    ordens = []
    for cliente, inicio, vezes in [(1, date(2026, 1, 1), 7), (4, date(2025, 8, 3), 6)]:
        for k in range(vezes):
            d = inicio + timedelta(days=30 * k)
            ordens.append((cliente, d, "Concluída", "25,00", f"PLACA{cliente}"))
    ordens.append((2, date(2026, 6, 15), "Cancelada", "999,00", "PLACA2"))
    ordens = pd.DataFrame(
        ordens, columns=["id_cliente", "data", "status", "valor_mao_obra", "placa"]
    )
    ordens = ordens.assign(
        numero_os=range(1, len(ordens) + 1),
        data_abertura=ordens.data.map(data_br),
        data_conclusao=ordens.data.map(data_br),
        moto="Honda CG 160",
        servico="Troca de óleo",
        mecanico="Marcos",
        forma_pagamento="PIX",
    ).drop(columns="data")
    itens_os = pd.DataFrame(
        {"numero_os": [1], "sku": ["P-B"], "quantidade": [1], "preco_unitario": ["100,00"]}
    )

    for nome, df in [
        ("produtos", produtos),
        ("clientes", clientes),
        ("vendas", vendas),
        ("ordens_servico", ordens),
        ("itens_os", itens_os),
    ]:
        df.to_csv(pasta / f"{nome}.csv", sep=";", index=False)


@pytest.fixture(scope="module")
def cenario(tmp_path_factory):
    """Banco construído a partir do cenário montado à mão."""
    pasta = tmp_path_factory.mktemp("cenario")
    montar_csvs(pasta)
    conexao = duckdb.connect(construir_banco(pasta, pasta / "cenario.duckdb"), read_only=True)
    yield conexao
    conexao.close()


def linha(con, sql: str) -> dict:
    """Primeira linha de uma consulta como dicionário {coluna: valor}."""
    cursor = con.execute(sql)
    colunas = [c[0] for c in cursor.description]
    return dict(zip(colunas, cursor.fetchone(), strict=True))


# ---- Parte 1: cenário calculado à mão ------------------------------------------------


def test_data_de_referencia_e_a_ultima_movimentacao(cenario):
    ref = linha(cenario, "SELECT * FROM analise.referencia")
    assert ref["data_referencia"] == REFERENCIA
    assert ref["data_inicial"] == date(2025, 8, 3)  # 1ª OS do Pedro, que não tem peça


def test_curva_abc(cenario):
    # Receita 12m: P-B 800, P-A 200, P-E 60, P-C 40, P-D 0 -> total 1100.
    # Acumulado antes de cada item: P-B 0 (A), P-A 800 < 880 (A), P-E 1000 < 1045 (B),
    # P-C 1060 >= 1045 (C), P-D sem receita (C).
    classes = dict(cenario.execute("SELECT sku, classe_abc FROM analise.estoque").fetchall())
    assert classes == {"P-B": "A", "P-A": "A", "P-E": "B", "P-C": "C", "P-D": "C"}


def test_situacao_do_estoque(cenario):
    situacao = dict(cenario.execute("SELECT sku, situacao FROM analise.estoque").fetchall())
    assert situacao == {
        "P-B": "Ok",  # 20 em estoque, vendendo
        "P-A": "Repor",  # 2 < mínimo 5 e vendeu nos últimos 90 dias
        "P-E": "Em falta",  # zerado e vendeu nos últimos 90 dias
        "P-C": "Sem giro",  # 200 dias sem vender, 10 na prateleira
        "P-D": "Sem giro",  # nunca vendeu
    }


def test_dias_sem_venda_valor_parado_e_cobertura(cenario):
    p_c = linha(cenario, "SELECT * FROM analise.estoque WHERE sku = 'P-C'")
    p_d = linha(cenario, "SELECT * FROM analise.estoque WHERE sku = 'P-D'")
    p_b = linha(cenario, "SELECT * FROM analise.estoque WHERE sku = 'P-B'")
    assert p_c["dias_sem_venda"] == 200
    # nunca vendeu e foi cadastrado (01/01/25) antes do histórico: conta desde o início dos dados
    assert p_d["dias_sem_venda"] == 331  # 03/08/25 -> 30/06/26
    assert p_c["valor_estoque"] == 50  # 10 un. x R$ 5
    assert p_d["valor_estoque"] == 60  # 3 un. x R$ 20
    assert p_b["cobertura_dias"] == 257  # 20 un. / (7 un. em 90 dias) = 257,1 dias


def test_compras_da_curva_a(cenario):
    # A = P-B e P-A. P-B: 20 em estoque contra 7 / 90 x 30 = 2,3 por mês -> não entra.
    # P-A: estoque 2 < mínimo 5. Vende 10 / 90 x 30 = 3,33 -> 4 un., abaixo do mínimo 5, então
    # vale o mínimo: comprar 5 - 2 = 3 un. x R$ 10. P-E está em falta, mas é classe B.
    compras = cenario.execute(
        "SELECT sku, urgencia, qtd_sugerida, valor_compra FROM analise.compras_curva_a"
    ).fetchall()
    assert compras == [("P-A", "Repor", 3, 30)]


def test_faturamento_de_junho(cenario):
    junho = linha(cenario, "SELECT * FROM analise.faturamento_mensal WHERE mes = '2026-06-01'")
    assert junho["pecas_balcao"] == 960  # 700 + 200 + 60
    assert junho["pecas_oficina"] == 0
    assert junho["mao_de_obra"] == 25  # só a OS de 30/06; a cancelada (R$ 999) fica fora
    assert junho["faturamento"] == 985
    assert junho["custo_pecas"] == 480  # 7x50 + 10x10 + 3x10
    assert junho["margem_pecas"] == 480
    assert junho["lucro_bruto"] == 505
    assert junho["qtd_pedidos"] == 3
    assert junho["qtd_os"] == 1
    assert junho["mes_completo"]


def test_mes_so_com_mao_de_obra_aparece_e_mes_parcial_e_sinalizado(cenario):
    agosto = linha(cenario, "SELECT * FROM analise.faturamento_mensal WHERE mes = '2025-08-01'")
    assert agosto["faturamento"] == 25
    assert not agosto["mes_completo"]  # dados começam em 03/08


def test_os_cancelada_nao_entra_em_nada(cenario):
    assert valor(cenario, "SELECT sum(mao_de_obra) FROM analise.faturamento_mensal") == 13 * 25


def test_perfil_e_status_dos_clientes(cenario):
    clientes = {
        r[0]: r[1:]
        for r in cenario.execute(
            "SELECT id_cliente, perfil, status, qtd_visitas, intervalo_medio_dias "
            "FROM analise.clientes_perfil"
        ).fetchall()
    }
    assert clientes[1] == ("Motoboy", "Ativo", 7, 30)
    assert clientes[2] == ("Uso pessoal", "Ativo", 3, 95)  # (20/06/26 - 12/12/25) / 2
    assert clientes[3][:2] == ("Frota", "Ativo")
    assert clientes[4] == ("Motoboy", "Inativo", 6, 30)  # 181 dias sem vir > 4 x 30


@pytest.fixture(scope="module")
def cenario_cliente_desde(tmp_path_factory):
    """O cenário de cima + 3 clientes com balcão e OS em datas diferentes (banco separado).

    5 Carla   OS concluída em 15/01/26, balcão em 10/03/26 -> a OS vem primeiro
    6 Bruno   balcão em 05/02/26, OS concluída em 20/04/26 -> o balcão vem primeiro
    7 Davi    OS CANCELADA em 10/09/25, balcão em 10/05/26 -> a cancelada não conta
    """
    pasta = tmp_path_factory.mktemp("cliente_desde")
    montar_csvs(pasta)

    def acrescentar(nome: str, linhas: list[dict]) -> None:
        df = pd.read_csv(pasta / f"{nome}.csv", sep=";", dtype=str)
        pd.concat([df, pd.DataFrame(linhas)]).to_csv(pasta / f"{nome}.csv", sep=";", index=False)

    acrescentar(
        "clientes",
        [
            {
                "id_cliente": i,
                "nome": n,
                "cpf_cnpj": doc,
                "tipo_pessoa": "PF",
                "telefone": f"3595555555{i}",
                "uf": "MG",
                "data_cadastro": "01/01/2025",
            }
            for i, n, doc in [
                (5, "Carla Desde", "555.555.555-55"),
                (6, "Bruno Desde", "666.666.666-66"),
                (7, "Davi Desde", "777.777.777-77"),
            ]
        ],
    )
    acrescentar(
        "vendas",
        [
            {
                "numero_pedido": p,
                "data": data_br(d),
                "id_cliente": c,
                "sku": "P-B",
                "quantidade": 1,
                "preco_unitario": "100,00",
                "desconto_pct": "0,00",
                "forma_pagamento": "PIX",
            }
            for p, c, d in [
                (5, 5, date(2026, 3, 10)),
                (6, 6, date(2026, 2, 5)),
                (7, 7, date(2026, 5, 10)),
            ]
        ],
    )
    acrescentar(
        "ordens_servico",
        [
            {
                "numero_os": n,
                "id_cliente": c,
                "data_abertura": data_br(d),
                "data_conclusao": data_br(d),
                "status": s,
                "valor_mao_obra": "25,00",
                "placa": f"PLACA{c}",
                "moto": "Honda CG 160",
                "servico": "Troca de óleo",
                "mecanico": "Marcos",
                "forma_pagamento": "PIX",
            }
            for n, c, d, s in [
                (101, 5, date(2026, 1, 15), "Concluída"),
                (102, 6, date(2026, 4, 20), "Concluída"),
                (103, 7, date(2025, 9, 10), "Cancelada"),
            ]
        ],
    )
    conexao = duckdb.connect(construir_banco(pasta, pasta / "desde.duckdb"), read_only=True)
    yield conexao
    conexao.close()


def test_cliente_desde(cenario_cliente_desde):
    """Mês da primeira visita (balcão ou OS concluída); no 1º mês do histórico, 'ou antes'.

    O histórico começa em 03/08/25 (a primeira OS de Pedro).
    """
    desde = dict(
        cenario_cliente_desde.execute(
            "SELECT id_cliente, cliente_desde FROM analise.clientes_perfil"
        ).fetchall()
    )
    assert desde == {
        1: "jan/2026",  # João: só OS, a primeira em 01/01/26
        2: "dez/2025",  # Ana: só balcão (a OS cancelada não conta), o primeiro em 12/12/25
        3: "jun/2026",  # Transportes: uma compra no balcão
        4: "ago/2025 ou antes",  # Pedro: a primeira OS é o primeiro dia do histórico
        5: "jan/2026",  # Carla: OS 15/01/26 antes do balcão 10/03/26
        6: "fev/2026",  # Bruno: balcão 05/02/26 antes da OS 20/04/26
        7: "mai/2026",  # Davi: a OS cancelada de set/25 é ignorada
    }


def test_rfm_do_cenario(cenario):
    """percent_rank com 4 clientes = (posição - 1) / 3 -> notas 1, 2, 4 e 5 (6 vira 5).

    Visitas 7, 3, 1, 6 -> F 5, 2, 1, 4.  Gasto 275, 300, 700, 150 -> M 2, 4, 5, 1.
    Cliente 4: 181 dias sem vir / ritmo de 30 = 6x -> R1, mas veio há menos de 1 ano.
    """
    rfm = {
        r[0]: r[1:]
        for r in cenario.execute(
            "SELECT id_cliente, codigo_rfm, segmento FROM analise.clientes_rfm"
        ).fetchall()
    }
    assert rfm[1] == ("552", "Fiéis")  # média de F e M = 3,5
    assert rfm[2] == ("524", "Fiéis")
    assert rfm[3] == ("515", "Novos")  # primeira visita há menos de 90 dias
    assert rfm[4] == ("141", "Quase perdidos")


def test_segmentos_rfm():
    """Ritmo de 30 dias para todos, referência em 30/11/26.

    Visitas e gasto: E (1; 50) < C = D (2; 100) < A = B = F (10; 1000). Empatados têm a mesma
    nota: posições 1, 2, 2, 4, 4, 4 de 6 -> percent_rank 0; 0,2; 0,2; 0,6; 0,6; 0,6 -> notas
    1, 2, 2, 4, 4, 4.
    """
    con = duckdb.connect()
    con.execute("""
        CREATE SCHEMA analise;
        CREATE VIEW analise.referencia AS SELECT DATE '2026-11-30' AS data_referencia;
        CREATE TABLE analise.clientes_perfil AS
        SELECT *, qtd_visitas AS qtd_visitas_rfm FROM (VALUES
            ('A', 10, 1000, 100, DATE '2025-01-01'),  -- 3,3x o ritmo -> R2
            ('B', 10, 1000, 10, DATE '2025-01-01'),   -- dentro do ritmo -> R5
            ('C', 2, 100, 50, DATE '2025-01-01'),     -- 1,7x -> R3
            ('D', 2, 100, 90, DATE '2025-01-01'),     -- 3x -> R2
            ('E', 1, 50, 20, DATE '2026-11-10'),      -- primeira visita há 20 dias
            ('F', 10, 1000, 400, DATE '2024-01-01')   -- valioso, mas não vem há mais de 1 ano
        ) AS t(nome, qtd_visitas, gasto_rfm, dias_desde_ultima_visita, primeira_visita),
        (SELECT 30 AS intervalo_habitual);
    """)
    con.execute((PASTA_SQL / "12_metricas_rfm.sql").read_text(encoding="utf-8"))
    rfm = con.execute(
        "SELECT nome, codigo_rfm, segmento, prioridade FROM analise.clientes_rfm ORDER BY nome"
    ).fetchall()
    assert rfm == [
        ("A", "244", "Não pode perder", 1),
        ("B", "544", "Campeões", 5),
        ("C", "322", "Ocasionais", 8),
        ("D", "222", "Esfriando", 2),
        ("E", "511", "Novos", 7),
        ("F", "144", "Perdidos", 4),
    ]


def test_sumindo_e_um_conceito_so(con):
    """Sumindo = fora do ritmo ('Em risco' ou 'Inativo') E veio no último ano.

    Quem está fora do ritmo há mais de 1 ano é 'Perdidos', e só ele.
    """
    divergentes = valor(
        con,
        """
        SELECT count(*) FROM analise.clientes_rfm
        WHERE sumindo <> (status IN ('Em risco', 'Inativo') AND dias_desde_ultima_visita <= 365)
           OR (segmento = 'Perdidos')
              <> (status IN ('Em risco', 'Inativo') AND dias_desde_ultima_visita > 365)
        """,
    )
    assert divergentes == 0
    assert valor(con, "SELECT count(*) FROM analise.clientes_rfm WHERE sumindo") > 0
    assert valor(con, "SELECT count(*) FROM analise.clientes_rfm WHERE segmento IS NULL") == 0


def test_gasto_do_cliente_inclui_pecas_e_mao_de_obra(cenario):
    gastos = dict(
        cenario.execute("SELECT id_cliente, gasto_total FROM analise.clientes_perfil").fetchall()
    )
    assert gastos[1] == 7 * 25 + 100
    assert gastos[2] == 200 + 60 + 40  # a OS cancelada não conta


def test_troca_de_oleo_prevista(cenario):
    # João: trocas a cada 30 dias, a última em 30/06/26 -> próxima em 30/07/26 (em dia).
    # Pedro: última em 31/12/25 -> deveria ter voltado em 30/01/26, 151 dias atrás.
    # Ana nunca trocou óleo: fica fora.
    trocas = {
        r[0]: r[1:]
        for r in cenario.execute(
            "SELECT id_cliente, intervalo_dias, proxima_troca, dias_para_troca, situacao "
            "FROM analise.clientes_troca_oleo"
        ).fetchall()
    }
    assert set(trocas) == {1, 4}
    assert trocas[1] == (30, date(2026, 7, 30), 30, "Em dia")
    assert trocas[4] == (30, date(2026, 1, 30), -151, "Muito atrasada")


def test_desconto_reconstroi_o_preco_cheio(cenario):
    # Pedido 2: 10 un. a R$ 20,00 já com 10% de desconto -> preço cheio R$ 22,22 por un.
    # Desconto dado = 200 / 0,9 - 200 = R$ 22,22.
    pedido = linha(cenario, "SELECT * FROM analise.pedidos_desconto WHERE numero_pedido = 2")
    assert pedido["receita"] == 200
    assert pedido["valor_desconto"] == pytest.approx(22.22, abs=0.01)
    total = valor(cenario, "SELECT sum(valor_desconto) FROM analise.pedidos_desconto")
    assert total == pytest.approx(22.22, abs=0.01)  # os outros pedidos não tiveram desconto


def test_custo_das_formas_de_pagamento(cenario):
    # Documentos em 12 meses: pedidos 700 (crédito) + 200 + 60 + 40 e OS concluídas
    # 7 x 25 + 100 de peça (João) + 6 x 25 (Pedro) = R$ 1.425,00 no total.
    formas = {
        r[0]: r[1:]
        for r in cenario.execute(
            "SELECT forma_pagamento, faturamento, custo_estimado, participacao "
            "FROM analise.recebimentos"
        ).fetchall()
    }
    faturamento, custo, participacao = formas["Cartão de crédito"]
    assert faturamento == 700
    assert float(custo) == pytest.approx(700 * 0.032)  # DuckDB devolve Decimal
    assert float(participacao) == pytest.approx(700 / 1425)
    assert formas["PIX"][1] == 0


def test_cancelamento_por_faixa_de_orcamento(cenario):
    # 13 OS até R$ 150 (12 de R$ 25 e uma de R$ 125), nenhuma cancelada;
    # 1 OS de R$ 999 (faixa acima de R$ 500), cancelada.
    faixas = {
        r[0]: r[1:]
        for r in cenario.execute(
            "SELECT faixa_orcamento, qtd_os, qtd_canceladas, taxa_cancelamento, valor_perdido "
            "FROM analise.cancelamento_por_faixa"
        ).fetchall()
    }
    assert faixas["1. Até R$ 150"] == (13, 0, 0, 0)
    assert faixas["4. Acima de R$ 500"] == (1, 1, 1, 999)


def test_venda_casada_sem_o_item(cenario):
    # Nenhuma troca de óleo levou filtro (o cenário nem tem filtro): taxa 0 e, sem preço de
    # referência, potencial 0 (e não NULL).
    oleo = linha(
        cenario,
        "SELECT * FROM analise.oficina_venda_casada WHERE servico = 'Troca de óleo'",
    )
    assert oleo["qtd_os"] == 13
    assert oleo["taxa_atual"] == 0
    assert oleo["receita_potencial_12m"] == 0


def test_oficina_por_dia_da_semana(cenario):
    # Jun/2026: dias abertos 01 (seg), 20 (sáb) e 30 (ter, com 1 OS).
    # A OS cancelada de 15/06 não conta nem abre o dia.
    junho = cenario.execute(
        "SELECT dia_semana, dias_abertos, qtd_os, media_os FROM analise.oficina_dia_semana "
        "WHERE mes = '2026-06-01' ORDER BY dia_semana"
    ).fetchall()
    assert junho == [(1, 1, 0, 0), (2, 1, 1, 1), (6, 1, 0, 0)]


def test_sazonalidade_usa_receita_por_dia_aberto(cenario):
    # 16 dias abertos (13 de OS + 3 só de balcão) e 1.100 de peças -> média 68,75 por dia.
    # Junho: 960 em 3 dias = 320 por dia.
    junho = linha(cenario, "SELECT * FROM analise.sazonalidade_categoria WHERE mes_ano = 6")
    assert float(junho["receita_por_dia"]) == pytest.approx(320)
    assert float(junho["variacao"]) == pytest.approx(320 / 68.75 - 1)


def test_cascata_do_resultado(cenario):
    # Faturamento 1.425; desconto 22,22; custo 8x50 + 10x10 + 3x10 + 4x5 = 550;
    # taxa: 700 no crédito x 3,2% = 22,40. Sobra = 1425 - 550 - 22,40.
    etapas = {
        k: float(v) for k, v in linha(cenario, "SELECT * FROM analise.cascata_resultado").items()
    }
    assert etapas["faturamento"] == 1425
    assert etapas["preco_cheio"] == pytest.approx(1447.22, abs=0.01)
    assert etapas["custo_pecas"] == 550
    assert etapas["lucro_bruto"] == 875
    assert etapas["taxas"] == pytest.approx(22.40)
    assert etapas["sobra"] == pytest.approx(852.60)


# ---- Parte 2: dados completos x gabarito do gerador ----------------------------------


def test_perfil_descoberto_bate_com_o_real(con, verdade):
    real = verdade.clientes[["id_cliente", "perfil"]]
    inferido = con.execute("""
        SELECT id_cliente, perfil AS perfil_inferido, qtd_visitas
        FROM analise.clientes_perfil
        WHERE qtd_visitas >= 6  -- com poucas visitas não dá para saber a frequência
    """).df()
    juntos = inferido.merge(real, on="id_cliente")
    juntos["perfil"] = juntos.perfil.map(
        {"motoboy": "Motoboy", "pessoal": "Uso pessoal", "frota": "Frota"}
    )
    acerto = (juntos.perfil == juntos.perfil_inferido).mean()
    assert acerto >= 0.95


def test_encalhados_do_gerador_aparecem_sem_giro(con, verdade):
    encalhados = verdade.produtos.loc[
        verdade.produtos.sem_giro & (verdade.produtos.estoque_atual > 0), "sku"
    ]
    sem_giro = {
        r[0]
        for r in con.execute(
            "SELECT sku FROM analise.estoque WHERE situacao = 'Sem giro'"
        ).fetchall()
    }
    assert set(encalhados) <= sem_giro


def test_faturamento_mensal_soma_o_total(con):
    total_mensal = valor(con, "SELECT sum(faturamento) FROM analise.faturamento_mensal")
    pecas = valor(con, "SELECT sum(receita) FROM analise.itens_vendidos")
    mao = valor(con, "SELECT sum(valor_mao_obra) FROM analise.ordens_concluidas")
    assert total_mensal == pecas + mao


def test_fator_de_epoca_exige_os_dois_anos():
    """Banco mínimo de 2 anos, 1 un. por dia, até 26/11/26 (todo dia aberto).

    "Pico" vende 2 un. por dia em dezembro nos dois anos; "Acaso", só no segundo. "Queda" e
    "Filtros" vendem 1 por dia, mas nada em dezembro; "Filtros" é categoria que só aumenta.
    Pico: média (365 + 31) / 365 = 1,0849; dezembro = 2 / 1,0849 = 1,8434 (os outros meses ficam
    7,8% abaixo, menos que os 15% mínimos -> fator 1).
    Próximos 30 dias = 4 de novembro + 26 de dezembro -> (4 + 26 x 1,8434) / 30 = 1,7310.
    """
    con = duckdb.connect()
    con.execute("""
        CREATE SCHEMA analise;
        CREATE TABLE analise.itens_vendidos AS
        SELECT categoria, d::DATE AS data,
            CASE
                WHEN month(d) <> 12 THEN 1
                WHEN categoria IN ('Queda', 'Filtros') THEN 0
                WHEN categoria = 'Pico' OR d > DATE '2025-11-26' THEN 2
                ELSE 1
            END AS quantidade
        FROM range(DATE '2024-11-27', DATE '2026-11-27', INTERVAL 1 DAY) AS t(d),
            (VALUES ('Pico'), ('Acaso'), ('Queda'), ('Filtros')) AS c(categoria);
        CREATE VIEW analise.dias_abertos AS SELECT DISTINCT data FROM analise.itens_vendidos;
        CREATE VIEW analise.referencia AS
        SELECT max(data) AS data_referencia, min(data) AS data_inicial FROM analise.itens_vendidos;
        CREATE TABLE analise.estoque AS
        SELECT 'S-' || categoria AS sku, categoria, 'A' AS classe_abc, 'Ok' AS situacao,
            35 AS estoque_atual, 5 AS estoque_minimo, 90 AS qtd_vendida_90d, 10.0 AS custo,
            1000 AS receita_12m
        FROM (VALUES ('Pico'), ('Acaso'), ('Queda'), ('Filtros')) AS c(categoria);
    """)
    con.execute((PASTA_SQL / "11_compras.sql").read_text(encoding="utf-8"))
    ajustes = dict(con.execute("SELECT categoria, ajuste FROM analise.ajuste_epoca").fetchall())
    assert ajustes["Pico"] == pytest.approx(1.7310, abs=0.0001)
    assert ajustes["Acaso"] == 1
    # Queda: dezembro com fator 0 -> só os 4 dias de novembro contam: 4 / 30.
    assert ajustes["Queda"] == pytest.approx(4 / 30)
    assert ajustes["Filtros"] == 1  # mesma queda, mas a categoria só aumenta
    # Pico: 1 un./dia x 30 x 1,731 = 51,9 -> 52 - 35 = 17 un. e dura 35 / 1,731 = 20 dias.
    # Acaso: 30 un. em 30 dias, com 35 no estoque -> não precisa comprar.
    compras = con.execute(
        "SELECT sku, urgencia, qtd_sugerida, dura_dias FROM analise.compras_curva_a"
    ).fetchall()
    assert compras == [("S-Pico", "Acaba em breve", 17, 20)]


def test_ajuste_de_epoca_encontra_o_dezembro_dos_acessorios(con):
    ajustes = dict(con.execute("SELECT categoria, ajuste FROM analise.ajuste_epoca").fetchall())
    # O gerador multiplica os acessórios por 2,5 em dezembro, mas o item adicional que um
    # atendente oferece o ano todo (suporte, luva, capa) engrossa a base: o pico medido é menor.
    assert 1.3 < ajustes["Acessórios"] < 2.4
    assert all(0.7 < a < 1.3 for c, a in ajustes.items() if c != "Acessórios")
    # nos dados, óleo e filtros cairiam: sem a regra, o teste abaixo falharia
    assert ajustes["Óleo e lubrificantes"] == ajustes["Filtros"] == 1


def test_sem_dois_anos_de_historico_nao_ha_ajuste(cenario):
    assert valor(cenario, "SELECT max(ajuste) FROM analise.ajuste_epoca") == 1
    assert valor(cenario, "SELECT min(ajuste) FROM analise.ajuste_epoca") == 1


def test_compras_da_curva_a_cobrem_a_meta(con):
    """Depois da compra, todo item dura a meta e respeita o mínimo; nenhum urgente fica fora."""
    compras = con.execute("SELECT * FROM analise.compras_curva_a").df()
    assert set(compras.urgencia) == {"Em falta", "Repor", "Acaba em breve"}
    depois = compras.estoque_atual + compras.qtd_sugerida
    assert (compras.qtd_sugerida > 0).all()
    assert (depois >= compras.venda_prevista.astype(float) - 1e-9).all()
    assert (depois >= compras.estoque_minimo).all()
    em_breve = compras[compras.urgencia == "Acaba em breve"]
    assert (em_breve.estoque_atual >= em_breve.estoque_minimo).all()
    urgentes = valor(
        con,
        """
        SELECT count(*) FROM analise.estoque
        WHERE classe_abc = 'A' AND situacao IN ('Em falta', 'Repor')""",
    )
    assert urgentes == len(compras) - len(em_breve)


def test_classe_a_concentra_80_por_cento(con):
    participacao_a = valor(
        con,
        """
        SELECT sum(receita_12m) FILTER (WHERE classe_abc = 'A') / sum(receita_12m)
        FROM analise.estoque""",
    )
    assert 0.80 <= participacao_a <= 0.85


def test_cancelamento_cresce_com_o_orcamento(con):
    # O gerador faz o cliente desistir mais quando o orçamento é caro
    taxas = [
        r[0]
        for r in con.execute(
            "SELECT taxa_cancelamento FROM analise.cancelamento_por_faixa ORDER BY faixa_orcamento"
        ).fetchall()
    ]
    assert taxas == sorted(taxas)
    assert taxas[-1] > 5 * taxas[0]


def test_mecanico_mais_lento_e_o_ultimo_contratado(con, verdade):
    mais_lento = valor(con, "SELECT arg_max(mecanico, dias_medios) FROM analise.oficina_prazo")
    ultimo = verdade.ordens_servico.groupby("mecanico").data_abertura.min().idxmax()
    assert mais_lento == ultimo


def test_filtro_na_troca_de_oleo_bate_com_o_gerador(con):
    # O gerador põe filtro em 35% das trocas de óleo
    taxa = valor(
        con,
        "SELECT taxa_atual FROM analise.oficina_venda_casada WHERE servico = 'Troca de óleo'",
    )
    assert 0.30 <= taxa <= 0.40


def test_ritmo_de_troca_dos_motoboys_e_mensal(con):
    # Motoboy troca óleo a cada ~30 dias no gerador
    mediana = valor(
        con,
        "SELECT median(intervalo_dias) FROM analise.clientes_troca_oleo WHERE perfil = 'Motoboy'",
    )
    assert 25 <= mediana <= 35


def test_desconto_concentrado_em_uma_atendente(con):
    # No gerador, uma atendente dá desconto em ~55% dos pedidos; as outras, em ~8%
    por_vendedor = con.execute("""
        SELECT v.id_vendedor, sum(d.valor_desconto) AS valor
        FROM analise.pedidos_desconto AS d
        JOIN (SELECT DISTINCT numero_pedido, id_vendedor FROM limpo.vendas) AS v
            USING (numero_pedido)
        GROUP BY 1
    """).df()
    assert por_vendedor.valor.max() / por_vendedor.valor.sum() > 0.6


def test_inicio_do_historico_vem_da_configuracao(con):
    """A data inicial que o painel lê dos dados é a que src/config.py manda gerar."""
    from config import MESES_HISTORICO, data_inicio_historico

    assert valor(con, "SELECT data_inicial FROM analise.referencia") == data_inicio_historico()
    assert valor(con, "SELECT meses_historico FROM analise.configuracao") == MESES_HISTORICO


def test_margem_usa_o_custo_da_epoca(con):
    """Com o custo de hoje nas vendas antigas, a margem de 2022 despencaria."""
    margens = con.execute("""
        SELECT year(data) AS ano, sum(receita - custo_total) / sum(receita) AS margem
        FROM analise.itens_vendidos
        GROUP BY 1 ORDER BY 1
    """).fetchall()
    valores = [m for _, m in margens]
    assert max(valores) - min(valores) < 0.04
    assert all(0.33 < m < 0.45 for m in valores)


def test_item_fora_de_linha_sem_saldo_fica_fora_do_estoque(con):
    inativos = valor(con, "SELECT count(*) FROM limpo.produtos WHERE situacao = 'Inativo'")
    no_estoque = valor(con, "SELECT count(*) FROM analise.estoque WHERE fora_de_linha")
    com_saldo = valor(
        con,
        "SELECT count(*) FROM limpo.produtos WHERE situacao = 'Inativo' AND estoque_atual > 0",
    )
    assert inativos > no_estoque == com_saldo > 0
    em_falta = valor(
        con, "SELECT count(*) FROM analise.estoque WHERE fora_de_linha AND situacao = 'Em falta'"
    )
    assert em_falta == 0


def test_participacoes_somam_100_por_cento(con):
    assert valor(con, "SELECT sum(participacao) FROM analise.recebimentos") == pytest.approx(1)
    os_moto = valor(con, "SELECT sum(participacao_os) FROM analise.estoque_por_moto")
    parado_moto = valor(con, "SELECT sum(participacao_parado) FROM analise.estoque_por_moto")
    assert os_moto == pytest.approx(1)
    assert parado_moto == pytest.approx(1)
