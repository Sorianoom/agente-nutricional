# Plan · Agentes de IA de asesoramiento nutricional

Hitos del proyecto. Cada uno tiene una prueba de aceptación: no se marca hasta que la prueba pasa.
Marca la casilla (`- [x]`) en el commit que lo termina. VBrain lee este fichero para mostrar el avance.

Origen de los hitos: specs y planes de `docs/superpowers/` (subsistemas 1-4, jul 2026) y el plan para terminar
la app (`docs/superpowers/specs/2026-12-10-terminar-app-design.md`, fases A-E). Decisiones en VBrain:
`dec-20261210-3vri` (fases A-E) y `dec-20261214-we6p` (una interfaz con los tokens de VBrain, sola y como módulo).

## Hecho

- [x] M1 · Fundamentos: FastAPI + Postgres en Docker Compose, catálogo de Mercadona, ingesta de PDFs de dietas y mediciones, emparejado de alimentos y panel de evolución — prueba: `docker compose up` arranca, `/health` responde ok y el panel muestra peso y grasa de los PDFs importados
- [x] M2 · Macros objetivo: perfil, medidas manuales, TDEE real determinista y recomendación con el Agent SDK — prueba: `/macros` muestra kcal y macros por fórmula y, tras «Recalcular con IA», la recomendación guardada (tests de `test_macros*.py` en verde)
- [x] M3 · Generador de dietas: día completo y comida suelta con el Agent SDK, tolerancia ±5 % con reintentos y «guardar como comido» — prueba: generar un día en `/generar-dieta` da 4 comidas dentro de tolerancia y solo entonces se puede guardar
- [x] M4 · Compensación multi-día, antojos y corrección: comidas fuera de plan, cierre del día, compensación aplicada al objetivo, encajar un antojo y corregir el último día cerrado — prueba: cerrar un día por encima del objetivo reduce el objetivo de los días siguientes en `/macros`, y un antojo imposible se rechaza sin llamar a Claude
- [x] M5 · Fase A, base sólida: uv + ruff + CI con Postgres, migraciones versionadas (`db/migrations`), tests aislados y datos de demo ficticios — prueba: la CI de GitHub pasa en verde y `POSTGRES_DB=nutricion_demo uv run python -m scripts.demo_data` crea la demo
- [x] M6 · Datos reales de Mario: perfil, 6 mediciones y 5 planes de la nutricionista desde sus PDFs, con alias revisados para los ingredientes — prueba: reimportar los PDFs no duplica nada y más del 95 % de los ingredientes quedan enlazados con el catálogo
- [x] M7 · Fase B, chat «Nutri»: Agent SDK con herramientas propias de lectura y de acción, confirmación antes de escribir, streaming y conversaciones guardadas — prueba: en `/chat`, «He desayunado 60 g de avena» propone la comida, «Confirmar» la apunta y la conversación sigue ahí al recargar
- [x] M8 · Fase C1, estética de VBrain: tokens sincronizados con `scripts/sync_vbrain_theme.py`, barra lateral en escritorio, barra inferior y «Más» en el móvil, selector de apariencia y modo integrado (`?embed=1` o iframe) — prueba: con `?tema=cristal` y con `?embed=1` cada página se ve con el diseño de VBrain y sin navegación duplicada
- [x] M9 · Fase C2, pantalla «Hoy» como inicio: anillos de kcal y macros (consumido frente al objetivo con compensación), comidas del día y acciones rápidas (registrar, generar, antojo, preguntar a Nutri) — prueba: al registrar una comida, los anillos de `/` cambian sin recargar a mano y cuadran con `/registrar-comida`
- [x] M10 · Fase C3, gráficas de evolución: cifras de peso, grasa y kcal comidas; peso con media móvil de 3 mediciones; % de grasa; kcal medias por día registrado de cada semana frente al objetivo; y cada plan de la nutricionista como su día medio (antes sumaba los 7 días: ~17.000 kcal) con tabla de macros — prueba: cada plan marca la media de sus 7 días calculada con el catálogo (los PDFs no traen kcal; los de Mario dan 2.381-2.548 kcal) y en el móvil nada se sale de la pantalla

## Falta

- [ ] M11 · Fase C4, módulo `nutricion` en VBrain: manifiesto, pantalla `/nutricion` con la app en modo integrado, tema y color pasados a la app, y tarjeta en «Hoy» de VBrain — prueba: en el PC, al abrir Nutrición en VBrain se usa la app sin salir y con su tarjeta en «Hoy»; al cambiar el diseño de VBrain cambia también la app sin recargar; al apagar el módulo desaparece
- [ ] M12 · Fase C5, PWA y pulido: manifest e iconos, tildes en toda la interfaz, chat revisado en el móvil y la app accesible por Tailscale en un puerto libre, también dentro de VBrain en el iPhone (https) — prueba: desde el iPhone se instala en la pantalla de inicio, se abre a pantalla completa, también se usa desde Nutrición en VBrain y ningún texto sale sin tilde
- [ ] M13 · Fase D1, foto de la comida → macros: Nutri identifica alimentos y gramos en la foto, los empareja con el catálogo y deja corregir antes de registrar — prueba: con 3 fotos reales, los alimentos propuestos son los correctos y nada se apunta sin confirmar
- [ ] M14 · Fase D2, lista de la compra semanal: a partir de los días generados, agrupada por sección de Mercadona y con cantidades sumadas — prueba: con 3 días generados, cada ingrediente aparece una vez con la suma de sus gramos y en su sección
- [ ] M15 · Fase D3, resumen semanal: adherencia a los macros, tendencia de peso y comentario breve de Nutri bajo botón — prueba: el resumen de una semana de la demo da las mismas cifras que el cálculo a mano y solo llama a Claude al pulsar el botón
- [ ] M16 · Fase D4, racha de días dentro de tolerancia en «Hoy» — prueba: con datos de demo, la racha cuenta los días cerrados seguidos dentro de ±5 % y se reinicia al fallar uno
- [ ] M17 · Fase E1, README en inglés: capturas de escritorio y móvil, arquitectura en mermaid, decisiones de diseño y cómo ejecutarlo — prueba: alguien de fuera clona el repo y arranca la demo siguiendo solo el README
- [ ] M18 · Fase E2, GIF del chat y demo pública: GIF de Nutri usando herramientas y decisión de Mario sobre alojar la demo (datos ficticios, chat desactivado) o quedarse en capturas — prueba: el GIF está en el README y la demo elegida funciona sin llamar a Claude
