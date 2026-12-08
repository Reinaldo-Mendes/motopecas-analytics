"""Mede o desempenho do painel e guarda os números principais da Visão geral.

Uso:
    uv run python scripts/medir_desempenho.py
    uv run python scripts/medir_desempenho.py --saida medicao.json
    uv run python scripts/medir_desempenho.py --comparar medicao_anterior.json

O que mede:
- tempo do pipeline (CSVs -> banco DuckDB), que remonta data/motopecas.duckdb;
- tamanho de cada CSV bruto;
- tempo de carga de cada página, sem navegador (AppTest do Streamlit), incluindo a troca de
  período na página Equipe;
- os números da Visão geral (faturamento, clientes, achados), para ver se uma mudança nos
  dados mexeu no que o dono da loja vê.

Os tempos variam 0,1 a 0,2 s entre uma rodada e outra (ruído da máquina).
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "src"))

import duckdb  # noqa: E402

from diagnostico import (  # noqa: E402
    principais_achados,
    resumo_clientes,
    resumo_estoque,
    resumo_geral,
    resumo_meses,
    resumo_troca_oleo,
)
from formatacao import formatar_moeda, formatar_numero, formatar_pct  # noqa: E402
from pipeline import CAMINHO_BANCO, PASTA_BRUTOS, construir_banco  # noqa: E402

PAGINAS = ("vendas", "oficina", "clientes", "estoque", "equipe")
FILTRO_DA_EQUIPE = "periodo_equipe"  # chave do seletor de período da página Equipe
RUIDO_SEGUNDOS = 0.3  # na comparação, diferença de tempo menor que isso não conta como mudança


def cronometrar(funcao) -> tuple[object, float]:
    """Roda a função e devolve (resultado, segundos)."""
    inicio = time.perf_counter()
    resultado = funcao()
    return resultado, round(time.perf_counter() - inicio, 1)


def numeros_da_visao_geral(con: duckdb.DuckDBPyConnection) -> dict:
    """Os números que aparecem na Visão geral, como valores (não texto formatado)."""
    geral = resumo_geral(con)
    mes = resumo_meses(con)["atual"]
    oleo = resumo_troca_oleo(con)
    inicio, fim = con.execute(
        "SELECT data_inicial, data_referencia FROM analise.referencia"
    ).fetchone()
    return {
        "periodo": f"{inicio} a {fim}",
        "faturamento_12m": float(geral["faturamento_12m"]),
        "faturamento_12m_anteriores": float(geral["faturamento_anterior"]),
        "lucro_bruto_12m": float(geral["lucro_12m"]),
        "pct_balcao": geral["pct_balcao"],
        "pct_pecas_oficina": geral["pct_pecas_oficina"],
        "pct_mao_de_obra": geral["pct_mao_de_obra"],
        "clientes_no_historico": geral["clientes_total"],
        "clientes_ativos": geral["clientes_ativos"],
        "clientes_sumindo": geral["qtd_sumindo"],
        "clientes_sumindo_com_telefone": resumo_clientes(con)["sumindo_com_telefone"],
        "ultimo_mes": str(mes["mes"]),
        "ultimo_mes_faturamento": float(mes["faturamento"]),
        "ultimo_mes_lucro_bruto": float(mes["lucro_bruto"]),
        "ultimo_mes_margem_pecas": mes["margem_pecas_pct"],
        "ultimo_mes_os": mes["qtd_os"],
        "troca_de_oleo_na_semana": oleo["qtd_esta_semana"] + oleo["qtd_atrasada"],
        "itens_em_falta": resumo_estoque(con)["qtd_em_falta"],
        "achados": {a.tema: a.valor for a in principais_achados(con)},
    }


def tempos_das_paginas() -> dict[str, float]:
    """Carga de cada página sem navegador; na Equipe, também a troca para cada período."""
    from streamlit.testing.v1 import AppTest  # só aqui: importar o Streamlit demora

    tempos = {}

    def conferir(app: AppTest) -> AppTest:
        assert not app.exception, [e.value for e in app.exception]
        return app

    app, tempos["visao_geral (primeira carga)"] = cronometrar(
        lambda: AppTest.from_file(str(RAIZ / "app" / "Home.py"), default_timeout=120).run()
    )
    conferir(app)
    for pagina in PAGINAS:
        _, tempos[pagina] = cronometrar(lambda p=pagina: app.switch_page(f"paginas/{p}.py").run())
        conferir(app)
    # a Equipe recalcula tudo ao trocar o período: mede cada opção além da padrão
    for periodo in app.segmented_control(key=FILTRO_DA_EQUIPE).options[1:]:
        _, tempos[f"equipe ({periodo})"] = cronometrar(
            lambda p=periodo: app.segmented_control(key=FILTRO_DA_EQUIPE).set_value(p).run()
        )
        conferir(app)
    return tempos


def medir() -> dict:
    """Roda o pipeline, lê os números e cronometra as páginas."""
    with contextlib.redirect_stdout(io.StringIO()):  # esconde o "ok" de cada arquivo SQL
        _, segundos_pipeline = cronometrar(construir_banco)
    with duckdb.connect(CAMINHO_BANCO, read_only=True) as con:
        numeros = numeros_da_visao_geral(con)
    return {
        "segundos_pipeline": segundos_pipeline,
        "csv_kb": {
            p.name: round(p.stat().st_size / 1024) for p in sorted(PASTA_BRUTOS.glob("*.csv"))
        },
        "segundos_paginas": tempos_das_paginas(),
        "visao_geral": numeros,
    }


def mostrar_valor(chave: str, valor) -> str:
    """Valor no padrão brasileiro: pct_ = percentual, faturamento/lucro = R$."""
    if isinstance(valor, str) or valor is None:
        return str(valor)
    if chave.startswith("pct_") or chave.endswith("margem_pecas"):
        return formatar_pct(valor)
    if any(p in chave for p in ("faturamento", "lucro")):
        return formatar_moeda(valor, 0)
    return formatar_numero(valor, 1 if isinstance(valor, float) else 0)


def linhas_do_relatorio(atual: dict, anterior: dict | None = None) -> list[str]:
    """Relatório em texto; com `anterior`, uma coluna "antes" ao lado."""

    def linha(rotulo: str, agora: str, antes: str | None, mudou: bool) -> str:
        if anterior is None:
            return f"  {rotulo:<34} {agora}"
        marca = "  <- mudou" if mudou else ""
        return f"  {rotulo:<34} {antes or '-':>16}  ->  {agora}{marca}"

    def secao(titulo: str, dados: dict, dados_antes: dict, formatar, tolerancia=0.0) -> list:
        """`tolerancia`: diferença numérica que ainda conta como "igual" (ruído)."""
        saida = [titulo]
        for chave in dict.fromkeys([*dados_antes, *dados]):  # ordem: antes, depois os novos
            agora = formatar(chave, dados[chave]) if chave in dados else "-"
            antes = formatar(chave, dados_antes[chave]) if chave in dados_antes else None
            if tolerancia and chave in dados and dados_antes.get(chave) is not None:
                mudou = abs(dados[chave] - dados_antes[chave]) >= tolerancia
            else:
                mudou = antes != agora
            saida.append(linha(chave, agora, antes, mudou))
        return saida

    def segundos(_: str, valor: float) -> str:
        return f"{formatar_numero(valor, 1)} s"

    antes = anterior or {}
    return [
        *secao(
            "Tempo",
            {"pipeline": atual["segundos_pipeline"], **atual["segundos_paginas"]},
            {"pipeline": antes.get("segundos_pipeline"), **antes.get("segundos_paginas", {})}
            if anterior
            else {},
            segundos,
            tolerancia=RUIDO_SEGUNDOS,
        ),
        *secao(
            "CSVs brutos",
            atual["csv_kb"],
            antes.get("csv_kb", {}),
            lambda _, v: f"{formatar_numero(v)} KB",
        ),
        *secao(
            "Visão geral",
            {k: v for k, v in atual["visao_geral"].items() if k != "achados"},
            {k: v for k, v in antes.get("visao_geral", {}).items() if k != "achados"},
            mostrar_valor,
        ),
        *secao(
            "Achados",
            atual["visao_geral"]["achados"],
            antes.get("visao_geral", {}).get("achados", {}),
            lambda _, v: v,
        ),
    ]


def main() -> None:
    """Lê os argumentos, mede, imprime e (se pedido) grava o JSON."""
    leitor = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    leitor.add_argument("--saida", type=Path, help="grava a medição neste arquivo JSON")
    leitor.add_argument("--comparar", type=Path, help="JSON de uma medição anterior")
    args = leitor.parse_args()

    anterior = json.loads(args.comparar.read_text("utf-8")) if args.comparar else None
    atual = medir()
    print("\n".join(linhas_do_relatorio(atual, anterior)))
    if args.saida:
        args.saida.write_text(json.dumps(atual, ensure_ascii=False, indent=1), "utf-8")
        print(f"\nMedição gravada em {args.saida}")


if __name__ == "__main__":
    main()
