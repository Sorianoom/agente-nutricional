/* Lo común a todas las pantallas. Se carga en <head> para que el modo integrado no parpadee. */
(() => {
  const html = document.documentElement;
  const q = new URLSearchParams(location.search);
  const LIGHT = ["cristal"]; // los diseños claros de VBrain; el resto son oscuros

  // Dentro de VBrain (iframe o ?embed=1), Nutri se pone clara u oscura con él; fuera, con el teléfono.
  const embed = q.get("embed") === "1" || window.self !== window.top;
  html.classList.toggle("embed", embed);
  const store = window.sessionStorage;
  function apply(theme) {
    if (!theme) return;
    try { store.setItem("tema", theme); } catch (_) {}
    html.classList.toggle("light", LIGHT.includes(theme));
    html.classList.toggle("dark", !LIGHT.includes(theme));
  }
  if (embed) { let saved = null; try { saved = store.getItem("tema"); } catch (_) {} apply(q.get("tema") ?? saved); }
  window.addEventListener("message", (e) => { if (embed && e.data && e.data.type === "vb-appearance") apply(e.data.theme); });

  if ("serviceWorker" in navigator && window.isSecureContext && !embed) {
    window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js").catch(() => {}));
  }

  let timer;
  window.toast = (text, stay) => {
    const t = document.getElementById("toast");
    clearTimeout(timer);
    t.textContent = text; t.hidden = !text;
    if (text && !stay) timer = setTimeout(() => { t.hidden = true; }, 4000);
  };

  document.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) { if (e.target.matches("dialog")) e.target.close(); return; }
    const d = b.dataset;
    if (d.panel) { // pestañas: enseña su panel y esconde los de sus hermanas
      b.parentElement.querySelectorAll("[data-panel]").forEach((o) => {
        o.setAttribute("aria-pressed", String(o === b));
        document.querySelector(o.dataset.panel).hidden = o !== b;
      });
    } else if (d.fold) { // una comida del día: abre la suya y cierra las demás
      const open = b.getAttribute("aria-expanded") !== "true";
      b.parentElement.querySelectorAll("[data-fold]").forEach((o) => {
        const on = open && o === b;
        o.setAttribute("aria-expanded", String(on));
        document.querySelector(o.dataset.fold).hidden = !on;
      });
    } else if (d.step) { // − / + de gramos
      const i = b.closest(".stepper").querySelector("input");
      i.value = Math.max(0, Math.round((parseFloat(i.value.replace(",", ".")) || 0) + Number(d.step)));
      i.dispatchEvent(new Event("change", { bubbles: true }));
    } else if (d.fill) { const i = document.querySelector(d.fill); i.value = b.textContent; i.focus(); }
    else if (d.dialog) document.querySelector(d.dialog).showModal();
    else if ("close" in d) b.closest("dialog").close();
    else if (d.point) {
      const c = b.closest("[data-chart]");
      c.querySelectorAll("circle").forEach((o, n) => o.classList.toggle("on", n === Number(d.point)));
      c.parentElement.querySelector("[data-point-text]").textContent = b.getAttribute("aria-label");
    } else if (d.bar) {
      b.parentElement.querySelectorAll("[data-bar]").forEach((o) => o.setAttribute("aria-pressed", String(o === b)));
      document.querySelector("[data-bar-text]").textContent = d.bar;
    }
  });

  document.addEventListener("htmx:responseError", (e) => {
    let text = "";
    try { const detail = JSON.parse(e.detail.xhr.responseText).detail; if (typeof detail === "string") text = detail; } catch (_) {}
    window.toast(text || "No se pudo guardar. Inténtalo otra vez.");
  });
  document.addEventListener("htmx:sendError", () => window.toast("Sin conexión con tu PC. Inténtalo otra vez."));
})();
