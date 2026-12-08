"""Testes do gerador: garantem que os dados fictícios têm os achados que o diagnóstico precisa."""

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from faker import Faker

from config import DATA_FIM_PADRAO, MESES_HISTORICO, data_inicio_historico
from gerar_dados import (
    ATENDENTE,
    MECANICO,
    aplicar_sujeira,
    gerar_clientes,
    gerar_produtos,
    remover_acentos,
    simular_dados,
    subtrair_meses,
)

DATA_FIM = DATA_FIM_PADRAO


@pytest.fixture(scope="module")
def dados():
    """Gera os dados uma vez só para todos os testes do arquivo (como um @BeforeAll)."""
    return simular_dados(seed=42, data_fim=DATA_FIM)


@pytest.fixture(scope="module")
def sujos(dados):
    """Versão 'exportada do ERP' dos mesmos dados."""
    return aplicar_sujeira(dados, seed=42)


def receita_por_sku(dados) -> pd.Series:
    """Receita de peças (balcão + OS não canceladas) por SKU, incluindo SKUs sem venda."""
    vendas = dados.vendas.assign(receita=lambda x: x.quantidade * x.preco_unitario)
    validas = dados.ordens_servico.loc[dados.ordens_servico.status != "Cancelada", "numero_os"]
    itens = dados.itens_os[dados.itens_os.numero_os.isin(validas)]
    itens = itens.assign(receita=lambda x: x.quantidade * x.preco_unitario)
    receita = pd.concat([vendas, itens]).groupby("sku")["receita"].sum()
    return receita.reindex(dados.produtos.sku, fill_value=0)


def test_subtrair_meses_ajusta_fim_de_mes():
    assert subtrair_meses(date(2026, 3, 31), 1) == date(2026, 2, 28)
    assert subtrair_meses(date(2026, 11, 26), 24) == date(2024, 11, 26)


def test_catalogo_e_clientes_sao_reproduziveis():
    inicio = data_inicio_historico(DATA_FIM)

    def gerar():
        rng = np.random.default_rng(1)
        fake = Faker("pt_BR")
        fake.seed_instance(1)
        return gerar_produtos(rng, inicio, DATA_FIM), gerar_clientes(fake, rng, inicio, DATA_FIM)

    (p1, c1), (p2, c2) = gerar(), gerar()
    pd.testing.assert_frame_equal(p1, p2)
    pd.testing.assert_frame_equal(
        c1.drop(columns=["motos", "placas"]), c2.drop(columns=["motos", "placas"])
    )


def test_catalogo_tem_cerca_de_400_skus_ativos(dados):
    ativos = dados.produtos[dados.produtos.situacao == "Ativo"]
    assert 350 <= len(ativos) <= 450
    assert dados.produtos.sku.is_unique
    assert dados.produtos.categoria.nunique() == 8


def test_periodo_vem_da_configuracao_sem_domingos(dados):
    """O histórico tem MESES_HISTORICO meses: começa no dia seguinte a 'fim - N meses'."""
    assert dados.data_inicio == data_inicio_historico(DATA_FIM, MESES_HISTORICO)
    assert dados.data_inicio == subtrair_meses(DATA_FIM, MESES_HISTORICO) + timedelta(days=1)
    datas = pd.to_datetime(dados.vendas.data)
    assert datas.min().date() == dados.data_inicio  # o balcão abre todo dia
    assert datas.max().date() == DATA_FIM
    assert (datas.dt.day_of_week != 6).all()


def anos_completos(serie_datas: pd.Series) -> pd.Series:
    """Quantas linhas por ano, só dos anos com os 12 meses no histórico."""
    anos = pd.to_datetime(serie_datas).dt.year
    meses = pd.to_datetime(serie_datas).dt.to_period("M").groupby(anos).nunique()
    return anos.value_counts().sort_index()[meses == 12]


def test_loja_cresce_ao_longo_dos_anos(dados):
    pedidos = dados.vendas.drop_duplicates("numero_pedido")
    for por_ano in (
        anos_completos(pedidos.data),
        anos_completos(dados.ordens_servico.data_abertura),
    ):
        assert len(por_ano) >= 4
        assert por_ano.is_monotonic_increasing
        assert por_ano.iloc[0] < 0.75 * por_ano.iloc[-1]


