"""Testes do de-para: sugerir qual arquivo é cada tabela e qual coluna é cada campo do painel."""

import io

import pytest
from streamlit.testing.v1 import AppTest

from planilha import (
    ABAS,
    POR_COLUNA,
    TRADUCOES,
    aplicar_de_para,
    conferir_banco,
    ler_arquivos,
    ler_csv,
    montar_banco,
    normalizar,
    semelhanca,
    sugerir_de_para,
    sugerir_traducao,
    tipo_pelo_documento,
    valores_a_traduzir,
)
from test_planilha import PASTA_APP, brutos_recentes

PAGINAS = ["visao_geral", "estoque", "vendas", "oficina", "clientes", "equipe", "dados_brutos"]

# Como um ERP poderia exportar cada tabela: nome do arquivo e nome de cada coluna.
EXPORTACAO_ERP = {
    "vendas": (
        "Relatorio_Vendas",
        {
            "numero_pedido": "Nº Pedido",
            "data": "Dt. Emissão",
            "id_cliente": "Cód. Cliente",
            "id_vendedor": "Vendedor",
            "sku": "Cód. Produto",
            "quantidade": "Qtde",
            "preco_unitario": "Vlr. Unit.",
            "custo_unitario": "Custo Unit.",
            "desconto_pct": "Desconto",
            "forma_pagamento": "Forma de Pagamento",
        },
    ),
    "produtos": (
        "Cadastro de Produtos",
        {
            "sku": "Código",
            "descricao": "Descrição",
            "categoria": "Grupo",
            "marca": "Fabricante",
            "compatibilidade": "Aplicação",
            "custo": "Preço de Custo",
            "preco_venda": "Preço de Venda",
            "estoque_atual": "Saldo Estoque",
            "estoque_minimo": "Estoque Mín.",
            "data_cadastro": "Data Cadastro",
            "situacao": "Situação",
        },
    ),
    "clientes": (
        "clientes_export",
        {
            "id_cliente": "Código",
            "nome": "Nome / Razão Social",
            "cpf_cnpj": "CPF/CNPJ",
            "tipo_pessoa": "Tipo",
            "telefone": "Celular",
            "email": "E-mail",
            "cidade": "Município",
            "uf": "UF",
            "data_cadastro": "Cadastrado em",
        },
    ),
    "ordens_servico": (
        "OS",
        {
            "numero_os": "Nº OS",
            "data_abertura": "Data Entrada",
            "data_conclusao": "Data Saída",
            "status": "Situação",
            "id_cliente": "Cliente",
            "moto": "Veículo",
            "placa": "Placa",
            "servico": "Serviço",
            "mecanico": "Técnico",
            "valor_mao_obra": "Mão de Obra",
            "forma_pagamento": "Pagamento",
        },
    ),
    "itens_os": (
        "Pecas_OS",
        {
            "numero_os": "OS",
            "sku": "Produto",
            "quantidade": "Quant.",
            "preco_unitario": "Valor Unitário",
            "custo_unitario": "Custo",
        },
    ),
}


@pytest.fixture(scope="module")
def recortes():
    return brutos_recentes(3)


@pytest.fixture(scope="module")
def exportacao(recortes):
    """Um CSV por tabela, com os nomes do 'ERP', separadores e codificações diferentes."""
    arquivos = []
    for aba in ABAS:
        nome, colunas = EXPORTACAO_ERP[aba.tabela]
        dados = recortes[aba.tabela].rename(columns=colunas)
        separador = "," if aba.tabela == "clientes" else ";"
        codificacao = "latin-1" if aba.tabela == "produtos" else "utf-8-sig"
        arquivo = io.BytesIO(dados.to_csv(sep=separador, index=False).encode(codificacao))
        arquivo.name = f"{nome}.csv"
        arquivos.append(arquivo)
    folhas, problemas = ler_arquivos(arquivos)
    assert problemas == []
    return folhas


def test_normalizar_tira_acento_pontuacao_e_maiusculas():
    assert normalizar("Vlr. Unitário (R$)") == "vlr unitario r"
    assert normalizar("Nº Pedido") == "no pedido"


def test_semelhanca():
    assert semelhanca("Qtde", "qtde") == 1
    assert semelhanca("Data de emissão", "data emissao") > 0.8
    assert semelhanca("Placa", "Quantidade") < 0.5


def test_ler_csv_descobre_separador_e_acentos():
    for separador, codificacao in [(";", "utf-8"), (",", "latin-1"), ("\t", "utf-8-sig")]:
        texto = f"Código{separador}Descrição\nA1{separador}Óleo\n"
        lido = ler_csv(texto.encode(codificacao))
        assert list(lido.columns) == ["Código", "Descrição"]
        assert lido.iloc[0].tolist() == ["A1", "Óleo"]


