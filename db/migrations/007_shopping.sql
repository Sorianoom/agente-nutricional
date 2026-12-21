-- Lista de la compra: días que el usuario añade (generados o la semana del plan de la nutricionista).
-- Cada día guarda sus comidas con ingredientes y gramos; la lista se calcula sumando.
CREATE TABLE IF NOT EXISTS shopping_days (
    id SERIAL PRIMARY KEY,
    label TEXT NOT NULL,
    meals JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
