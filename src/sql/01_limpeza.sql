-- 01_limpeza.sql
-- Converte os textos brutos do ERP (schema `bruto`, tudo VARCHAR) em tabelas tipadas e
-- padronizadas no schema `limpo`. Nenhuma linha é descartada: o que não dá para corrigir
-- fica NULL e é sinalizado, para aparecer no relatório de qualidade.

CREATE SCHEMA IF NOT EXISTS limpo;

-- Macros são funções SQL reutilizáveis (parecido com um método estático utilitário em Java).

-- Datas chegam em 4 formatos. Escolhemos o formato pelo padrão do texto, em vez de "tentar
-- todos", porque '27/11/24' com '%d/%m/%Y' viraria o ano 24 d.C.
CREATE OR REPLACE MACRO para_data(texto) AS
    CASE
        WHEN regexp_full_match(texto, '\d{2}/\d{2}/\d{4}') THEN strptime(texto, '%d/%m/%Y')::DATE
        WHEN regexp_full_match(texto, '\d{4}-\d{2}-\d{2}') THEN strptime(texto, '%Y-%m-%d')::DATE
        WHEN regexp_full_match(texto, '\d{2}/\d{2}/\d{2}') THEN strptime(texto, '%d/%m/%y')::DATE
        WHEN regexp_full_match(texto, '\d{2}-\d{2}-\d{4}') THEN strptime(texto, '%d-%m-%Y')::DATE
    END;

-- 'R$ 1.234,56' ou '1234,56' -> 1234.56
CREATE OR REPLACE MACRO para_decimal(texto) AS
    TRY_CAST(
        replace(replace(trim(replace(texto, 'R$', '')), '.', ''), ',', '.')
        AS DECIMAL(12, 2)
    );

-- DDD para o telefone que vem sem ele. A demonstração usa o da cidade fictícia (35); a planilha
-- enviada pelo visitante cria esta tabela antes, com o 11 (ver src/planilha.py).
CREATE TABLE IF NOT EXISTS bruto.parametros AS SELECT '35' AS ddd_padrao;

-- Telefone só com dígitos, sempre com DDD. Celular sem DDD (9 dígitos) recebe o DDD padrão.
-- Qualquer outra coisa vira NULL.
CREATE OR REPLACE MACRO limpar_telefone(texto) AS
    CASE length(regexp_replace(texto, '\D', '', 'g'))
        WHEN 11 THEN regexp_replace(texto, '\D', '', 'g')
        WHEN 9 THEN (SELECT ddd_padrao FROM bruto.parametros) || regexp_replace(texto, '\D', '', 'g')
    END;

-- 'JOSÉ  da Silva ' -> 'jose da silva' (chave para comparar nomes)
CREATE OR REPLACE MACRO normalizar_nome(texto) AS
    lower(strip_accents(regexp_replace(trim(texto), '\s+', ' ', 'g')));


-- Produtos ------------------------------------------------------------------------------
-- Preço de venda zerado = cadastro incompleto: vira NULL e é sinalizado.
-- Situação: 'Inativo' = saiu de linha (o ERP guarda o item porque ele já teve venda). Sem a
-- coluna, todo item conta como ativo.
CREATE OR REPLACE TABLE limpo.produtos AS
SELECT
    sku,
    descricao,
    categoria,
    marca,
    compatibilidade,
    para_decimal(custo) AS custo,
    nullif(para_decimal(preco_venda), 0) AS preco_venda,
    coalesce(para_decimal(preco_venda), 0) = 0 AS preco_pendente,
    estoque_atual::INTEGER AS estoque_atual,
    estoque_minimo::INTEGER AS estoque_minimo,
    para_data(data_cadastro) AS data_cadastro,
    CASE WHEN lower(trim(situacao)) IN ('inativo', 'i', 'fora de linha') THEN 'Inativo'
         ELSE 'Ativo' END AS situacao
FROM bruto.produtos;


-- Clientes ------------------------------------------------------------------------------
CREATE OR REPLACE TABLE limpo.clientes AS
SELECT
    id_cliente::INTEGER AS id_cliente,
    regexp_replace(trim(nome), '\s+', ' ', 'g') AS nome,
    normalizar_nome(nome) AS nome_normalizado,
    nullif(regexp_replace(cpf_cnpj, '\D', '', 'g'), '') AS documento,  -- CPF ou CNPJ só dígitos
    tipo_pessoa,
    limpar_telefone(telefone) AS telefone,
    lower(email) AS email,
    cidade,
    uf,
    para_data(data_cadastro) AS data_cadastro
