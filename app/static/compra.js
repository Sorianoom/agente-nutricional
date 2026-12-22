/* Lista de la compra: un pasillo a la vez, y lo tachado se guarda aunque falle la cobertura. */
(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const load = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch (_) { return d; } };
  const save = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (_) {} };
  const eur = (n) => n.toFixed(2).replace(".", ",") + "\xa0€";
  const st = { aisle: null, fin: false, ...load("compra-vista", {}) };
  let pending = load("compra-pendiente", {}); // key -> true/false, todavía sin guardar en el servidor
  const sheet = $("#cp-sheet"), search = $("#cp-search");
  let panel = null; // lo que enseña la hoja: {url, key} o {index: true}
  const root = () => $("#compra");
  const cost = (cards) => cards.reduce((t, c) => t + Number(c.dataset.cost), 0);
  const isDone = (c) => c.hasAttribute("data-done");
  const cardOf = (key) => $$(".cp-card", root()).find((c) => c.dataset.key === key);

  function aisles() {
    return $$(".cp-aisle", root()).map((el) => {
      const cards = $$(".cp-card", el), buy = cards.filter((c) => !c.classList.contains("is-home"));
      return { el, name: el.dataset.aisle, cards, buy, done: buy.filter(isDone) };
    });
  }

  function render() {
    const r = root();
    if (!$(".cp-work", r)) return;
    const list = aisles();
    const i = Math.max(0, list.findIndex((a) => a.name === st.aisle)), cur = list[i], next = list[i + 1];
    st.aisle = cur.name;
    list.forEach((a) => { a.el.hidden = a !== cur; });
    const buy = list.flatMap((a) => a.buy), done = buy.filter(isDone), left = buy.length - done.length;
    $("#cp-count").textContent = `${done.length} de ${buy.length} en el carro`;
    $("#cp-total").textContent = eur(cost(buy));
    $("#cp-aisle").textContent = cur.name;
    const here = cur.buy.length - cur.done.length;
    $("#cp-left").textContent = here ? here + " por coger" : "Pasillo completo";
    $("[data-prev]", r).disabled = i === 0;
    $("[data-next]", r).disabled = !next;
    const go = $("[data-forward]", r);
    go.textContent = next ? "Siguiente: " + next.name.toLowerCase() : "Terminar la compra";
    go.className = "btn " + (here ? "soft" : "fill");
    $(".cp-work", r).hidden = st.fin; $(".cp-fin", r).hidden = !st.fin;
    $("#cp-fin-title").textContent = left ? (left === 1 ? "Te falta 1 producto." : `Te faltan ${left} productos.`) : "Lo tienes todo.";
    $("#cp-fin-total").textContent = eur(cost(done));
    $$("[data-missing]", r).forEach((b) => { const c = cardOf(b.dataset.missing); b.hidden = !c || isDone(c); });
    save("compra-vista", st);
  }

  function goTo(name) {
    st.aisle = name; st.fin = false;
    render();
    scrollTo({ top: 0, behavior: "smooth" });
  }
  function step(by) { const l = aisles(), to = l[l.findIndex((a) => a.name === st.aisle) + by]; if (to) goTo(to.name); else if (by > 0) { st.fin = true; render(); scrollTo(0, 0); } }

  // ---------- Tachar: al instante en pantalla; al servidor cuando se pueda ----------
  const mark = (c, on) => { c.toggleAttribute("data-done", on); $("[data-tick]", c).setAttribute("aria-pressed", String(on)); };
  let sending = false;
  async function flush() {
    if (sending) return;
    sending = true;
    let ok = true;
    for (const [key, on] of Object.entries(pending)) {
      try {
        const res = await fetch("/compra/tachar", { method: "POST", body: new URLSearchParams({ key, checked: on }) });
        if (!res.ok) throw new Error(res.status);
        if (pending[key] === on) delete pending[key];
      } catch (_) { ok = false; break; }
    }
    sending = false;
    save("compra-pendiente", pending);
    const n = Object.keys(pending).length;
    status(ok ? "" : `Sin conexión. Se guardará${n > 1 ? "n " + n + " cambios" : ""} al volver.`);
    if (ok && n) flush();
  }
  const status = (text) => window.toast(text, true);
  setInterval(() => { if (Object.keys(pending).length) flush(); }, 10000);
  addEventListener("online", flush);

  // ---------- Hoja (producto, días, índice) y buscador ----------
  const show = (d) => { if (!d.open) d.showModal(); };
  const close = (d) => { if (d.open) d.close(); };
  sheet.addEventListener("close", () => { panel = null; });
  function open(p, keep) {
    panel = p;
    const body = $("#cp-sheet-body");
    if (p.index) {
      const rows = aisles().map((a) => {
        const b = document.createElement("button"), name = document.createElement("span"), n = document.createElement("span");
        b.type = "button"; b.dataset.goto = a.name; name.textContent = a.name; n.className = "mute"; n.textContent = `${a.done.length} de ${a.buy.length}`;
        b.append(name, n); return b;
      });
      const card = document.createElement("nav"), title = document.createElement("h2");
      card.className = "card rows"; card.append(...rows); title.textContent = "Pasillos";
      body.replaceChildren(title, card);
    } else {
      if (!keep) body.innerHTML = '<p class="mute">Buscando en Mercadona…</p>';
      htmx.ajax("GET", p.url, { target: "#cp-sheet-body", swap: "innerHTML" });
    }
    show(sheet);
  }
  const openProduct = (key, keep) => open({ key, url: "/compra/producto?key=" + encodeURIComponent(key) }, keep);
  function openSearch(key) {
    $("#cp-q-key").value = key || ""; $("#cp-q").value = "";
    const help = document.createElement("p"), name = key && $(".cp-name", cardOf(key))?.textContent;
    help.className = "mute";
    help.textContent = name ? `Busca el producto que quieres en lugar de «${name}».` : "Escribe el nombre de un producto. Lo añadimos a su pasillo.";
    $("#cp-results").replaceChildren(help);
    close(sheet); show(search); $("#cp-q").focus();
  }

  document.addEventListener("click", (e) => {
    if (e.target === sheet) return close(sheet); // fuera de la hoja
    const b = e.target.closest("button, a");
    if (!b || !b.closest("#compra, dialog")) return;
    const d = b.dataset;
    if ("tick" in d) { const c = b.closest(".cp-card"), on = !isDone(c); mark(c, on); pending[c.dataset.key] = on; save("compra-pendiente", pending); render(); flush(); }
    else if ("goto" in d) { if (panel?.index) close(sheet); goTo(d.goto); }
    else if ("prev" in d) step(-1);
    else if ("next" in d || "forward" in d) step(1);
    else if ("product" in d) openProduct(d.product);
    else if ("show" in d) { const c = cardOf(d.show); close(search); if (c) { goTo(c.closest(".cp-aisle").dataset.aisle); openProduct(d.show); } }
    else if ("days" in d) open({ url: "/compra/dias" });
    else if ("index" in d) open({ index: true });
    else if ("search" in d) openSearch(d.search);
  });

  // ---------- Al volver una lista nueva del servidor ----------
  const applyPending = () => Object.entries(pending).forEach(([k, on]) => { const c = cardOf(k); if (c) mark(c, on); });
  document.addEventListener("htmx:afterSwap", (e) => {
    if (e.detail.target.id !== "compra") return;
    const d = e.detail.requestConfig?.elt?.dataset ?? {};
    if (!$(".cp-work", root())) { Object.assign(st, { aisle: null, fin: false }); save("compra-vista", st); pending = {}; save("compra-pendiente", pending); }
    applyPending();
    if (d.follow) { const c = cardOf(d.follow); if (c) st.aisle = c.closest(".cp-aisle").dataset.aisle; }
    render();
    if (d.then === "product") { close(search); openProduct(d.follow, sheet.open); }
    else if (d.then === "close") close(sheet);
    else if (sheet.open && panel?.url) { if (panel.key && !cardOf(panel.key)) close(sheet); else open(panel, true); }
    if (search.open && $("#cp-q").value) htmx.trigger("#cp-q", "refresh");
    status("");
  });
  applyPending(); render(); flush();
})();
