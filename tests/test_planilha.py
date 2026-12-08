"""Testes da planilha modelo: gerar, ler, validar e montar o painel com os dados enviados."""

import io
import re
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import load_workbook
from streamlit.testing.v1 import AppTest

from diagnostico import principais_achados, resumo_geral, textos_resumo
from planilha import (
    ABAS,
    aplicar_de_para,
    como_texto,
    conferir_banco,
    gerar_modelo,
    ler_planilha,
    montar_banco,
    sugerir_colunas,
)

RAIZ = Path(__file__).resolve().parent.parent
PASTA_APP = RAIZ / "app"
COLUNAS_DATA = {"data", "data_cadastro", "data_abertura", "data_conclusao"}


def brutos_recentes(meses: int) -> dict[str, pd.DataFrame]:
    """CSVs da demonstração (como texto), só com os últimos `meses` de vendas e OS."""
    tabelas = {
        a.tabela: pd.read_csv(
            RAIZ / "data" / "raw" / f"{a.tabela}.csv", sep=";", dtype=str, encoding="utf-8-sig"
        )
        for a in ABAS
    }

    def datas(texto: pd.Series) -> pd.Series:
        """Os 4 formatos do ERP, um de cada vez (dayfirst erraria '2026-01-12')."""
        resultado = pd.Series(pd.NaT, index=texto.index)
        for formato in ("%d/%m/%Y", "%Y-%m-%d", "%d/%m/%y", "%d-%m-%Y"):
            lidas = pd.to_datetime(texto, format=formato, errors="coerce")
            resultado = resultado.fillna(lidas)
        return resultado

    corte = datas(tabelas["vendas"].data).max() - pd.DateOffset(months=meses)
    tabelas["vendas"] = tabelas["vendas"][datas(tabelas["vendas"].data) > corte]
    os_ = tabelas["ordens_servico"]
    tabelas["ordens_servico"] = os_[datas(os_.data_abertura) > corte]
    itens = tabelas["itens_os"]
    tabelas["itens_os"] = itens[itens.numero_os.isin(tabelas["ordens_servico"].numero_os)]
    return tabelas


def como_no_excel(texto: str | float) -> object:
    """Simula a célula que o Excel guarda ao colar o texto: data vira data, número vira número."""
    if not isinstance(texto, str):
        return None
    if re.fullmatch(r"\d{2}/\d{2}/\d{4}", texto):
        return datetime.strptime(texto, "%d/%m/%Y")
    if re.fullmatch(r"\d+(,\d+)?", texto) and not texto.startswith("0"):
        return float(texto.replace(",", "."))
    return texto


def planilha_preenchida(tabelas: dict[str, pd.DataFrame]) -> io.BytesIO:
    """A planilha modelo com cada aba preenchida, como se a pessoa tivesse colado os dados."""
    livro = load_workbook(io.BytesIO(gerar_modelo()))
    for aba in ABAS:
        folha = livro[aba.titulo]
        colunas = [c.nome for c in aba.colunas]  # na ordem do modelo, não na do CSV
        for linha in tabelas[aba.tabela].reindex(columns=colunas).itertuples(index=False):
            folha.append([como_no_excel(v) for v in linha])
    saida = io.BytesIO()
    livro.save(saida)
    saida.seek(0)
    return saida


@pytest.fixture(scope="module")
def recortes():
    return brutos_recentes(3)


@pytest.fixture(scope="module")
def banco_enviado(recortes):
    tabelas, problemas = ler_planilha(planilha_preenchida(recortes))
    assert problemas == []
    return montar_banco(tabelas)


def test_modelo_tem_instrucoes_e_uma_aba_por_tabela():
    livro = load_workbook(io.BytesIO(gerar_modelo()))
    assert livro.sheetnames == ["Instruções", *(a.titulo for a in ABAS)]
    for aba in ABAS:
        cabecalho = [c.value for c in livro[aba.titulo][1]]
        assert cabecalho == [c.nome for c in aba.colunas]
        assert livro[aba.titulo].max_row == 1  # só o cabeçalho, sem exemplos para apagar


