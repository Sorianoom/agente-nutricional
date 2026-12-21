/* Tareas largas con progreso en directo (Generar dieta, Antojo, Cambiar comida).
   Un formulario o botón con data-job="/ruta/empezar" lanza la tarea en el servidor; aquí se
   pintan los pasos que va dando Claude (SSE de /trabajos/{id}) y al final se pone el resultado. */
(() => {
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  const fmt = (ms) => { const s = Math.floor(ms / 1000); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
  const ICON = { run: '<span class="spin" aria-hidden="true"></span>', ok: "✓", warn: "!", info: "✓" };

  function panel(title, eta) {
    const el = document.createElement("section");
    el.className = "card job";
    el.setAttribute("role", "status");
    el.setAttribute("aria-live", "polite");
    el.innerHTML = `
      <header class="job-head">
        <span class="spin big" aria-hidden="true"></span>
        <div><p class="job-title">${esc(title)}</p><p class="muted small">${esc(eta)} · <span class="job-clock">0:00</span></p></div>
      </header>
      <ol class="job-steps"><li class="run placeholder"><span class="ico">${ICON.run}</span><div><b>Empezando…</b></div></li></ol>`;
    return el;
  }

  function addStep(list, ev) {
    list.querySelector(".placeholder")?.remove();
    const prev = list.lastElementChild;
    if (prev && prev.classList.contains("run")) { prev.classList.replace("run", "done"); prev.querySelector(".ico").textContent = ICON.info; }
    const li = document.createElement("li");
    const state = ev.level === "warn" ? "warn" : ev.level === "ok" ? "done ok" : "run";
    li.className = state;
    li.innerHTML = `<span class="ico">${state === "run" ? ICON.run : ICON[ev.level] || "✓"}</span>
      <div><b>${esc(ev.text)}</b>${ev.detail ? `<p>${esc(ev.detail)}</p>` : ""}</div>`;
    list.append(li);
  }

  async function run(trigger, body) {
    const d = trigger.dataset;
    const target = document.querySelector(d.target);
    const swap = d.swap || "innerHTML";
    const button = trigger.tagName === "FORM" ? trigger.querySelector('[type="submit"]') : trigger;
    const box = panel(d.title || "Trabajando", d.eta || "");
    const list = box.querySelector(".job-steps");
    if (swap === "outerHTML") { target.classList.add("is-working"); target.append(box); }
    else { target.replaceChildren(box); }
    box.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
    button?.setAttribute("aria-busy", "true");
    if (button) button.disabled = true;
    const t0 = Date.now();
    const clock = setInterval(() => { box.querySelector(".job-clock").textContent = fmt(Date.now() - t0); }, 1000);
    const finish = (html) => {
      clearInterval(clock);
      // Lo que ha hecho queda plegado encima del resultado: «cómo lo he calculado».
      const steps = list.querySelectorAll("li:not(.placeholder)");
      if (swap !== "outerHTML" && steps.length) {
        list.querySelector(".run")?.classList.replace("run", "done");
        list.querySelectorAll(".done .spin").forEach((s) => s.replaceWith("✓"));
        html = `<details class="card job-log"><summary>Cómo lo he calculado · ${steps.length} pasos en ${fmt(Date.now() - t0)}</summary>
          <ol class="job-steps">${list.innerHTML}</ol></details>` + html;
      }
      if (button) { button.disabled = false; button.removeAttribute("aria-busy"); }
      if (window.htmx?.swap) htmx.swap(target, html, { swapStyle: swap });
      else { target[swap === "outerHTML" ? "outerHTML" : "innerHTML"] = html; }
      if (swap !== "outerHTML") target.scrollIntoView({ behavior: "auto", block: "start" });
    };
    let id;
    try {
      const r = await fetch(d.job, { method: "POST", body });
      if (!r.ok) throw new Error(r.status);
      id = (await r.json()).job;
    } catch {
      return finish('<div class="card"><p><span class="badge bad">No se pudo empezar</span> Comprueba la conexión y vuelve a intentarlo.</p></div>');
    }
    // Al reconectar, el servidor repite todos los pasos desde el principio: se saltan los ya vistos.
    let seen = 0, n = 0;
    const source = new EventSource(`/trabajos/${id}`);
    source.onopen = () => { n = 0; };
    source.onmessage = (e) => {
      n += 1;
      if (n <= seen) return;
      seen = n;
      const ev = JSON.parse(e.data);
      if (ev.type === "step") addStep(list, ev);
      if (ev.type === "done") { source.close(); finish(ev.html); }
    };
  }

  document.addEventListener("submit", (e) => {
    const form = e.target.closest("form[data-job]");
    if (!form) {
      // Formularios normales: el botón muestra que está enviando, y no se envía dos veces.
      const plain = e.target.closest("form:not([hx-post]):not([hx-get])");
      const b = plain?.querySelector('[type="submit"]');
      if (b && !e.defaultPrevented) { b.setAttribute("aria-busy", "true"); setTimeout(() => (b.disabled = true)); }
      return;
    }
    e.preventDefault();
    run(form, new FormData(form));
  });
  window.addEventListener("pageshow", () => document.querySelectorAll('button[aria-busy="true"]').forEach((b) => { b.disabled = false; b.removeAttribute("aria-busy"); }));
  document.addEventListener("click", (e) => {
    // «Cambiar este plato» tras marcar un ingrediente como no me gusta: lanza el cambio de esa comida.
    const change = e.target.closest("[data-change-meal]");
    if (change) { change.closest(".card")?.querySelector("button[data-job]")?.click(); return; }
    const btn = e.target.closest("button[data-job]");
    if (!btn || btn.disabled) return;
    const body = new FormData();
    const scope = btn.dataset.include ? document.querySelector(btn.dataset.include) : null;
    scope?.querySelectorAll("input[name], select[name], textarea[name]").forEach((i) => body.append(i.name, i.value));
    for (const [k, v] of Object.entries(JSON.parse(btn.dataset.vals || "{}"))) body.set(k, v);
    run(btn, body);
  });
})();
