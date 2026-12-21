-- Días cerrados: con qué objetivo se comparó cada uno, si quedó dentro del ±5 % (racha) y la
-- compensación que había antes, para poder cerrar otra vez el mismo día sin sumar dos veces.
CREATE TABLE IF NOT EXISTS closed_days (
    day DATE PRIMARY KEY,
    totals JSONB NOT NULL,
    target JSONB NOT NULL,
    within BOOLEAN NOT NULL,
    compensation_before JSONB,
    closed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