FROM bruto.clientes;


-- Vendas do balcão ----------------------------------------------------------------------
-- Preço unitário zerado é corrigido, em ordem de confiança:
--   1) preço mais comum do mesmo SKU no MÊS MAIS PRÓXIMO com venda (o próprio mês, se houver;
--      no empate, o mês anterior, porque preço só sobe no reajuste). Vale uma venda com o
--      mesmo desconto ou, se não houver, o preço cheio de outra venda com o desconto da linha;
--   2) preço de tabela do cadastro com o desconto aplicado (nenhuma venda do SKU com preço).
-- A época importa: com a inflação, o preço de 2022 não serve para uma venda de 2026.
-- custo_unitario = custo da peça na data da venda (o ERP grava para calcular o CMV, custo da
-- mercadoria vendida). Pode faltar; aí 03_base_analitica.sql usa o custo do cadastro.
CREATE OR REPLACE TABLE limpo.vendas AS
WITH base AS (
    SELECT
        row_number() OVER () AS linha,  -- identifica a linha só dentro desta consulta
        numero_pedido::INTEGER AS numero_pedido,
        para_data(data) AS data,
        id_cliente::INTEGER AS id_cliente,
        nullif(trim(id_vendedor), '') AS id_vendedor,  -- código ou nome: texto
        sku,
        quantidade::INTEGER AS quantidade,
        para_decimal(preco_unitario) AS preco_informado,
        nullif(para_decimal(custo_unitario), 0) AS custo_unitario,
        para_decimal(desconto_pct) AS desconto_pct,
        forma_pagamento
    FROM bruto.vendas
),
-- "Mais comum" com desempate fixo (o maior preço). mode() escolhe ao acaso entre preços
-- empatados, e o mesmo arquivo daria totais diferentes a cada carga.
contagem AS (
    SELECT
        sku, desconto_pct, date_trunc('month', data) AS mes, preco_informado AS preco,
        count(*) AS vezes
    FROM base
    WHERE preco_informado > 0
    GROUP BY ALL
),
preco_mes AS (
    SELECT sku, desconto_pct, mes, arg_max(preco, (vezes, preco)) AS preco
    FROM contagem
    GROUP BY sku, desconto_pct, mes
),
preco_proximo AS (  -- só para as linhas com preço zerado (poucas): o mês com venda mais perto
    SELECT
        b.linha,
        arg_min(
            CASE
                WHEN pm.desconto_pct = b.desconto_pct THEN pm.preco
                ELSE round(pm.preco / (1 - pm.desconto_pct) * (1 - b.desconto_pct), 2)
            END,
            (abs(date_diff('day', pm.mes, date_trunc('month', b.data))),
             pm.desconto_pct <> b.desconto_pct,
             pm.mes > date_trunc('month', b.data))
        ) AS preco
    FROM base AS b
    JOIN preco_mes AS pm ON pm.sku = b.sku
    WHERE coalesce(b.preco_informado, 0) = 0
    GROUP BY b.linha
)
SELECT
    b.numero_pedido,
    b.data,
    b.id_cliente,
    b.id_vendedor,
    b.sku,
    b.quantidade,
    coalesce(
        nullif(b.preco_informado, 0),
        pp.preco,
        round(p.preco_venda * (1 - b.desconto_pct), 2)
    )::DECIMAL(12, 2) AS preco_unitario,
    coalesce(b.preco_informado, 0) = 0 AS preco_corrigido,
    b.custo_unitario,
    b.desconto_pct,
    b.forma_pagamento
FROM base AS b
LEFT JOIN preco_proximo AS pp USING (linha)
LEFT JOIN limpo.produtos AS p ON p.sku = b.sku;


