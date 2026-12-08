-- 11_compras.sql
-- O que comprar da curva A, pelo ritmo de venda dos últimos 90 dias ajustado pela época do ano.

-- PREMISSAS da compra (não estão no ERP: basta trocar os números aqui).
--   dias            = para quantos dias de venda repor (o prazo de entrega não está nos dados);
--   variacao_minima = diferença a partir da qual um mês conta como "de época" (0,15 = 15%).
CREATE OR REPLACE VIEW analise.premissas_compra AS
SELECT 30 AS dias, 0.15 AS variacao_minima;


-- PREMISSA: categorias essenciais, em que a época do ano só pode AUMENTAR a compra. Faltar óleo
-- ou filtro custa mais (a troca de óleo traz o cliente todo mês) do que sobrar um pouco.
CREATE OR REPLACE VIEW analise.categorias_so_aumentam AS
SELECT * FROM (VALUES ('Óleo e lubrificantes'), ('Filtros')) AS t(categoria);


-- Fator de cada categoria em cada mês do ano (1 = mês normal; 1,98 = vende 98% a mais).
-- Usa os DOIS últimos anos (mesmo com mais histórico: o ritmo recente é o que vale para comprar).
-- Duas observações por mês são pouco, e um pico isolado pode ser acaso. Por isso o fator só
-- vale se o mês fugiu da média para o MESMO LADO nos DOIS anos, passando da variação mínima
-- em ambos, e usa o MENOR dos dois desvios. Senão, é 1 (sem ajuste).
-- Compara unidades por dia aberto: assim, meses longos ou incompletos não distorcem.
CREATE OR REPLACE VIEW analise.fator_epoca AS
WITH dias AS (
    SELECT
        d.data,
        month(d.data) AS mes_ano,
        CASE WHEN d.data > r.data_referencia - 365 THEN 2 ELSE 1 END AS ano
    FROM analise.dias_abertos AS d
    CROSS JOIN analise.referencia AS r
    WHERE d.data > r.data_referencia - 730
        AND r.data_inicial <= r.data_referencia - 720  -- exige dois anos de histórico
),
categorias AS (
    SELECT DISTINCT categoria FROM analise.estoque
),
vendas AS (
    SELECT categoria, data, sum(quantidade) AS quantidade
    FROM analise.itens_vendidos
    GROUP BY 1, 2
),
por_dia AS (  -- dias sem venda da categoria entram com zero
    SELECT c.categoria, d.ano, d.mes_ano, coalesce(v.quantidade, 0) AS quantidade
    FROM dias AS d
    CROSS JOIN categorias AS c
    LEFT JOIN vendas AS v ON v.categoria = c.categoria AND v.data = d.data
),
media_ano AS (
    SELECT categoria, ano, avg(quantidade) AS media FROM por_dia GROUP BY 1, 2
),
desvios AS (
    SELECT p.categoria, p.mes_ano, p.ano, avg(p.quantidade) / nullif(m.media, 0) - 1 AS desvio
    FROM por_dia AS p
    JOIN media_ano AS m USING (categoria, ano)
    GROUP BY p.categoria, p.mes_ano, p.ano, m.media
),
resumo AS (
    SELECT categoria, mes_ano, count(desvio) AS anos, min(desvio) AS menor, max(desvio) AS maior
    FROM desvios
    GROUP BY 1, 2
),
meses AS (
    SELECT unnest(range(1, 13)) AS mes_ano
)
SELECT
    c.categoria,
    m.mes_ano,
    CASE
        WHEN r.anos = 2 AND r.menor >= p.variacao_minima THEN 1 + r.menor
        WHEN r.anos = 2 AND r.maior <= -p.variacao_minima THEN 1 + r.maior
        ELSE 1
    END AS fator
FROM categorias AS c
CROSS JOIN meses AS m
CROSS JOIN analise.premissas_compra AS p
LEFT JOIN resumo AS r ON r.categoria = c.categoria AND r.mes_ano = m.mes_ano;


-- Ajuste = fator médio dos próximos N dias / fator médio dos últimos 90.
-- Dividir pelos 90 dias importa: em janeiro, o ritmo recente já inclui o pico de dezembro, e
-- sem essa conta a compra sairia dobrada justo quando a venda volta ao normal.
CREATE OR REPLACE VIEW analise.ajuste_epoca AS
WITH proximos AS (
    SELECT month(r.data_referencia + i.dia::INTEGER) AS mes_ano
    FROM analise.referencia AS r
    CROSS JOIN analise.premissas_compra AS p
    CROSS JOIN range(1, 366) AS i(dia)
    WHERE i.dia <= p.dias
),
passados AS (
    SELECT month(r.data_referencia - i.dia::INTEGER) AS mes_ano
    FROM analise.referencia AS r
    CROSS JOIN range(0, 90) AS i(dia)
),
medias AS (
    SELECT
        f.categoria,
        (SELECT avg(x.fator) FROM analise.fator_epoca AS x JOIN proximos USING (mes_ano)
         WHERE x.categoria = f.categoria) AS futuro,
        (SELECT avg(x.fator) FROM analise.fator_epoca AS x JOIN passados USING (mes_ano)
         WHERE x.categoria = f.categoria) AS passado
    FROM (SELECT DISTINCT categoria FROM analise.fator_epoca) AS f
)
SELECT
    m.categoria,
    CASE
        WHEN s.categoria IS NOT NULL THEN greatest(coalesce(m.futuro / nullif(m.passado, 0), 1), 1)
        ELSE coalesce(m.futuro / nullif(m.passado, 0), 1)
    END AS ajuste
FROM medias AS m
LEFT JOIN analise.categorias_so_aumentam AS s USING (categoria);


-- O que comprar da curva A.
-- Urgência:
--   Em falta e Repor = as mesmas regras da situação do estoque;
--   Acaba em breve   = está "Ok" (no mínimo ou acima), mas não dura os dias da meta.
-- Quantidade sugerida = o que falta para cobrir a meta, e nunca menos que o estoque mínimo.
-- Para item em falta, o ritmo tende a estar subestimado: prateleira vazia não vende.
CREATE OR REPLACE VIEW analise.compras_curva_a AS
WITH base AS (
    SELECT
        e.*,
        a.ajuste,
        e.qtd_vendida_90d / 90.0 * p.dias AS venda_sem_ajuste,
        e.qtd_vendida_90d / 90.0 * a.ajuste AS venda_por_dia,
        e.qtd_vendida_90d / 90.0 * a.ajuste * p.dias AS venda_prevista
    FROM analise.estoque AS e
    JOIN analise.ajuste_epoca AS a USING (categoria)
    CROSS JOIN analise.premissas_compra AS p
    WHERE e.classe_abc = 'A'
),
urgentes AS (
    SELECT
        *,
        CASE
            WHEN situacao IN ('Em falta', 'Repor') THEN situacao
            WHEN situacao = 'Ok' AND estoque_atual < venda_prevista THEN 'Acaba em breve'
        END AS urgencia,
        floor(estoque_atual / nullif(venda_por_dia, 0))::INTEGER AS dura_dias,
        greatest(ceil(venda_prevista), estoque_minimo)::INTEGER - estoque_atual AS qtd_sugerida
    FROM base
)
SELECT
    *,
    qtd_sugerida * custo AS valor_compra
FROM urgentes
WHERE urgencia IS NOT NULL
ORDER BY
    CASE urgencia WHEN 'Em falta' THEN 1 WHEN 'Repor' THEN 2 ELSE 3 END,
    receita_12m DESC;