def test_precos_e_custos_sobem_cerca_de_5_por_cento_ao_ano(dados):
    vendas = dados.vendas[dados.vendas.desconto_pct == 0].copy()
    vendas["ano"] = pd.to_datetime(vendas.data).dt.year
    anos = anos_completos(dados.vendas.data).index
    primeiro, ultimo = anos[0], anos[-1]
    for coluna in ("preco_unitario", "custo_unitario"):
        mediana = vendas.groupby(["sku", "ano"])[coluna].median().unstack()
        subida = (mediana[ultimo] / mediana[primeiro]).median()
        assert 1.03 ** (ultimo - primeiro) <= subida <= 1.07 ** (ultimo - primeiro)
    # o preço acompanha o custo: a margem não derrete nos anos antigos
    vendas["margem"] = 1 - vendas.custo_unitario / vendas.preco_unitario
    margem_por_ano = vendas.groupby("ano").margem.mean()
    assert margem_por_ano.max() - margem_por_ano.min() < 0.04


def test_catalogo_muda_com_lancamentos_e_itens_fora_de_linha(dados):
    produtos = dados.produtos
    lancados = pd.to_datetime(produtos.data_cadastro).dt.date > dados.data_inicio
    assert lancados.mean() >= 0.08
    inativos = produtos[produtos.situacao == "Inativo"]
    assert len(inativos) >= 30
    # um item fora de linha vendeu no histórico e parou antes do fim
    ultima = dados.vendas.groupby("sku").data.max()
    assert (inativos.sku.map(ultima).dropna() < DATA_FIM - timedelta(days=30)).all()
    # quase todos venderam alguma vez (balcão ou oficina); um item de giro muito baixo pode
    # sair de linha sem nunca ter vendido, como acontece numa loja de verdade
    vendidos = set(ultima.index) | set(dados.itens_os.sku)
    assert inativos.sku.isin(vendidos).mean() > 0.75


def test_rotatividade_da_equipe(dados):
    """Pelo menos 1 atendente e 1 mecânico saem no histórico e alguém entra no lugar."""
    equipe = dados.funcionarios
    for funcao in (ATENDENTE, MECANICO):
        da_funcao = equipe[equipe.funcao == funcao]
        sairam = da_funcao.data_desligamento.dropna()
        sairam = sairam[sairam > dados.data_inicio]
        assert len(sairam) >= 1
        for saida in sairam:
            substitutos = da_funcao.data_admissao.between(
                saida - timedelta(days=60), saida + timedelta(days=60)
            )
            assert substitutos.any()


def test_ninguem_trabalha_de_ferias_nem_fora_do_contrato(dados):
    equipe = dados.funcionarios.set_index("id_funcionario")
    por_nome = dados.funcionarios.set_index("nome").id_funcionario
    trabalho = pd.concat(
        [
            dados.vendas[["id_vendedor", "data"]].rename(columns={"id_vendedor": "id"}),
            dados.ordens_servico.assign(id=dados.ordens_servico.mecanico.map(por_nome))[
                ["id", "data_abertura"]
            ].rename(columns={"data_abertura": "data"}),
        ]
    ).drop_duplicates()
    assert trabalho.id.notna().all()
    admissao = trabalho.id.map(equipe.data_admissao)
    saida = trabalho.id.map(equipe.data_desligamento).fillna(date.max)
    assert ((trabalho.data >= admissao) & (trabalho.data <= saida)).all()  # inclusive
    assert len(dados.ferias) >= 10
    for f in dados.ferias.itertuples():
        do_funcionario = trabalho[trabalho.id == f.id_funcionario]
        assert not do_funcionario.data.between(f.inicio, f.fim).any()


def test_ninguem_sai_de_ferias_com_a_equipe_desfalcada(dados):
    """Nas férias de alguém, a função não fica com uma pessoa só por causa de uma vaga aberta.

    Só com 2 pessoas na função (início do histórico) alguém fica sozinho nas férias do outro.
    Exemplo do erro corrigido: uma atendente saiu, outra entrou em férias e o substituto só
    chegou no mês seguinte; o único atendente faturou o triplo e criou um achado falso.
    """
    equipe = dados.funcionarios
    for f in dados.ferias.itertuples():
        funcao = equipe.set_index("id_funcionario").funcao[f.id_funcionario]
        da_funcao = equipe[equipe.funcao == funcao]  # o substituto pode ser quem está de férias
        for c in da_funcao.itertuples():
            saida = c.data_desligamento
            if c.id_funcionario == f.id_funcionario or saida is None or pd.isna(saida):
                continue
            chegada = da_funcao[da_funcao.data_admissao > saida].data_admissao.min()
            assert not (f.inicio <= chegada and saida <= f.fim), (f, c.nome)


