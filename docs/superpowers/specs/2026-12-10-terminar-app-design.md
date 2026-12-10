# Terminar la app: chat con agente, rediseño y escaparate — Diseño

## Contexto

Los 4 subsistemas del plan original están implementados (fundamentos, macros objetivo, generador
de dietas, compensación y antojos) con 64 tests. Lo que falta para darla por terminada (Mario,
10-dic-2026: «quiero dejarlo útil y bonito con su chatbot y con cosas guays»):

- Que funcione de verdad para el uso diario de Mario, con sus datos (están en el PC de Windows).
- Un **chat con un agente** que use los datos y las funciones que ya existen.
- Un **diseño bonito** y pensado para el móvil (se usa por Tailscale desde el teléfono).
- Funciones llamativas y útiles.
- Un escaparate para el GitHub: README, capturas y demo.

Se mantienen las decisiones de base: usuario único, FastAPI + Jinja2 + HTMX sin build de Node,
Postgres, Docker Compose en local, Tailscale como único perímetro y **toda llamada a Claude por
el Agent SDK con la suscripción** (`setting_sources=[]`, `cwd` propio, `system_prompt` explícito).

## Fase A — Base sólida

- Arreglar el test que depende del orden (`test_post_corregir_updates_meal`: pasa solo, falla
  con la suite completa).
- `pyproject.toml` con uv, ruff y mypy; GitHub Actions con Postgres de servicio (tests sin
  llamadas reales: el Agent SDK siempre mockeado en CI).
- Migraciones versionadas sencillas (`db/migrations/NNN_*.sql` + tabla `schema_version`) en vez
  de un solo `schema.sql`, para poder añadir tablas sin perder los datos de Mario.
- Traer los datos del PC de Windows con `pg_dump` y restaurarlos aquí.
- `scripts/demo_data.py`: perfil, 12 semanas de medidas, versiones de dieta y comidas
  registradas **ficticias**, para desarrollar, capturas y demo (solo contra `localhost`).

## Fase B — Chat con el agente «Nutri»

Página `/chat` (y burbuja accesible desde cualquier pantalla en el móvil).

- **Motor**: `ClaudeSDKClient` del Agent SDK con herramientas propias en proceso
  (`create_sdk_mcp_server` + `@tool`), sin herramientas de Claude Code (`allowed_tools` = solo
  las propias). Respuesta en streaming al navegador (SSE).
- **Herramientas de lectura**: perfil y objetivo; macros objetivo vigentes (con compensación
  aplicada); hoy (comidas registradas y lo que queda); evolución de peso/grasa; buscar alimentos
  del catálogo con sus macros; histórico de días cerrados.
- **Herramientas de acción** (piden confirmación en la interfaz antes de escribir): registrar una
  comida, generar el día o una comida, encajar un antojo, cerrar el día. Reutilizan las funciones
  que ya existen, no duplican lógica.
- **Memoria**: conversaciones en Postgres (`chat_sessions`, `chat_messages`), con la lista de
  conversaciones a un lado en escritorio.
- **Límites**: no es consejo médico (aviso fijo y en el prompt); responde con los datos de la app
  y dice cuándo no los tiene; números siempre calculados por las herramientas, no inventados.
- **Coste**: cada mensaje es una llamada a la suscripción; el prompt de sistema y las
  herramientas se mantienen cortos para no gastar cuota.

## Fase C — Rediseño

- **Pantalla «Hoy» como inicio**: anillos de kcal y macros (consumido vs objetivo del día, con la
  compensación), las 4 comidas del día, acciones rápidas (registrar, generar, antojo, preguntar a
  Nutri).
- Navegación inferior en el móvil y lateral en escritorio; tema claro/oscuro; PWA instalable
  (manifest + iconos) para abrirla como app desde el teléfono.
- Gráficas de evolución más cuidadas (peso con media móvil, grasa, kcal por semana).
- Misma pila: plantillas Jinja2 + HTMX + CSS propio (sin Node).

## Fase D — Funciones extra

1. **Foto de la comida → macros**: subes una foto, el agente (herramienta `Read` sobre la imagen)
   identifica alimentos y estima gramos, los empareja con el catálogo y te deja corregir antes de
   registrar.
2. **Lista de la compra**: a partir de los días generados de la semana, agrupada por sección del
   supermercado y con cantidades sumadas.
3. **Resumen semanal**: adherencia a los macros, tendencia de peso y un comentario breve de Nutri
   (botón, no automático, para no gastar cuota).
4. **Racha de días dentro de tolerancia** en la pantalla «Hoy».

## Fase E — Escaparate

- README en inglés con capturas (escritorio y móvil), arquitectura (mermaid), decisiones de
  diseño (Agent SDK con suscripción y su configuración de bajo coste, herramientas propias,
  tolerancias y reintentos, compensación multi-día) y cómo ejecutarlo.
- GIF del chat usando las herramientas.
- Demo pública: la app con los datos ficticios y el chat desactivado (sin llamadas a Claude),
  o solo capturas y GIF si alojarla no compensa. Se decide al llegar.

## Orden

A → B → C → D → E. Cada fase con su plan (`docs/superpowers/plans/`) y sus tests; las llamadas
reales a Claude se prueban una vez por funcionalidad, no en bucle.