def test_modelo_vazio_aponta_as_abas_vazias():
    _, problemas = ler_planilha(io.BytesIO(gerar_modelo()))
    assert problemas == [f"A aba **{a.titulo}** está vazia." for a in ABAS if a.obrigatoria]
    assert [a.titulo for a in ABAS if not a.obrigatoria] == ["Ordens de serviço", "Itens das OS"]


@pytest.mark.parametrize(
    ("celula", "texto"),
    [
        (datetime(2026, 11, 27), "2026-11-27"),
        (40.9, "40,9"),
        (7.0, "7"),
        (12, "12"),
        ("  PIX ", "PIX"),
        ("", None),
        (None, None),
        (float("nan"), None),
    ],
)
def test_celula_vira_texto_que_a_limpeza_entende(celula, texto):
    assert como_texto(celula) == texto


def test_aba_ou_coluna_faltando(recortes):
    livro = load_workbook(planilha_preenchida(recortes))
    del livro["Clientes"]
    livro["Produtos"].delete_cols(6)  # custo
    arquivo = io.BytesIO()
    livro.save(arquivo)
    arquivo.seek(0)
    _, problemas = ler_planilha(arquivo)
    assert problemas == [
        "Em **Produtos**, ligue as colunas obrigatórias: custo.",
        "Escolha qual aba ou arquivo tem **Clientes**.",
    ]


def test_arquivo_que_nao_e_excel():
    _, problemas = ler_planilha(io.BytesIO(b"isto nao e uma planilha"))
    assert len(problemas) == 1
    assert "Não consegui abrir" in problemas[0]


def test_planilha_do_excel_da_o_mesmo_resultado_que_os_csvs(recortes, banco_enviado):
    """Datas e números que o Excel converte precisam dar exatamente os mesmos totais."""
    direto = montar_banco(recortes)
    for sql in (
        "SELECT sum(faturamento), sum(lucro_bruto) FROM analise.faturamento_mensal",
        "SELECT count(*), sum(gasto_total) FROM analise.clientes_perfil",
        "SELECT sum(valor_estoque), count(*) FILTER (WHERE situacao = 'Sem giro') "
        "FROM analise.estoque",
    ):
        assert banco_enviado.execute(sql).fetchall() == direto.execute(sql).fetchall(), sql
    assert conferir_banco(banco_enviado) == []


def test_menos_de_dois_meses_completos():
    con = montar_banco(brutos_recentes(1))
    problemas = conferir_banco(con)
    assert any("pelo menos 2 meses" in p for p in problemas)


@pytest.mark.parametrize(
    "pagina", ["visao_geral", "estoque", "vendas", "oficina", "clientes", "equipe", "dados_brutos"]
)
def test_paginas_com_os_dados_enviados(banco_enviado, pagina):
    app = AppTest.from_file(str(PASTA_APP / "Home.py"), default_timeout=60)
    app.session_state["banco_enviado"] = banco_enviado
    app.run()
    app.switch_page(f"paginas/{pagina}.py").run()
    assert not app.exception, [e.value for e in app.exception]
    assert any("os seus dados" in m.value for m in app.markdown)  # aviso no topo
    assert not any("fictíci" in c.value for c in app.caption)


def test_voltar_aos_dados_de_demonstracao(banco_enviado):
    app = AppTest.from_file(str(PASTA_APP / "Home.py"), default_timeout=60)
    app.session_state["banco_enviado"] = banco_enviado
    app.run()
    app.button[0].click().run()
    assert "banco_enviado" not in app.session_state
    assert not any("os seus dados" in m.value for m in app.markdown)


