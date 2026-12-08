"""Carrega os CSVs brutos no DuckDB e executa as transformações de `src/sql/` em ordem.

O banco é sempre reconstruído do zero (o pipeline é idempotente: rodar duas vezes dá o mesmo
resultado). A construção acontece num arquivo temporário que só substitui o banco final no
fim, para nunca deixar um banco pela metade.

Uso:
    uv run python src/pipeline.py
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import duckdb

from config import MESES_HISTORICO, MESES_INDICADORES, MESES_RFM, meses_para_dias

RAIZ = Path(__file__).resolve().parent.parent
PASTA_BRUTOS = RAIZ / "data" / "raw"
PASTA_SQL = Path(__file__).resolve().parent / "sql"
CAMINHO_BANCO = RAIZ / "data" / "motopecas.duckdb"
TABELAS_BRUTAS = ("produtos", "clientes", "vendas", "ordens_servico", "itens_os")

# Colunas que nem todo ERP exporta: se faltarem no arquivo, entram vazias (NULL) e o SQL usa
# uma alternativa (ex.: sem o custo da venda, vale o custo do cadastro).
COLUNAS_OPCIONAIS = {
    "produtos": ("situacao",),
    "vendas": ("id_vendedor", "custo_unitario"),
    "itens_os": ("custo_unitario",),
}
# Tabelas que vêm de fora do ERP (planilha de RH): sem o arquivo, ficam vazias.
TABELAS_OPCIONAIS = {
    "funcionarios": (
        "id_funcionario",
        "nome",
        "funcao",
        "data_admissao",
        "data_desligamento",
    ),
    "ferias": ("id_funcionario", "inicio", "fim"),
}


def carregar_brutos(con: duckdb.DuckDBPyConnection, pasta: Path) -> None:
    """Copia cada CSV para o schema `bruto`, tudo como texto (a tipagem é feita no SQL)."""
    con.execute("CREATE SCHEMA IF NOT EXISTS bruto")
    for nome in (*TABELAS_BRUTAS, *TABELAS_OPCIONAIS):
        caminho = pasta / f"{nome}.csv"
        if not caminho.exists():
            continue  # tabela opcional ausente: completar_brutos cria vazia
        con.execute(
            f"CREATE OR REPLACE TABLE bruto.{nome} AS "
            "SELECT * FROM read_csv(?, delim = ';', header = true, all_varchar = true)",
            [caminho.as_posix()],
        )


def completar_brutos(con: duckdb.DuckDBPyConnection) -> None:
    """Cria vazias as colunas e tabelas opcionais que não vieram, para o SQL rodar igual."""
    for tabela, colunas in COLUNAS_OPCIONAIS.items():
        existentes = {
            linha[0]
            for linha in con.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'bruto' AND table_name = ?",
                [tabela],
            ).fetchall()
        }
        for coluna in colunas:
            if coluna not in existentes:
                con.execute(f"ALTER TABLE bruto.{tabela} ADD COLUMN {coluna} VARCHAR")
    for tabela, colunas in TABELAS_OPCIONAIS.items():
        definicao = ", ".join(f"{c} VARCHAR" for c in colunas)
        con.execute(f"CREATE TABLE IF NOT EXISTS bruto.{tabela} ({definicao})")


def gravar_configuracao(con: duckdb.DuckDBPyConnection) -> None:
    """Leva as constantes de src/config.py para o banco: o SQL lê os períodos daqui."""
    con.execute("CREATE SCHEMA IF NOT EXISTS analise")
    con.execute(
        "CREATE OR REPLACE TABLE analise.configuracao AS SELECT "
        "?::INTEGER AS meses_historico, ?::INTEGER AS dias_indicadores, ?::INTEGER AS dias_rfm",
        [MESES_HISTORICO, meses_para_dias(MESES_INDICADORES), meses_para_dias(MESES_RFM)],
    )


def executar_sql(con: duckdb.DuckDBPyConnection, pasta: Path) -> list[str]:
    """Executa os arquivos .sql em ordem alfabética (por isso o prefixo 01_, 02_...)."""
    completar_brutos(con)
    gravar_configuracao(con)
    arquivos = sorted(pasta.glob("*.sql"))
    for arquivo in arquivos:
        con.execute(arquivo.read_text(encoding="utf-8"))
    return [a.name for a in arquivos]


def impressao_digital(pasta_brutos: Path = PASTA_BRUTOS, pasta_sql: Path = PASTA_SQL) -> str:
    """Hash (resumo SHA-256) do conteúdo dos CSVs, dos SQL e da configuração que geram o banco.

    Se qualquer um desses arquivos mudar, o hash muda: é assim que o dashboard percebe que o
    banco salvo foi feito com dados ou SQL antigos e precisa ser reconstruído.
    """
    resumo = hashlib.sha256()
    arquivos = [pasta_brutos / f"{nome}.csv" for nome in TABELAS_BRUTAS]
    arquivos += [
        pasta_brutos / f"{nome}.csv"
        for nome in TABELAS_OPCIONAIS
        if (pasta_brutos / f"{nome}.csv").exists()
    ]
    arquivos += sorted(pasta_sql.glob("*.sql"))
    arquivos.append(Path(__file__).resolve().parent / "config.py")
    for arquivo in arquivos:
        resumo.update(arquivo.name.encode())
        resumo.update(arquivo.read_bytes())
    return resumo.hexdigest()


def banco_atualizado(
    caminho_banco: Path = CAMINHO_BANCO,
    pasta_brutos: Path = PASTA_BRUTOS,
    pasta_sql: Path = PASTA_SQL,
) -> bool:
    """True se o banco existe e foi construído com os CSVs e SQL atuais."""
    if not caminho_banco.exists():
        return False
    try:
        with duckdb.connect(caminho_banco, read_only=True) as con:
            salvo = con.execute("SELECT impressao_digital FROM meta.versao").fetchone()[0]
    except duckdb.Error:  # banco antigo, sem a tabela meta.versao
        return False
    return salvo == impressao_digital(pasta_brutos, pasta_sql)


def construir_banco(
    pasta_brutos: Path = PASTA_BRUTOS,
    caminho_banco: Path = CAMINHO_BANCO,
    pasta_sql: Path = PASTA_SQL,
) -> Path:
    """Reconstrói o banco analítico completo e devolve o caminho dele."""
    temporario = caminho_banco.with_suffix(".tmp.duckdb")
    temporario.unlink(missing_ok=True)
    with duckdb.connect(temporario) as con:
        carregar_brutos(con, pasta_brutos)
        for nome in executar_sql(con, pasta_sql):
            print(f"  ok  {nome}")
        con.execute("CREATE SCHEMA IF NOT EXISTS meta")
        con.execute(
            "CREATE OR REPLACE TABLE meta.versao AS SELECT ? AS impressao_digital",
            [impressao_digital(pasta_brutos, pasta_sql)],
        )
    temporario.replace(caminho_banco)
    return caminho_banco


def imprimir_resumo(caminho_banco: Path) -> None:
    """Mostra o relatório de qualidade dos dados no terminal."""
    with duckdb.connect(caminho_banco, read_only=True) as con:
        print("\nQualidade dos dados brutos:")
        for problema, quantidade in con.execute("SELECT * FROM analise.qualidade_dados").fetchall():
            print(f"  {quantidade:>6}  {problema}")


def main() -> None:
    """Ponto de entrada da linha de comando."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # acentos corretos no terminal do Windows
    print("Construindo o banco analítico...")
    caminho = construir_banco()
    print(f"Banco gerado em {caminho.relative_to(RAIZ)}")
    imprimir_resumo(caminho)


if __name__ == "__main__":
    main()
