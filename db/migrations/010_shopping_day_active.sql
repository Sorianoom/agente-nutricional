-- Un día de la lista de la compra se puede apagar sin borrarlo (los paquetes se recalculan).
ALTER TABLE shopping_days ADD COLUMN IF NOT EXISTS active BOOLEAN NOT NULL DEFAULT true;