-- Ordens de serviço ---------------------------------------------------------------------
CREATE OR REPLACE TABLE limpo.ordens_servico AS
SELECT
    numero_os::INTEGER AS numero_os,
    para_data(data_abertura) AS data_abertura,
    para_data(data_conclusao) AS data_conclusao,
    status,
    id_cliente::INTEGER AS id_cliente,
    moto,
    upper(replace(placa, '-', '')) AS placa,
    servico,
    mecanico,
    para_decimal(valor_mao_obra) AS valor_mao_obra,
    forma_pagamento
FROM bruto.ordens_servico;


-- Peças usadas nas OS ---------------------------------------------------------------------
-- Correção de preço zerado, sempre perto da data da OS (por causa da inflação): preço mais
-- comum do SKU para o mesmo cliente no mesmo ano (frota tem desconto próprio), depois o preço
-- mais comum do SKU na oficina no mês mais próximo com venda (a mesma regra das vendas),
-- depois o preço de tabela.
CREATE OR REPLACE TABLE limpo.itens_os AS
WITH base AS (
    SELECT
        row_number() OVER () AS linha,  -- identifica a linha só dentro desta consulta
        i.numero_os::INTEGER AS numero_os,
        i.sku,
        i.quantidade::INTEGER AS quantidade,
        para_decimal(i.preco_unitario) AS preco_informado,
        nullif(para_decimal(i.custo_unitario), 0) AS custo_unitario,
        o.id_cliente,
        date_trunc('month', o.data_abertura) AS mes
    FROM bruto.itens_os AS i
    JOIN limpo.ordens_servico AS o ON o.numero_os = i.numero_os::INTEGER
),
contagem AS (  -- mesmo desempate fixo das vendas: o maior preço entre os mais comuns
    SELECT id_cliente, sku, mes, preco_informado AS preco, count(*) AS vezes
    FROM base WHERE preco_informado > 0
    GROUP BY ALL
),
preco_cliente AS (
    SELECT id_cliente, sku, ano, arg_max(preco, (vezes, preco)) AS preco
    FROM (SELECT id_cliente, sku, year(mes) AS ano, preco, sum(vezes) AS vezes
          FROM contagem GROUP BY ALL)
    GROUP BY id_cliente, sku, ano
),
preco_mes AS (
    SELECT sku, mes, arg_max(preco, (vezes, preco)) AS preco
    FROM (SELECT sku, mes, preco, sum(vezes) AS vezes FROM contagem GROUP BY ALL)
    GROUP BY sku, mes
),
preco_proximo AS (
    SELECT
        b.linha,
        arg_min(pm.preco, (abs(date_diff('day', pm.mes, b.mes)), pm.mes > b.mes)) AS preco
    FROM base AS b
    JOIN preco_mes AS pm ON pm.sku = b.sku
    WHERE coalesce(b.preco_informado, 0) = 0
    GROUP BY b.linha
)
SELECT
    b.numero_os,
    b.sku,
    b.quantidade,
    coalesce(
        nullif(b.preco_informado, 0), pc.preco, pp.preco, p.preco_venda
    )::DECIMAL(12, 2) AS preco_unitario,
    coalesce(b.preco_informado, 0) = 0 AS preco_corrigido,
    b.custo_unitario
FROM base AS b
LEFT JOIN preco_cliente AS pc
    ON pc.id_cliente = b.id_cliente AND pc.sku = b.sku AND pc.ano = year(b.mes)
LEFT JOIN preco_proximo AS pp USING (linha)
LEFT JOIN limpo.produtos AS p ON p.sku = b.sku;


-- Equipe (planilha de RH, fora do ERP) ---------------------------------------------------
-- Uma linha por pessoa que trabalhou na loja; data_desligamento vazia = ainda trabalha.
CREATE OR REPLACE TABLE limpo.funcionarios AS
SELECT
    trim(id_funcionario) AS id_funcionario,  -- texto, como o id_vendedor das vendas
    regexp_replace(trim(nome), '\s+', ' ', 'g') AS nome,
    funcao,
    para_data(data_admissao) AS data_admissao,
    para_data(nullif(trim(data_desligamento), '')) AS data_desligamento
FROM bruto.funcionarios;

-- Férias: um período por linha (datas inclusivas).
CREATE OR REPLACE TABLE limpo.ferias AS
SELECT
    trim(id_funcionario) AS id_funcionario,
    para_data(inicio) AS inicio,
    para_data(fim) AS fim
FROM bruto.ferias;