def test_resumo_com_menos_de_um_ano_diz_o_periodo_real(banco_enviado):
    textos = textos_resumo(resumo_geral(banco_enviado), [])
    assert "nos últimos 12 meses" not in textos[0]
    assert "(todo o histórico enviado)" in textos[0]


def test_telefone_sem_ddd_recebe_o_11(recortes):
    tabelas = {k: v.copy() for k, v in recortes.items()}
    tabelas["clientes"] = (
        tabelas["clientes"].head(2).assign(telefone=["91234-5678", "(35) 99876-5432"])
    )
    con = montar_banco(tabelas)
    telefones = [t for (t,) in con.execute("SELECT telefone FROM limpo.clientes").fetchall()]
    assert telefones == ["11912345678", "35998765432"]


@pytest.fixture(scope="module")
def banco_sem_oficina(recortes):
    """Loja sem oficina: a aba de OS apagada e a de itens deixada vazia."""
    sem_oficina = {**recortes, "itens_os": recortes["itens_os"].iloc[0:0]}
    livro = load_workbook(planilha_preenchida(sem_oficina))
    del livro["Ordens de serviço"]
    arquivo = io.BytesIO()
    livro.save(arquivo)
    arquivo.seek(0)
    tabelas, problemas = ler_planilha(arquivo)
    assert problemas == []
    return montar_banco(tabelas)


def test_loja_sem_oficina_tem_so_achados_do_balcao(banco_sem_oficina):
    achados = principais_achados(banco_sem_oficina)
    assert achados
    assert all(a.pagina != "oficina" for a in achados)
    assert "Estoque fora da frota" not in [a.tema for a in achados]
    textos = textos_resumo(resumo_geral(banco_sem_oficina), achados)
    assert "**De onde vem:** tudo do balcão; não há dados de oficina." in textos


@pytest.mark.parametrize(
    "pagina", ["visao_geral", "estoque", "vendas", "oficina", "clientes", "equipe", "dados_brutos"]
)
def test_paginas_da_loja_sem_oficina(banco_sem_oficina, pagina):
    app = AppTest.from_file(str(PASTA_APP / "Home.py"), default_timeout=60)
    app.session_state["banco_enviado"] = banco_sem_oficina
    app.run()
    app.switch_page(f"paginas/{pagina}.py").run()
    assert not app.exception, [e.value for e in app.exception]
    if pagina == "oficina":
        assert "não tem ordens de serviço" in app.info[0].value
    if pagina == "visao_geral":
        assert [m.label for m in app.metric][3] == "Pedidos no balcão"


def test_itens_de_os_sem_ordens(recortes):
    livro = load_workbook(planilha_preenchida(recortes))
    folha = livro["Ordens de serviço"]
    folha.delete_rows(2, folha.max_row)
    arquivo = io.BytesIO()
    livro.save(arquivo)
    arquivo.seek(0)
    _, problemas = ler_planilha(arquivo)
    assert len(problemas) == 1
    assert "Há **Itens das OS**, mas nenhuma **Ordem de serviço**" in problemas[0]


def test_clientes_sem_dados_pessoais(recortes):
    """LGPD: o cadastro pode ir só com o código; o nome vira 'Cliente' + o código."""
    pessoais = ["nome", "cpf_cnpj", "telefone", "email"]
    folhas = {**recortes, "clientes": recortes["clientes"].drop(columns=pessoais)}
    abas = {a.tabela: a.tabela for a in ABAS}
    colunas = {a.tabela: sugerir_colunas(a, list(folhas[a.tabela].columns)) for a in ABAS}
    tabelas, problemas = aplicar_de_para(folhas, abas, colunas)
    assert problemas == []
    con = montar_banco(tabelas)
    assert conferir_banco(con) == []
    nomes = [n for (n,) in con.execute("SELECT nome FROM analise.clientes_perfil").fetchall()]
    assert nomes and all(re.fullmatch(r"Cliente \d+", n) for n in nomes)
