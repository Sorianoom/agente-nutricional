/* Aspecto (diseño y color de VBrain) y modo integrado. Se carga en <head> para que no parpadee. */
(() => {
  const A = window.VB_APPEARANCE;
  const html = document.documentElement;
  const q = new URLSearchParams(location.search);
  const valid = (list, v) => list.some((x) => x.id === v);
  const store = (k, v) => { try { localStorage.setItem(k, v); } catch (_) {} };
  const read = (k) => { try { return localStorage.getItem(k); } catch (_) { return null; } };

  // Dentro de VBrain (iframe o ?embed=1) la navegación la pone VBrain.
  html.classList.toggle("embed", q.get("embed") === "1" || window.self !== window.top);

  function apply(theme, accent) {
    if (!valid(A.themes, theme)) theme = "noche";
    if (!valid(A.accents, accent)) accent = "original";
    const t = A.themes.find((x) => x.id === theme);
    html.dataset.theme = theme;
    html.dataset.accent = accent;
    html.classList.toggle("dark", !t.light);
    html.classList.toggle("light", !!t.light);
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", t.light ? "#f3f4fb" : "#07080d");
    store("vb-theme", theme);
    store("vb-accent", accent);
    document.dispatchEvent(new CustomEvent("appearance", { detail: { theme, accent } }));
  }
  apply(q.get("tema") ?? read("vb-theme"), q.get("color") ?? read("vb-accent"));

  // VBrain avisa por postMessage cuando cambias el aspecto con la app abierta.
  window.addEventListener("message", (e) => {
    if (e.data && e.data.type === "vb-appearance") apply(e.data.theme, e.data.accent);
  });
  // App instalable: el service worker solo hace falta fuera de VBrain y con https (o localhost).
  if ("serviceWorker" in navigator && window.isSecureContext && !html.classList.contains("embed")) {
    window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js").catch(() => {}));
  }
  window.NutriAppearance = { apply, current: () => ({ theme: html.dataset.theme, accent: html.dataset.accent }) };
})();
