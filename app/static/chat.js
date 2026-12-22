/* Chat con Nutri: envío con foto, respuesta en directo y recuperación si se corta la conexión. */
(() => {
  const log = document.getElementById("chat-log");
  const form = document.getElementById("composer");
  const input = document.getElementById("texto");
  const send = document.getElementById("send");
  const fileInput = document.getElementById("foto");
  const preview = document.getElementById("photo-preview");
  let photo = null;

  // Reduce la foto en el móvil antes de subirla (lado largo 1568 px, JPEG): sube rápido y Claude la lee igual.
  const shrink = (file) => new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      const scale = Math.min(1, 1568 / Math.max(img.width, img.height));
      const canvas = document.createElement("canvas");
      canvas.width = Math.round(img.width * scale); canvas.height = Math.round(img.height * scale);
      canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
      canvas.toBlob((b) => b ? resolve(b) : reject(new Error("foto")), "image/jpeg", 0.85);
      URL.revokeObjectURL(img.src);
    };
    img.onerror = reject;
    img.src = URL.createObjectURL(file);
  });
  const clearPhoto = () => { photo = null; fileInput.value = ""; preview.hidden = true; };
  fileInput.addEventListener("change", async () => {
    const file = fileInput.files[0];
    if (!file) return;
    try { photo = await shrink(file); } catch { photo = file; }
    preview.querySelector("img").src = URL.createObjectURL(photo);
    preview.hidden = false; input.focus();
  });
  document.getElementById("photo-remove").addEventListener("click", clearPhoto);
  const scroll = () => scrollTo({ top: document.body.scrollHeight, behavior: "instant" });
  const escape = (t) => t.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c]);
  if (log.querySelector(".msg")) scroll();

  input.addEventListener("input", () => { input.style.height = "auto"; input.style.height = input.scrollHeight + "px"; });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); }
  });
  document.querySelectorAll("#suggestions button").forEach((b) =>
    b.addEventListener("click", () => { input.value = b.textContent; form.requestSubmit(); }));

  // Si se corta la conexión (5G, pantalla bloqueada), Nutri sigue en el servidor: esperamos su respuesta.
  const recover = async (pending, md) => {
    md.classList.add("typing");
    md.textContent = "Se cortó la conexión; Nutri sigue con tu mensaje…";
    for (let i = 0; i < 100; i++) {
      await new Promise((r) => setTimeout(r, 3000));
      try {
        const last = await (await fetch(`/chat/${log.dataset.session}/ultimo`)).json();
        if (last.role === "assistant") { pending.outerHTML = last.html; htmx.process(log); scroll(); return; }
      } catch {}
    }
    md.classList.remove("typing");
    md.textContent = "No llegó la respuesta. Recarga la página en un rato.";
  };

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text && !photo) return;
    const sending = photo;
    const shown = text || "¿Qué hay en esta foto? Calcula lo que me he comido.";
    document.getElementById("suggestions")?.remove();
    const thumb = sending ? `<img class="photo" src="${URL.createObjectURL(sending)}" alt="Foto de la comida">` : "";
    log.insertAdjacentHTML("beforeend", `<div class="msg user"><div class="bubble">${thumb}${escape(shown)}</div></div>`);
    clearPhoto();
    log.insertAdjacentHTML("beforeend",
      `<div class="msg assistant" id="pending"><p class="tools"></p><div class="bubble md typing"></div></div>`);
    const pending = document.getElementById("pending");
    const tools = pending.querySelector(".tools");
    const md = pending.querySelector(".md");
    input.value = ""; input.style.height = "auto"; send.disabled = true; scroll();

    let streamed = "";
    try {
      const response = await fetch(`/chat/${log.dataset.session}/mensajes`, { method: "POST", body: (() => { const f = new FormData(); f.append("texto", text); if (sending) f.append("foto", sending, "foto.jpg"); return f; })() });
      if (!response.ok) throw new Error(await response.text());
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
      let buffer = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += value;
        const parts = buffer.split("\n\n");
        buffer = parts.pop();
        for (const part of parts) {
          if (!part.startsWith("data: ")) continue;
          const event = JSON.parse(part.slice(6));
          if (event.type === "delta") { streamed += event.text; md.textContent = streamed; }
          else if (event.type === "tool") { tools.insertAdjacentHTML("beforeend", `${tools.textContent ? " · " : ""}${escape(event.label)}`); }
          else if (event.type === "done") {
            pending.outerHTML = event.html;
            htmx.process(log);
          }
          scroll();
        }
      }
    } catch (error) {
      if (document.getElementById("pending")) await recover(pending, md);
    } finally {
      send.disabled = false; input.focus(); scroll();
    }
  });
})();
