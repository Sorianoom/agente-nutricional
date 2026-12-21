-- Gustos del usuario: lo que no le gusta, alergias o intolerancias y lo que le gusta.
-- La generación de platos, el antojo y Nutri los respetan (antes era una lista fija en el código).
CREATE TABLE IF NOT EXISTS food_preferences (
    id SERIAL PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('dislike', 'allergy', 'like')),
    name TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS food_preferences_kind_name ON food_preferences (kind, lower(name));

-- La lista que antes estaba fija en app/diet_generator.py (EXCLUDED_FOODS).
INSERT INTO food_preferences (kind, name)
VALUES ('dislike', 'brócoli'), ('dislike', 'vinagre'), ('dislike', 'col lombarda'), ('dislike', 'calabacín')
ON CONFLICT DO NOTHING;

-- Nutri puede proponer guardar un gusto (el usuario lo confirma con un botón).
ALTER TABLE chat_actions DROP CONSTRAINT IF EXISTS chat_actions_kind_check;
ALTER TABLE chat_actions ADD CONSTRAINT chat_actions_kind_check CHECK (kind IN ('log_meal', 'add_taste'));