def test_sugestao_reconhece_a_exportacao_do_erp(exportacao):
    abas, colunas = sugerir_de_para(exportacao)
    for aba in ABAS:
        nome, esperado = EXPORTACAO_ERP[aba.tabela]
        assert abas[aba.tabela] == nome
        assert colunas[aba.tabela] == esperado, aba.tabela


def test_exportacao_do_erp_da_o_mesmo_painel(exportacao, recortes):
    abas, colunas = sugerir_de_para(exportacao)
    tabelas, problemas = aplicar_de_para(exportacao, abas, colunas)
    assert problemas == []
    enviado, direto = montar_banco(tabelas), montar_banco(recortes)
    for sql in (
        "SELECT sum(faturamento), sum(lucro_bruto) FROM analise.faturamento_mensal",
        "SELECT count(*), sum(gasto_total) FROM analise.clientes_perfil",
    ):
        assert enviado.execute(sql).fetchall() == direto.execute(sql).fetchall(), sql


def test_mesma_folha_para_duas_tabelas(exportacao):
    abas, colunas = sugerir_de_para(exportacao)
    abas["itens_os"] = abas["vendas"]
    _, problemas = aplicar_de_para(exportacao, abas, colunas)
    assert problemas[0].startswith("**Relatorio_Vendas** foi escolhida para Vendas e Itens")


@pytest.mark.parametrize(
    ("documento", "tipo"),
    [("12.345.678/0001-90", "PJ"), ("123.456.789-00", "PF"), (None, "PF")],
)
def test_tipo_pelo_documento(documento, tipo):
    assert tipo_pelo_documento(documento) == tipo


@pytest.fixture(scope="module")
def banco_so_obrigatorias(recortes):
    """Arquivos só com as colunas obrigatórias: as outras recebem o valor padrão."""
    folhas = {aba.titulo: recortes[aba.tabela] for aba in ABAS}
    abas = {aba.tabela: aba.titulo for aba in ABAS}
    colunas = {
        aba.tabela: {c.nome: (c.nome if c.obrigatoria else None) for c in aba.colunas}
        for aba in ABAS
    }
    tabelas, problemas = aplicar_de_para(folhas, abas, colunas)
    assert problemas == []
    assert set(tabelas["vendas"].desconto_pct) == {"0"}
    assert set(tabelas["ordens_servico"].status) == {"Concluída"}
    con = montar_banco(tabelas)
    assert conferir_banco(con) == []
    return con


def test_cpf_e_cnpj_definem_o_tipo_quando_nao_ha_coluna_de_tipo(recortes):
    folhas = {aba.titulo: recortes[aba.tabela] for aba in ABAS}
    abas = {aba.tabela: aba.titulo for aba in ABAS}
    colunas = {aba.tabela: {c.nome: c.nome for c in aba.colunas} for aba in ABAS}
    colunas["clientes"]["tipo_pessoa"] = None
    tabelas, _ = aplicar_de_para(folhas, abas, colunas)
    clientes = tabelas["clientes"]
    com_documento = clientes[clientes.cpf_cnpj.notna()]
    original = recortes["clientes"].loc[com_documento.index]
    assert (com_documento.tipo_pessoa == original.tipo_pessoa).all()


@pytest.mark.parametrize("pagina", PAGINAS)
def test_paginas_so_com_colunas_obrigatorias(banco_so_obrigatorias, pagina):
    app = AppTest.from_file(str(PASTA_APP / "Home.py"), default_timeout=60)
    app.session_state["banco_enviado"] = banco_so_obrigatorias
    app.run()
    app.switch_page(f"paginas/{pagina}.py").run()
    assert not app.exception, [e.value for e in app.exception]


# ---- Tradução dos valores de status ----
STATUS_DO_ERP = {"Concluída": "Finalizada", "Cancelada": "Cancelado", "Em andamento": "Em aberto"}


def ordens_com_status(recortes, troca: dict[str, str]):
    """As tabelas da demonstração com o status das OS escrito de outro jeito."""
    folhas = {aba.titulo: recortes[aba.tabela] for aba in ABAS}
    ordens = recortes["ordens_servico"].copy()
    ordens["status"] = ordens.status.map(lambda s: troca.get(s, s))
    folhas["Ordens de serviço"] = ordens
    abas = {aba.tabela: aba.titulo for aba in ABAS}
    colunas = {aba.tabela: {c.nome: c.nome for c in aba.colunas} for aba in ABAS}
    return folhas, abas, colunas


@pytest.mark.parametrize(
    ("valor", "opcao"),
    [
        ("Finalizada", "Concluída"),
        ("OS Fechada", "Concluída"),
        ("concluida", "Concluída"),
        ("Cancelado", "Cancelada"),
        ("Orçamento recusado", "Cancelada"),
        ("Orçamento cancelado", "Cancelada"),
        ("Não aprovado", "Cancelada"),
        ("Em aberto", "Em andamento"),
        ("Aguardando peça", "Em andamento"),
        ("Xyz", None),
    ],
)
def test_sugestao_de_status(valor, opcao):
    assert sugerir_traducao(TRADUCOES[0], [valor]) == {valor: opcao}


