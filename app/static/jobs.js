/* Tareas largas con progreso en directo («Proponme» y «Otro plato»).
   Un formulario o botón con data-job="/ruta" lanza la tarea en el servidor; aquí se pintan los
   pasos que va dando Claude (SSE de /trabajos/{id}) y al final se pone el resultado en data-target. */
(() => {
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  const fmt = (ms) => { const s = Math.floor(ms / 1000); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };

  function addStep(list, ev) {
    list.querySelector(".run")?.classList.replace("run", "ok");
    const li = document.createElement("li");
    li.className = ev.level === "warn" ? "warn" : ev.level === "ok" ? "ok" : "run";
    li.innerHTML = `<i aria-hidden="true"></i><div>${esc(ev.text)}${ev.detail ? `<small>${esc(ev.detail)}</small>` : ""}</div>`;
    list.append(li);
  }

  async function run(trigger, body) {
    const d = trigger.dataset, target = document.querySelector(d.target);
    const form = trigger.closest("form[data-job]") ?? document.querySelector(`form[data-job][data-target="${d.target}"]`);
    const before = [...target.childNodes];
    const box = document.createElement("section");
    box.className = "panel job";
    box.setAttribute("role", "status");
    box.innerHTML = `<div class="line"><h2>${esc(d.title)}</h2><span class="mute clock">0:00</span></div><ol class="job-steps"><li class="run"><i aria-hidden="true"></i><div>Empezando</div></li></ol>`;
    const list = box.querySelector("ol");
    target.replaceChildren(box);
    if (form) form.hidden = true;
    box.scrollIntoView({ block: "nearest" });
    const t0 = Date.now();
    const clock = setInterval(() => { box.querySelector(".clock").textContent = fmt(Date.now() - t0); }, 1000);
    const fail = (text) => { // vuelve a lo que había: no se pierde la propuesta anterior
      clearInterval(clock);
      target.replaceChildren(...before);
      if (form) form.hidden = before.some((n) => n.nodeType === 1 && n.matches(".proposal"));
      window.toast(text);
    };
    const finish = (html) => {
      clearInterval(clock);
      htmx.swap(target, html, { swapStyle: "innerHTML" });
      const ready = target.querySelector(".proposal");
      if (form) form.hidden = !!ready;
      if (!ready) return;
      list.querySelector(".run")?.classList.replace("run", "ok");
      const how = document.createElement("details"); // lo que ha hecho queda plegado: «cómo lo he calculado»
      how.className = "how-it-went";
      how.innerHTML = `<summary>Cómo lo he calculado · ${fmt(Date.now() - t0)}</summary>`;
      how.append(list);
      ready.append(how);
    };
    let id;
    try {
      const r = await fetch(d.job, { method: "POST", body });
      if (!r.ok) throw new Error(r.status);
      id = (await r.json()).job;
    } catch { return fail("No se pudo empezar. Comprueba la conexión."); }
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
    if (form) { e.preventDefault(); run(form, new FormData(form)); return; }
    // Formularios normales: no se envían dos veces.
    const b = e.target.closest('form[method="post"]')?.querySelector("button:not([type=button])");
    if (b && !e.defaultPrevented) setTimeout(() => (b.disabled = true));
  });
  addEventListener("pageshow", () => document.querySelectorAll('form[method="post"] button:disabled').forEach((b) => { b.disabled = false; }));
  document.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-job]");
    if (!btn) return;
    const body = new FormData(document.querySelector(btn.dataset.include) ?? undefined);
    for (const [k, v] of Object.entries(JSON.parse(btn.dataset.vals || "{}"))) body.set(k, v);
    run(btn, body);
  });
})();
