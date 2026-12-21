/* Lista de la compra: un pasillo a la vez, modos Lista y Tienda, y lo tachado se guarda aunque falle la cobertura. */
(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const load = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch (_) { return d; } };
  const save = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (_) {} };
  const eur = (n) => n.toFixed(2).replace(".", ",") + "\xa0€";
  const st = { mode: "lista", aisle: null, fin: false, ...load("compra-vista", {}) };
  let pending = load("compra-pendiente", {}); // key -> true/false, todavía sin guardar en el servidor
  const sheet = $("#cp-sheet"), search = $("#cp-search");
  let panel = null; // lo que enseña la hoja: {url, key} o {index: true}
  const root = () => $("#compra");
  const wide = matchMedia("(min-width: 1024px)");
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
    const all = aisles(), shop = st.mode === "tienda";
    let list = all.filter((a) => (shop ? a.buy.length : a.cards.length));
    if (!list.length) { st.mode = "lista"; st.fin = false; return render(); }
    // El pasillo guardado puede haber desaparecido: el siguiente que quede.
    let i = list.findIndex((a) => a.name === st.aisle);
    if (i < 0) { const from = all.findIndex((a) => a.name === st.aisle); i = Math.max(0, list.findIndex((a) => all.indexOf(a) >= from)); }
    const cur = list[i], next = list[i + 1];
    st.aisle = cur.name;
    r.dataset.mode = st.mode;
    all.forEach((a) => { a.el.hidden = a !== cur; });
    $$("[data-mode-to]", $(".cp-modes", r)).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.modeTo === st.mode)));
    $("#cp-aisle").textContent = cur.name;
    const products = (n) => n + (n === 1 ? " producto" : " productos");
    $("#cp-sub").textContent = shop ? `${cur.done.length} de ${cur.buy.length} en el carro` : `${products(cur.buy.length)} · ${eur(cost(cur.buy))}`;

    const steps = $(".cp-steps", r);
    steps.replaceChildren(...list.map((a, n) => {
      const b = document.createElement("button"), bar = document.createElement("span"), fill = document.createElement("i");
      b.type = "button"; b.dataset.goto = a.name; b.setAttribute("aria-label", "Ir a " + a.name);
      if (n === i) b.setAttribute("aria-current", "step");
      fill.style.width = shop ? (100 * a.done.length) / a.buy.length + "%" : n <= i ? "100%" : "0";
      bar.append(fill); b.append(bar); return b;
    }));
    $$(".cp-index", document).forEach((nav) => $$("[data-goto]", nav).forEach((b) => {
      const a = list.find((x) => x.name === b.dataset.goto);
      b.hidden = !a;
      if (!a) return;
      b.toggleAttribute("aria-current", a === cur);
      b.toggleAttribute("data-full", shop && a.done.length === a.buy.length);
      $("small", b).textContent = shop ? `${a.done.length} de ${a.buy.length}` : `${a.buy.length} · ${eur(cost(a.buy))}`;
    }));

    const buy = all.flatMap((a) => a.buy), done = buy.filter(isDone), left = buy.length - done.length;
    $("#cp-foot-l").textContent = shop ? eur(cost(done)) + " en el carro" : eur(cost(buy)) + " en total";
    $("#cp-foot-r").textContent = shop ? "de " + eur(cost(buy)) : products(buy.length);
    $("[data-prev]", r).disabled = i === 0;
    const go = $("[data-next]", r);
    $("span", go).textContent = next ? next.name : shop ? "Terminar la compra" : "Ir a la tienda";
    go.classList.toggle("full", shop && cur.done.length === cur.buy.length);
    go.dataset.next = next ? next.name : "";

    const fin = st.fin && shop;
    $(".cp-work", r).hidden = fin; $(".cp-side", r).hidden = fin; $(".cp-fin", r).hidden = !fin;
    $("#cp-fin-sub").textContent = `${done.length} de ${products(buy.length)} en el carro`;
    $("#cp-fin-title").textContent = left ? (left === 1 ? "Te falta 1" : "Te faltan " + left) : "Lo tienes todo";
    $("#cp-fin-total").textContent = eur(cost(done));
    $$("[data-missing]", r).forEach((li) => { const c = cardOf(li.dataset.missing); li.hidden = !c || isDone(c); });
    save("compra-vista", st);
  }

  function goTo(name) {
    st.aisle = name; st.fin = false;
    render();
    const box = $("#cp-scroll"); if (box) box.scrollTop = 0;
  }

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
  function status(text) { const s = $("#cp-status"); s.textContent = text; s.hidden = !text; }
  setInterval(() => { if (Object.keys(pending).length) flush(); }, 10000);
  addEventListener("online", flush);

  // ---------- Hoja (producto, días, índice) y buscador ----------
  function show(d) { if (d.open) return; if (d === sheet && wide.matches) d.show(); else d.showModal(); document.body.classList.toggle("cp-has-sheet", sheet.open && wide.matches); }
  function close(d) { if (d.open) d.close(); }
  sheet.addEventListener("close", () => { panel = null; document.body.classList.remove("cp-has-sheet"); });
  function open(p, keep) {
    panel = p;
    const body = $("#cp-sheet-body");
    if (p.index) {
      const nav = $(".cp-index", root()).cloneNode(true), head = document.createElement("div");
      head.className = "cp-sheet-title"; head.innerHTML = "<h2>Pasillos</h2>";
      body.replaceChildren(head, nav); render();
    } else {
      if (!keep) body.innerHTML = '<p class="cp-help"><span class="spin"></span> Buscando en Mercadona…</p>';
      htmx.ajax("GET", p.url, { target: "#cp-sheet-body", swap: "innerHTML" });
    }
    show(sheet);
  }
  const openProduct = (key, keep) => open({ key, url: "/compra/producto?key=" + encodeURIComponent(key) }, keep);
  function openSearch(key) {
    $("#cp-q-key").value = key || ""; $("#cp-q").value = "";
    const help = document.createElement("p"), name = key && $(".cp-name", cardOf(key))?.textContent;
    help.className = "cp-help";
    help.textContent = name ? `Busca el producto que quieres en lugar de «${name}».` : "Escribe el nombre de un producto. Lo añadimos a su pasillo.";
    $("#cp-results").replaceChildren(help);
    close(sheet); show(search); $("#cp-q").focus();
  }

  document.addEventListener("click", (e) => {
    if (e.target === sheet) return close(sheet); // fuera de la hoja
    const b = e.target.closest("button, a");
    if (!b || !b.closest("#compra, .cp-dialog")) return;
    const d = b.dataset;
    if ("tick" in d) { const c = b.closest(".cp-card"), on = !isDone(c); mark(c, on); pending[c.dataset.key] = on; save("compra-pendiente", pending); render(); flush(); }
    else if ("modeTo" in d) { st.mode = d.modeTo; st.fin = false; render(); }
    else if ("goto" in d) { if (panel?.index) close(sheet); goTo(d.goto); }
    else if ("prev" in d) { const l = aisles().filter((a) => (st.mode === "tienda" ? a.buy.length : a.cards.length)); goTo(l[Math.max(0, l.findIndex((a) => a.name === st.aisle) - 1)].name); }
    else if ("next" in d) { if (d.next) goTo(d.next); else if (st.mode === "tienda") { st.fin = true; render(); } else { st.mode = "tienda"; goTo(aisles()[0].name); } }
    else if ("product" in d) openProduct(d.product);
    else if ("show" in d) { const c = cardOf(d.show); close(search); if (c) { st.mode = "lista"; goTo(c.closest(".cp-aisle").dataset.aisle); openProduct(d.show); } }
    else if ("days" in d) open({ url: "/compra/dias" });
    else if ("index" in d) { if (!wide.matches) open({ index: true }); }
    else if ("search" in d) openSearch(d.search);
    else if ("close" in d) close(b.closest("dialog"));
  });
  addEventListener("keydown", (e) => { if (e.key === "Escape" && sheet.open && !search.open) close(sheet); });

  // ---------- Al volver una lista nueva del servidor ----------
  let scroll = 0;
  const applyPending = () => Object.entries(pending).forEach(([k, on]) => { const c = cardOf(k); if (c) mark(c, on); });
  document.addEventListener("htmx:beforeSwap", (e) => { if (e.detail.target.id === "compra") scroll = $("#cp-scroll")?.scrollTop ?? 0; });
  document.addEventListener("htmx:afterSwap", (e) => {
    if (e.detail.target.id !== "compra") return;
    const d = e.detail.requestConfig?.elt?.dataset ?? {}, aisle = st.aisle;
    if (!$(".cp-work", root())) { Object.assign(st, { mode: "lista", aisle: null, fin: false }); save("compra-vista", st); pending = {}; save("compra-pendiente", pending); }
    applyPending();
    if (d.follow) { const c = cardOf(d.follow); if (c) st.aisle = c.closest(".cp-aisle").dataset.aisle; }
    render();
    const box = $("#cp-scroll"); if (box && st.aisle === aisle) box.scrollTop = scroll;
    if (d.then === "product") { close(search); openProduct(d.follow, sheet.open); }
    else if (d.then === "close") close(sheet);
    else if (sheet.open && panel?.url) { if (panel.key && !cardOf(panel.key)) close(sheet); else open(panel, true); }
    if (search.open && $("#cp-q").value) htmx.trigger("#cp-q", "refresh");
    status("");
  });
  ["htmx:responseError", "htmx:sendError"].forEach((n) => document.addEventListener(n, () => status("No se pudo guardar el cambio. Comprueba la conexión y repite.")));

  applyPending(); render(); flush();
})();