def test_status_traduzido_da_o_mesmo_painel(recortes):
    folhas, abas, colunas = ordens_com_status(recortes, STATUS_DO_ERP)
    assert [v for v, _ in valores_a_traduzir(TRADUCOES[0], folhas["Ordens de serviço"].status)] == [
        "Finalizada",
        "Cancelado",
        "Em aberto",
    ]
    tabelas, problemas = aplicar_de_para(folhas, abas, colunas)
    assert problemas == []
    assert set(tabelas["ordens_servico"].status) == {"Concluída", "Cancelada", "Em andamento"}
    enviado, direto = montar_banco(tabelas), montar_banco(recortes)
    sql = "SELECT sum(faturamento), sum(qtd_os) FROM analise.faturamento_mensal"
    assert enviado.execute(sql).fetchall() == direto.execute(sql).fetchall()


def test_status_desconhecido_pede_traducao(recortes):
    folhas, abas, colunas = ordens_com_status(recortes, {"Cancelada": "Xyz"})
    _, problemas = aplicar_de_para(folhas, abas, colunas)
    assert problemas == ["Em **Status das OS**, diga o que significa: 'Xyz'."]
    tabelas, problemas = aplicar_de_para(
        folhas, abas, colunas, {"ordens_servico.status": {"Xyz": "Cancelada"}}
    )
    assert problemas == []
    assert (tabelas["ordens_servico"].status == "Cancelada").sum() == (
        recortes["ordens_servico"].status == "Cancelada"
    ).sum()


# ---- Tradução das formas de pagamento ----
PAGAMENTO_DO_ERP = {
    "Cartão de crédito": "Crédito 3x",
    "Cartão de débito": "Débito",
    "PIX": "Pix",
    "Dinheiro": "Espécie",
    "Boleto 28 dias": "Boleto",
}


def com_pagamento(recortes, troca: dict[str, str]):
    """As tabelas da demonstração com a forma de pagamento escrita de outro jeito."""
    folhas = {aba.titulo: recortes[aba.tabela].copy() for aba in ABAS}
    for titulo in ("Vendas", "Ordens de serviço"):
        folhas[titulo]["forma_pagamento"] = folhas[titulo].forma_pagamento.map(
            lambda f: troca.get(f, f)
        )
    abas = {aba.tabela: aba.titulo for aba in ABAS}
    colunas = {aba.tabela: {c.nome: c.nome for c in aba.colunas} for aba in ABAS}
    return folhas, abas, colunas


@pytest.mark.parametrize(
    ("valor", "opcao"),
    [
        ("Cartão Crédito", "Cartão de crédito"),
        ("CREDITO 3X", "Cartão de crédito"),
        ("Cartão de Débito Maestro", "Cartão de débito"),
        ("PIX QR Code", "PIX"),
        ("Transferência", "PIX"),
        ("Espécie", "Dinheiro"),
        ("Boleto 30 dias", "Boleto 28 dias"),
        ("Crediário", "Outra"),  # crediário da loja não é cartão de crédito
        ("Cheque", "Outra"),
        ("Cartão", None),  # crédito ou débito? a pessoa decide
    ],
)
def test_sugestao_de_forma_de_pagamento(valor, opcao):
    traducao = POR_COLUNA["vendas.forma_pagamento"]
    assert sugerir_traducao(traducao, [valor]) == {valor: opcao}


def test_pagamento_traduzido_da_as_mesmas_taxas(recortes):
    folhas, abas, colunas = com_pagamento(recortes, PAGAMENTO_DO_ERP)
    tabelas, problemas = aplicar_de_para(folhas, abas, colunas)
    assert problemas == []
    enviado, direto = montar_banco(tabelas), montar_banco(recortes)
    sql = "SELECT * FROM analise.recebimentos ORDER BY forma_pagamento"
    assert enviado.execute(sql).fetchall() == direto.execute(sql).fetchall()


def test_pagamento_ambiguo_pede_traducao_e_vazio_vira_nao_informado(recortes):
    folhas, abas, colunas = com_pagamento(recortes, {"Cartão de crédito": "Cartão"})
    folhas["Vendas"].loc[folhas["Vendas"].index[:3], "forma_pagamento"] = None
    _, problemas = aplicar_de_para(folhas, abas, colunas)
    assert problemas == [
        "Em **Formas de pagamento das vendas**, diga o que significa: 'Cartão'.",
        "Em **Formas de pagamento das OS**, diga o que significa: 'Cartão'.",
    ]
    escolha = {"Cartão": "Cartão de crédito"}
    tabelas, problemas = aplicar_de_para(
        folhas,
        abas,
        colunas,
        {"vendas.forma_pagamento": escolha, "ordens_servico.forma_pagamento": escolha},
    )
    assert problemas == []
    assert (tabelas["vendas"].forma_pagamento == "Não informado").sum() == 3
