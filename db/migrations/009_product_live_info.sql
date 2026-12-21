-- Datos al día de cada producto, leídos de la web pública de Mercadona cuando hacen falta:
-- formato del tamaño (kg, l o ud), si sigue a la venta y cuándo se comprobó.
ALTER TABLE foods
    ADD COLUMN IF NOT EXISTS size_format TEXT,
    ADD COLUMN IF NOT EXISTS available BOOLEAN NOT NULL DEFAULT true,
    ADD COLUMN IF NOT EXISTS price_checked_at TIMESTAMPTZ;
