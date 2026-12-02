-- 12_metricas_rfm.sql
-- RFM (Recência, Frequência e valor Monetário): nota de 1 a 5 em cada letra e um SEGMENTO que
-- diz o que fazer com o cliente. Usa os 24 meses de histórico.
--
-- R (recência) não usa só os dias desde a última visita: 60 dias sem vir é normal para quem usa a
-- moto no fim de semana e grave para um motoboy. Por isso a nota compara o tempo sem vir com o
-- intervalo habitual DE CADA CLIENTE (o mesmo do status em 07_metricas_clientes.sql):
--   5 = dentro do ritmo (até 1x);  4 = até 1,5x;  3 = até 2x  -> status Ativo;
--   2 = até 4x -> Em risco;  1 = mais que 4x -> Inativo.
-- F (visitas) e M (gasto): posição do cliente entre todos, em 5 faixas iguais (5 = 20% maiores).
-- Empates recebem a mesma nota (percent_rank, e não ntile, que separaria empatados ao acaso).

-- Segmentos: um por linha, com a ordem de prioridade e a ação sugerida (fácil de mudar aqui).
CREATE OR REPLACE VIEW analise.segmentos_rfm AS
SELECT * FROM (VALUES
    (1, 'Não pode perder', 'Ligar hoje: gastava muito e parou de vir'),
    (2, 'Esfriando', 'Mandar mensagem com um motivo para voltar'),
    (3, 'Perdidos', 'Campanha de reativação, se o custo for baixo'),
    (4, 'Campeões', 'Atender bem e não dar desconto à toa'),
    (5, 'Fiéis', 'Oferecer revisão completa ou um item a mais'),
    (6, 'Novos', 'Garantir a segunda visita'),
    (7, 'Ocasionais', 'Lembrar da loja na época de troca')
) AS t(prioridade, segmento, acao);


CREATE OR REPLACE VIEW analise.clientes_rfm AS
WITH base AS (
    SELECT
        p.*,
        p.dias_desde_ultima_visita / p.intervalo_habitual AS atraso,
        r.data_referencia
    FROM analise.clientes_perfil AS p
    CROSS JOIN analise.referencia AS r
    WHERE p.qtd_visitas IS NOT NULL
),
notas AS (
    SELECT
        *,
        CASE
            WHEN atraso <= 1 THEN 5
            WHEN atraso <= 1.5 THEN 4
            WHEN atraso <= 2 THEN 3
            WHEN atraso <= 4 THEN 2
            ELSE 1
        END AS nota_r,
        least(5, 1 + floor(5 * percent_rank() OVER (ORDER BY qtd_visitas)))::INTEGER AS nota_f,
        least(5, 1 + floor(5 * percent_rank() OVER (ORDER BY gasto_total)))::INTEGER AS nota_m
    FROM base
),
segmentos AS (
    SELECT
        *,
        (nota_f + nota_m) / 2 AS nota_fm,  -- quanto o cliente vale para a loja
        CASE
            WHEN nota_r <= 2 AND (nota_f + nota_m) / 2 >= 4 THEN 'Não pode perder'
            WHEN nota_r = 2 THEN 'Esfriando'
            WHEN nota_r = 1 THEN 'Perdidos'
            WHEN nota_f >= 4 AND nota_m >= 4 AND nota_r >= 4 THEN 'Campeões'
            WHEN primeira_visita > data_referencia - 90 THEN 'Novos'
            WHEN (nota_f + nota_m) / 2 >= 3 THEN 'Fiéis'
            ELSE 'Ocasionais'
        END AS segmento
    FROM notas
)
SELECT
    s.* EXCLUDE (data_referencia),
    s.nota_r || s.nota_f || s.nota_m AS codigo_rfm,  -- ex.: '255' = sumindo, mas valioso
    g.prioridade,
    g.acao
FROM segmentos AS s
JOIN analise.segmentos_rfm AS g USING (segmento);
