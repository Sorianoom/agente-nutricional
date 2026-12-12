-- Equivalencias revisadas a mano: nombre de ingrediente de un plan -> producto
-- del catalogo. Tienen prioridad sobre el parecido de texto, que falla con
-- nombres genericos ("Aceite de oliva" -> una barra de pan de aceite).
CREATE TABLE IF NOT EXISTS food_aliases (
    alias TEXT PRIMARY KEY,
    food_id INTEGER NOT NULL REFERENCES foods(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