def test_curva_abc_aproximadamente_80_20(dados):
    receita = receita_por_sku(dados).sort_values(ascending=False)
    top_20 = receita.iloc[: int(len(receita) * 0.2)].sum() / receita.sum()
    assert 0.70 <= top_20 <= 0.90


def test_existe_estoque_parado_ha_6_meses(dados):
    corte = DATA_FIM - timedelta(days=180)
    itens_os = dados.itens_os.merge(dados.ordens_servico[["numero_os", "data_abertura"]])
    saidas = pd.concat(
        [
            dados.vendas[["sku", "data"]],
            itens_os.rename(columns={"data_abertura": "data"})[["sku", "data"]],
        ]
    )
    ultima = saidas.groupby("sku")["data"].max()
    produtos = dados.produtos.set_index("sku")
    sem_venda_recente = produtos.index.map(ultima).to_series(index=produtos.index)
    parado = produtos.estoque_atual.gt(0) & (sem_venda_recente.isna() | (sem_venda_recente < corte))
    assert parado.sum() >= 0.10 * len(produtos)


def test_pneus_vendem_mais_na_chuva(dados):
    vendas = dados.vendas.merge(dados.produtos[["sku", "categoria"]])
    vendas["receita"] = vendas.quantidade * vendas.preco_unitario
    vendas["chuva"] = pd.to_datetime(vendas.data).dt.month.isin([11, 12, 1, 2, 3])
    participacao = vendas.groupby("chuva").apply(
        lambda g: g.loc[g.categoria == "Pneus e câmaras", "receita"].sum() / g.receita.sum()
    )
    assert participacao[True] > participacao[False] * 1.15


def test_acessorios_tem_pico_em_dezembro(dados):
    vendas = dados.vendas.merge(dados.produtos[["sku", "categoria"]])
    acessorios = vendas[vendas.categoria == "Acessórios"]
    por_mes = acessorios.groupby(pd.to_datetime(acessorios.data).dt.month)["quantidade"].sum()
    assert por_mes.idxmax() == 12


def test_motoboy_troca_oleo_a_cada_30_dias(dados):
    motoboys = dados.clientes.loc[dados.clientes.perfil == "motoboy", "id_cliente"]
    os_oleo = dados.ordens_servico[
        dados.ordens_servico.id_cliente.isin(motoboys)
        & (dados.ordens_servico.servico == "Troca de óleo")
    ]
    intervalos = (
        pd.to_datetime(os_oleo.sort_values("data_abertura").data_abertura)
        .groupby(os_oleo.id_cliente)
        .diff()
        .dt.days.dropna()
    )
    assert 25 <= intervalos.median() <= 50  # parte das trocas vai pro balcão, alongando o intervalo


def test_oficina_tem_3_a_4_mecanicos_hoje_e_menos_no_inicio(dados):
    os_ = dados.ordens_servico.assign(data=pd.to_datetime(dados.ordens_servico.data_abertura))
    ultimo_ano = os_[os_.data > pd.Timestamp(DATA_FIM - timedelta(days=90))]
    primeiro_ano = os_[os_.data < pd.Timestamp(dados.data_inicio + timedelta(days=90))]
    assert 3 <= ultimo_ano.mecanico.nunique() <= 4
    assert primeiro_ano.mecanico.nunique() < ultimo_ano.mecanico.nunique()


def test_sujeira_telefones_faltando(sujos):
    vazios = sujos["clientes"].telefone.eq("").mean()
    assert 0.05 <= vazios <= 0.30


def test_sujeira_nomes_duplicados_com_grafia_diferente(dados, sujos):
    clientes = sujos["clientes"]
    originais = dados.clientes.dropna(subset=["id_duplicado"])
    assert len(originais) > 20
    for _, original in originais.head(10).iterrows():
        copia = clientes.loc[clientes.id_cliente == original.id_duplicado, "nome"].iloc[0]
        assert copia != original.nome
        primeiro = remover_acentos(original.nome.split()[0]).lower()
        assert remover_acentos(copia).lower().startswith(primeiro)


def test_sujeira_datas_em_formatos_mistos(sujos):
    datas = sujos["vendas"].data
    assert datas.str.match(r"^\d{2}/\d{2}/\d{4}$").any()
    assert datas.str.match(r"^\d{4}-\d{2}-\d{2}$").any()
    assert datas.str.match(r"^\d{2}/\d{2}/\d{2}$").any()


def test_sujeira_precos_zerados(sujos):
    assert sujos["vendas"].preco_unitario.eq("0,00").any()
    assert sujos["produtos"].preco_venda.isin(["0,00", "R$ 0,00"]).any()
