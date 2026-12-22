-- El plan de un día concreto cuando no es el de la nutricionista: los platos que propuso Claude y el
-- usuario puso en su día. Cada plato lleva sus ingredientes con gramos y su receta.
CREATE TABLE IF NOT EXISTS day_plans (
    day DATE PRIMARY KEY,
    meals JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- El objetivo de macros sale siempre de la fórmula: el cálculo con IA se ha quitado.
DROP TABLE IF EXISTS macro_targets;
