-- Lista de la compra con productos de Mercadona: precio, formato y foto de cada producto,
-- el producto que el usuario elige para cada ingrediente (se recuerda), cantidades, extras y tachados.
ALTER TABLE foods
    ADD COLUMN IF NOT EXISTS price NUMERIC,
    ADD COLUMN IF NOT EXISTS package_size NUMERIC,        -- kg o litros del paquete entero
    ADD COLUMN IF NOT EXISTS packaging TEXT,
    ADD COLUMN IF NOT EXISTS unit_name TEXT,
    ADD COLUMN IF NOT EXISTS is_variable_weight BOOLEAN,
    ADD COLUMN IF NOT EXISTS thumbnail TEXT;

-- Producto elegido para un ingrediente («leche entera» -> el pack de 6 de siempre).
CREATE TABLE IF NOT EXISTS shopping_choices (
    ingredient_key TEXT PRIMARY KEY,
    food_id INTEGER NOT NULL REFERENCES foods(id) ON DELETE CASCADE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Cada línea de la lista: de la dieta (ingredient_key) o añadida a mano (manual).
-- packages NULL = los que calcule la app; tachado al cogerlo en la tienda.
CREATE TABLE IF NOT EXISTS shopping_lines (
    line_key TEXT PRIMARY KEY,
    food_id INTEGER REFERENCES foods(id) ON DELETE CASCADE,
    manual BOOLEAN NOT NULL DEFAULT false,
    packages INTEGER,
    checked BOOLEAN NOT NULL DEFAULT false
);
