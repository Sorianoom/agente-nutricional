-- Recetas de los platos: la rápida se guarda al generar; la completa, al pedirla (y se reutiliza).
CREATE TABLE IF NOT EXISTS recipes (
    id SERIAL PRIMARY KEY,
    title TEXT NOT NULL,
    minutes INTEGER,
    steps JSONB NOT NULL DEFAULT '[]',
    full_recipe JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Qué receta corresponde a cada comida de un día (generado o del plan de la nutricionista).
CREATE TABLE IF NOT EXISTS meal_recipes (
    diet_version_id INTEGER NOT NULL REFERENCES diet_versions(id) ON DELETE CASCADE,
    day_label TEXT NOT NULL,
    meal_name TEXT NOT NULL,
    recipe_id INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
    PRIMARY KEY (diet_version_id, day_label, meal_name)
);
