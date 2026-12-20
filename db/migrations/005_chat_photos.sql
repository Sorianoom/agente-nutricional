-- Fotos de comida en el chat: la imagen (ya reducida en el navegador) se guarda con su mensaje.
ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS image BYTEA;
ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS image_type TEXT;
