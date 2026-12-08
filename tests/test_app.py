"""Smoke test do dashboard: cada página precisa rodar sem erro com o banco real.

AppTest executa o app do Streamlit sem navegador (como um teste de integração). O teste abre o
ponto de entrada (Home.py, que monta o menu) e navega para cada página, como um usuário faria.
"""

import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

PASTA_APP = Path(__file__).resolve().parent.parent / "app"
TITULOS = {
    "visao_geral.py": "Motopeças",
    "estoque.py": "Estoque",
    "vendas.py": "Vendas e margem",
    "oficina.py": "Oficina",
    "clientes.py": "Clientes",
    "equipe.py": "Equipe",
    "dados_brutos.py": "Dados brutos",
    "seus_dados.py": "Seus dados",
}


def test_todas_as_paginas_estao_no_teste():
    assert set(TITULOS) == {p.name for p in (PASTA_APP / "paginas").glob("*.py")}


@pytest.mark.parametrize(("pagina", "titulo"), TITULOS.items())
def test_pagina_roda_sem_erro(pagina, titulo):
    app = AppTest.from_file(str(PASTA_APP / "Home.py"), default_timeout=60).run()
    app.switch_page(f"paginas/{pagina}").run()
    assert not app.exception, [e.value for e in app.exception]
    assert app.title[0].value == titulo  # confirma que trocou mesmo de página
    if pagina != "seus_dados.py":  # sem planilha enviada, essa página só tem as instruções
        assert app.metric, "a página deveria mostrar KPIs"


def test_visao_geral_e_a_pagina_inicial():
    app = AppTest.from_file(str(PASTA_APP / "Home.py"), default_timeout=60).run()
    assert not app.exception, [e.value for e in app.exception]
    assert app.title[0].value == "Motopeças"


def test_curva_abc_destaca_o_que_comprar():
    app = AppTest.from_file(str(PASTA_APP / "Home.py"), default_timeout=60).run()
    app.switch_page("paginas/estoque.py").run()
    nomes = [
        traco.get("name", "")
        for g in app.get("plotly_chart")
        for traco in json.loads(g.proto.spec)["data"]
    ]
    for urgencia in ("Em falta", "Repor", "Acaba em breve"):
        assert any(n.startswith(f"{urgencia} (") for n in nomes), urgencia
    app.segmented_control(key="grafico_abc").set_value("Curva inteira").run()
    assert not app.exception, [e.value for e in app.exception]


def tipos_de_grafico(app) -> list[str]:
    """Tipo do primeiro traço de cada gráfico da página, lido do JSON enviado ao navegador."""
    return [json.loads(g.proto.spec)["data"][0]["type"] for g in app.get("plotly_chart")]


@pytest.mark.parametrize(
    ("pagina", "chave", "opcao", "tipo_antes", "tipo_depois"),
    [
        ("visao_geral", "grafico_faturamento_visao_geral", "Linhas", "bar", "scatter"),
        ("vendas", "grafico_origem", "Barras", "pie", "bar"),
        ("vendas", "grafico_pagamento", "Pizza", "bar", "pie"),
        ("vendas", "grafico_sazonalidade", "Linhas", "heatmap", "scatter"),
        ("clientes", "grafico_rfm", "Grade R × F", "bar", "heatmap"),
    ],
)
def test_seletor_troca_o_grafico(pagina, chave, opcao, tipo_antes, tipo_depois):
    app = AppTest.from_file(str(PASTA_APP / "Home.py"), default_timeout=60).run()
    app.switch_page(f"paginas/{pagina}.py").run()
    antes = tipos_de_grafico(app)
    app.segmented_control(key=chave).set_value(opcao).run()
    assert not app.exception, [e.value for e in app.exception]
    depois = tipos_de_grafico(app)
    assert depois.count(tipo_antes) == antes.count(tipo_antes) - 1
    assert depois.count(tipo_depois) == antes.count(tipo_depois) + 1


@pytest.mark.parametrize(
    ("pagina", "chave"),
    [
        ("visao_geral", "periodo_faturamento_visao_geral"),
        ("vendas", "periodo_vendas"),
        ("oficina", "periodo_oficina"),
        ("equipe", "periodo_equipe"),
    ],
)
def test_filtro_de_periodo_em_todas_as_opcoes(pagina, chave):
    """12 meses, 24 meses e 5 anos rodam; nos 5 anos o tempo vira trimestre (até 24 pontos)."""
    app = AppTest.from_file(str(PASTA_APP / "Home.py"), default_timeout=60).run()
    app.switch_page(f"paginas/{pagina}.py").run()
    assert app.segmented_control(key=chave).options == ["12 meses", "24 meses", "5 anos"]
    for opcao in ("24 meses", "5 anos"):
        app.segmented_control(key=chave).set_value(opcao).run()
        assert not app.exception, [e.value for e in app.exception]
    if pagina == "visao_geral":
        barras = [
            json.loads(g.proto.spec)["data"][0]
            for g in app.get("plotly_chart")
            if json.loads(g.proto.spec)["data"][0]["type"] == "bar"
        ]
        assert any(len(b["x"]) == 21 and "tri" in b["x"][0] for b in barras)  # 4º tri/2021…
