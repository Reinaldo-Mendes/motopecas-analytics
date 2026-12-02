"""Planilha modelo: o dono da loja preenche com os dados dele e vê o painel com eles.

Fluxo: `gerar_modelo()` cria o arquivo do Excel para baixar; `ler_planilha()` lê o arquivo
preenchido e confere as abas e colunas; `montar_banco()` carrega tudo num DuckDB em memória e
roda os MESMOS SQL de `src/sql/` (limpeza e métricas) que os dados de demonstração.

O banco fica só na memória: nada do que a pessoa envia é gravado em disco.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from datetime import date, datetime

import duckdb
import pandas as pd

from pipeline import PASTA_SQL, TABELAS_BRUTAS, executar_sql

DDD_PADRAO = "11"  # para telefone que vem sem DDD na planilha enviada


@dataclass(frozen=True)
class Coluna:
    """Uma coluna da planilha modelo, com a explicação para quem vai preencher."""

    nome: str
    descricao: str
    exemplo: str


@dataclass(frozen=True)
class Aba:
    """Uma aba da planilha = uma tabela bruta do pipeline (mesmas colunas dos CSVs)."""

    tabela: str
    titulo: str
    obrigatoria: bool
    descricao: str
    colunas: tuple[Coluna, ...]


ABAS = (
    Aba(
        "vendas",
        "Vendas",
        True,
        "Uma linha por item vendido no balcão (um pedido com 3 itens = 3 linhas).",
        (
            Coluna("numero_pedido", "Número do pedido ou da nota", "10001"),
            Coluna("data", "Data da venda", "27/11/2026"),
            Coluna("id_cliente", "Código do cliente; vazio se não identificado", "7"),
            Coluna("sku", "Código do produto (o mesmo da aba Produtos)", "OLE-0001"),
            Coluna("quantidade", "Quantidade vendida", "2"),
            Coluna("preco_unitario", "Preço de cada unidade, já com desconto", "36,81"),
            Coluna("desconto_pct", "Desconto dado, em fração (10% = 0,10); vazio = 0", "0,10"),
            Coluna("forma_pagamento", "Dinheiro, PIX, Cartão de débito, Cartão de crédito", "PIX"),
        ),
    ),
    Aba(
        "produtos",
        "Produtos",
        True,
        "O cadastro de produtos, com o estoque de hoje.",
        (
            Coluna("sku", "Código do produto", "OLE-0001"),
            Coluna("descricao", "Nome do produto", "Óleo 20W50 mineral 1L Mobil"),
            Coluna("categoria", "Categoria (ex.: Óleo e lubrificantes, Freios, Pneus)", "Filtros"),
            Coluna("marca", "Marca", "Mobil"),
            Coluna("compatibilidade", "Moto em que serve, ou Universal", "Honda CG 160"),
            Coluna("custo", "Quanto a loja paga por unidade", "24,19"),
            Coluna("preco_venda", "Preço de venda de tabela", "40,90"),
            Coluna("estoque_atual", "Quantidade em estoque hoje", "12"),
            Coluna("estoque_minimo", "Estoque mínimo (ponto de compra)", "5"),
            Coluna("data_cadastro", "Data do cadastro do produto", "18/07/2022"),
        ),
    ),
    Aba(
        "clientes",
        "Clientes",
        True,
        "Cadastro de clientes (os códigos usados nas vendas e nas OS).",
        (
            Coluna("id_cliente", "Código do cliente", "7"),
            Coluna("nome", "Nome", "Maria da Silva"),
            Coluna("cpf_cnpj", "CPF ou CNPJ (formate a coluna como texto no Excel)", ""),
            Coluna("tipo_pessoa", "PF (pessoa física) ou PJ (empresa)", "PF"),
            Coluna(
                "telefone", f"Telefone com DDD; sem DDD, recebe o {DDD_PADRAO}", "(11) 99123-4567"
            ),
            Coluna("email", "E-mail", ""),
            Coluna("cidade", "Cidade", "Pouso Alegre"),
            Coluna("uf", "Estado (sigla)", "MG"),
            Coluna("data_cadastro", "Data do cadastro", "05/03/2024"),
        ),
    ),
    Aba(
        "ordens_servico",
        "Ordens de serviço",
        False,
        "Uma linha por OS (ordem de serviço) da oficina. Loja sem oficina: deixe vazia.",
        (
            Coluna("numero_os", "Número da OS", "1"),
            Coluna("data_abertura", "Data de abertura", "27/11/2026"),
            Coluna("data_conclusao", "Data de conclusão; vazio se não terminou", "28/11/2026"),
            Coluna("status", "Concluída, Cancelada ou Em andamento", "Concluída"),
            Coluna("id_cliente", "Código do cliente", "7"),
            Coluna("moto", "Modelo da moto", "Honda CG 160"),
            Coluna("placa", "Placa", "ABC-1D23"),
            Coluna("servico", "Serviço (ex.: Troca de óleo, Revisão geral)", "Troca de óleo"),
            Coluna("mecanico", "Mecânico responsável", "Marcos"),
            Coluna("valor_mao_obra", "Valor da mão de obra", "30,00"),
            Coluna("forma_pagamento", "Como o cliente pagou", "Dinheiro"),
        ),
    ),
    Aba(
        "itens_os",
        "Itens das OS",
        False,
        "Peças usadas em cada OS (uma linha por peça). Loja sem oficina: deixe vazia.",
        (
            Coluna("numero_os", "Número da OS (o mesmo da aba Ordens de serviço)", "1"),
            Coluna("sku", "Código do produto", "OLE-0001"),
            Coluna("quantidade", "Quantidade usada", "1"),
            Coluna("preco_unitario", "Preço cobrado por unidade", "40,90"),
        ),
    ),
)
assert tuple(sorted(a.tabela for a in ABAS)) == tuple(sorted(TABELAS_BRUTAS))


def gerar_modelo() -> bytes:
    """Arquivo do Excel com uma aba de instruções e uma aba vazia (só o cabeçalho) por tabela."""
    instrucoes = pd.DataFrame(
        [
            {
                "Aba": aba.titulo,
                "Obrigatória": "Sim" if aba.obrigatoria else "Não",
                "Coluna": col.nome,
                "O que é": col.descricao,
                "Exemplo": col.exemplo,
            }
            for aba in ABAS
            for col in aba.colunas
        ]
    )
    saida = io.BytesIO()
    with pd.ExcelWriter(saida, engine="openpyxl") as planilha:
        instrucoes.to_excel(planilha, sheet_name="Instruções", index=False)
        for aba in ABAS:
            pd.DataFrame(columns=[c.nome for c in aba.colunas]).to_excel(
                planilha, sheet_name=aba.titulo, index=False
            )
        for folha in planilha.book.worksheets:  # largura das colunas para caber o cabeçalho
            for coluna in folha.columns:
                maior = max(len(str(c.value or "")) for c in coluna)
                folha.column_dimensions[coluna[0].column_letter].width = min(maior + 2, 60)
    return saida.getvalue()


def como_texto(valor: object) -> str | None:
    """Célula do Excel -> texto no formato que a limpeza (01_limpeza.sql) já entende.

    Datas viram aaaa-mm-dd; números viram texto com vírgula decimal (40.9 -> '40,9'), porque a
    limpeza trata o ponto como separador de milhar, como num CSV brasileiro.
    """
    if valor is None or (isinstance(valor, float) and pd.isna(valor)) or valor is pd.NaT:
        return None
    if isinstance(valor, datetime | date):
        return valor.strftime("%Y-%m-%d")
    if isinstance(valor, bool):
        return str(valor)
    if isinstance(valor, int | float):
        if float(valor).is_integer():
            return str(int(valor))
        return repr(float(valor)).replace(".", ",")
    texto = str(valor).strip()
    return texto or None


def ler_planilha(arquivo) -> tuple[dict[str, pd.DataFrame], list[str]]:
    """Lê a planilha preenchida. Devolve as tabelas (tudo como texto) e a lista de problemas.

    Problema = algo que impede montar o painel (aba ou coluna faltando, aba obrigatória vazia).
    Colunas a mais são ignoradas. As abas da oficina são opcionais: loja sem oficina as deixa
    vazias (ou apaga).
    """
    try:
        folhas = pd.read_excel(arquivo, sheet_name=None, dtype=object, engine="openpyxl")
    except Exception:  # arquivo corrompido ou que não é do Excel
        return {}, ["Não consegui abrir o arquivo. Envie a planilha modelo salva como .xlsx."]
    tabelas: dict[str, pd.DataFrame] = {}
    problemas: list[str] = []
    for aba in ABAS:
        nomes = [c.nome for c in aba.colunas]
        if aba.titulo not in folhas:
            if aba.obrigatoria:
                problemas.append(f"Falta a aba **{aba.titulo}**.")
            tabelas[aba.tabela] = pd.DataFrame(columns=nomes)
            continue
        folha = folhas[aba.titulo]
        folha.columns = [str(c).strip() for c in folha.columns]
        faltando = [n for n in nomes if n not in folha.columns]
        if faltando:
            problemas.append(f"Na aba **{aba.titulo}** faltam as colunas: {', '.join(faltando)}.")
            continue
        folha = folha[nomes].map(como_texto).dropna(how="all")  # linhas em branco no fim
        if aba.obrigatoria and folha.empty:
            problemas.append(f"A aba **{aba.titulo}** está vazia.")
        tabelas[aba.tabela] = folha
    ordens, itens = tabelas.get("ordens_servico"), tabelas.get("itens_os")
    if ordens is not None and itens is not None and ordens.empty and not itens.empty:
        problemas.append(
            "A aba **Itens das OS** tem peças, mas a aba **Ordens de serviço** está vazia. "
            "Preencha as duas, ou deixe as duas vazias se a loja não tem oficina."
        )
    return tabelas, problemas


def montar_banco(tabelas: dict[str, pd.DataFrame]) -> duckdb.DuckDBPyConnection:
    """Banco DuckDB em memória com as tabelas brutas e todas as views de `src/sql/`."""
    con = duckdb.connect(":memory:")
    con.execute("CREATE SCHEMA bruto")
    con.execute("CREATE TABLE bruto.parametros AS SELECT ? AS ddd_padrao", [DDD_PADRAO])
    for nome, tabela in tabelas.items():
        con.register("entrada", tabela.astype(object))
        colunas = ", ".join(f'CAST("{c}" AS VARCHAR) AS "{c}"' for c in tabela.columns)
        con.execute(f"CREATE TABLE bruto.{nome} AS SELECT {colunas} FROM entrada")
        con.unregister("entrada")
    executar_sql(con, PASTA_SQL)
    return con


def conferir_banco(con: duckdb.DuckDBPyConnection) -> list[str]:
    """Problemas que só aparecem depois da limpeza (ex.: datas que não deu para entender)."""
    problemas = []
    meses = con.execute(
        "SELECT count(*) FROM analise.faturamento_mensal WHERE mes_completo"
    ).fetchone()[0]
    if meses < 2:
        problemas.append(
            "O painel compara o último mês com o anterior: envie vendas de pelo menos 2 meses "
            "completos (do dia 1 ao último dia)."
        )
    sem_data = con.execute("SELECT count(*) FROM limpo.vendas WHERE data IS NULL").fetchone()[0]
    if sem_data:
        problemas.append(
            f"{sem_data} linhas da aba **Vendas** têm uma data que não deu para entender. Use o "
            "formato dd/mm/aaaa."
        )
    return problemas
