"use strict";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const safeUrl = (u) => (/^https?:\/\//i.test(u || "") ? esc(u) : "#");

const STATUS_LABEL = {
  novo: "Novo", na_fila: "Na fila", oi_enviado: "Oi enviado", retorno_enviado: "Retorno enviado", respondeu: "Respondeu",
  previa_enviada: "Prévia enviada", call: "Call marcada", fechado: "Fechado", sem_resposta: "Sem resposta", descartado: "Descartado",
};
const SITE_LABEL = { none: ["sem site", "good"], social: ["só rede social", "good"], dead: ["site fora do ar", "good"],
  weak: ["site fraco no celular", "good"], unknown: ["site a conferir", ""], alive: ["já tem site", "bad"] };
const TIER_COLOR = { A: "#e0262f", B: "#ef7d1a", C: "#8a8f98", D: "#c4c0ba" };

const state = { hunt: "", tiers: new Set(["A", "B"]), status: "", q: "", meta: null, poll: null, tab: "leads", map: null, mapLayer: null };

async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `erro ${r.status}`);
  return data;
}
const patch = (id, body) => api(`/api/leads/${id}`, { method: "PATCH", body: JSON.stringify(body) });

function toast(msg) {
  const t = document.createElement("div");
  t.className = "toast"; t.textContent = msg; document.body.appendChild(t);
  setTimeout(() => t.remove(), 2200);
}

function undoToast(msg, undo) {
  const t = document.createElement("div");
  t.className = "toast"; t.innerHTML = `${esc(msg)} <button class="btn small" style="margin-left:8px">Desfazer</button>`;
  document.body.appendChild(t);
  const timer = setTimeout(() => t.remove(), 8000);
  t.querySelector("button").onclick = async () => { clearTimeout(timer); t.remove(); await undo(); toast("Desfeito"); };
}

async function copy(text) {
  try { await navigator.clipboard.writeText(text); toast("Copiado"); } catch { toast("Não consegui copiar"); }
}

/* ---------- meta and hunts ---------- */
async function loadMeta() {
  state.meta = await api("/api/meta");
  $("#typeBox").innerHTML = state.meta.types.map((t, i) =>
    `<label class="type"><input type="checkbox" name="types" value="${esc(t.key)}" ${i === 0 ? "checked" : ""}> ${esc(t.label)}</label>`).join("");
  $("#sourceSelect").innerHTML = state.meta.sources.map((x) =>
    `<option value="${esc(x.key)}" ${x.ready ? "" : "disabled"}>${esc(x.label)}</option>`).join("");
  const o = state.meta.sources.find((x) => x.key === "overture");
  $("#sourceHint").textContent = (o.ready ? `Overture: ${o.places.toLocaleString("pt-BR")} negócios já neste computador. Cidade nova baixa sozinha na primeira caçada.`
    : "Overture desligado: falta instalar (veja o README).");
  $("#statusFilter").innerHTML = `<option value="">Todas as situações</option>` +
    state.meta.statuses.map((s) => `<option value="${s}">${esc(STATUS_LABEL[s] || s)}</option>`).join("");
  $("#attribution").textContent = state.meta.attribution + " · Uso interno da OCTA. Nenhuma mensagem sai daqui sozinha.";
  $("#demoBanner").hidden = !state.meta.demo;
  renderStats(state.meta.stats);
}

async function refreshStats() { renderStats((await api("/api/meta")).stats); }

function renderStats(s) {
  const t = s.tier || {}, st = s.status || {};
  const total = Object.values(t).reduce((a, b) => a + b, 0);
  const replied = (st.respondeu || 0) + (st.previa_enviada || 0) + (st.call || 0) + (st.fechado || 0);
  $("#stats").innerHTML = [
    ["Leads", total], ["A", t.A || 0], ["B", t.B || 0],
    ["Contatados", (st.oi_enviado || 0) + (st.retorno_enviado || 0) + (st.sem_resposta || 0) + replied],
    ["Responderam", replied], ["Fechados", st.fechado || 0],
  ].map(([k, v]) => `<span class="stat">${esc(k)} <b>${v}</b></span>`).join("");
}

async function loadHunts() {
  const hunts = await api("/api/hunts");
  const typeLabel = Object.fromEntries((state.meta?.types || []).map((t) => [t.key, t.label]));
  $("#huntList").innerHTML = hunts.map((h) => {
    const pill = h.status === "running" ? `<span class="pill run">caçando…</span>`
      : h.status === "queued" ? `<span class="pill run">na fila</span>`
      : h.status === "error" ? `<span class="pill err" title="${esc(h.error)}">erro</span>`
      : `<span class="pill">${h.total} · A ${h.tier_a || 0} · B ${h.tier_b || 0}</span>`;
    return `<button class="hunt-item ${String(h.id) === state.hunt ? "active" : ""}" data-hunt="${h.id}">
      <span>${esc(typeLabel[h.btype] || h.btype)}<small>${esc(h.neighborhood ? h.neighborhood + ", " : "")}${esc(h.city)}</small></span>${pill}</button>`;
  }).join("") || `<p class="hint">Nenhuma caçada ainda.</p>`;
  $("#allHunts").classList.toggle("active", state.hunt === "");
  state.hunts = hunts;
  const active = hunts.some((h) => h.status === "running" || h.status === "queued");
  clearTimeout(state.poll);
  if (active) state.poll = setTimeout(async () => { await loadHunts(); await loadLeads(); }, 3000);
  return hunts;
}

/* ---------- leads ---------- */
function leadParams() {
  const p = new URLSearchParams();
  if (state.hunt) p.set("hunt", state.hunt);
  if (state.tiers.size) p.set("tier", [...state.tiers].join(","));
  if (state.status) p.set("status", state.status);
  if (state.q) p.set("q", state.q);
  return p;
}

async function loadLeads() {
  const leads = await api("/api/leads?" + leadParams());
  $("#exportBtn").href = "/api/export.csv" + (state.hunt ? "?hunt=" + state.hunt : "");
  $("#leadCount").textContent = `${leads.length} lead${leads.length === 1 ? "" : "s"}`;
  const current = (state.hunts || []).find((h) => String(h.id) === state.hunt);
  const busy = current && (current.status === "running" || current.status === "queued");
  const ahead = (state.hunts || []).filter((h) => (h.status === "running" || h.status === "queued") && h.id < (current?.id || 0)).length;
  const empty = busy
    ? `<div class="empty working"><span class="spin" aria-hidden="true"></span><b>${current.status === "running" ? "Caçando agora…" : "Na fila…"}</b>
        <br>Cada caçada leva cerca de um minuto${ahead ? `, e há ${ahead} na frente desta` : ""}. A lista aparece aqui sozinha, não precisa clicar de novo.</div>`
    : current && current.status === "error"
      ? `<div class="empty">A caçada falhou: ${esc(current.error || "a fonte não respondeu")}. Tente de novo em um minuto.</div>`
      : `<div class="empty">Nada aqui com esses filtros. Faça uma caçada ou ligue as notas C e D.</div>`;
  $("#leadList").innerHTML = leads.slice(0, 400).map(leadRow).join("") || empty;
  if (leads.length > 400) $("#leadList").insertAdjacentHTML("beforeend", `<p class="hint">Mostrando os 400 melhores de ${leads.length}. Use os filtros ou a busca para ver o resto.</p>`);
  refreshStats();
  return leads;
}

function leadRow(l) {
  const [siteTxt, siteCls] = SITE_LABEL[l.site_state] || ["", ""];
  return `<div class="lead" data-id="${l.id}" tabindex="0">
    <div class="tier ${esc(l.tier)}">${esc(l.tier)}</div>
    <div><h3>${esc(l.name)}</h3>
      <div class="meta">
        ${l.neighborhood ? `<span>${esc(l.neighborhood)}</span>` : ""}
        ${l.phone_pretty ? `<span>${l.mobile ? "📱" : "☎"} ${esc(l.phone_pretty)}</span>` : ""}
        ${l.instagram ? `<span>${esc(l.instagram)}</span>` : ""}
        ${siteTxt ? `<span class="tag ${siteCls}">${esc(siteTxt)}</span>` : ""}
      </div></div>
    <div class="right"><div class="score">${l.score}</div><div class="status">${esc(STATUS_LABEL[l.status] || l.status)}</div></div>
  </div>`;
}

/* ---------- enrichment ---------- */
async function pollEnrich() {
  const s = await api("/api/enrich");
  if (s.running) {
    $("#enrichMsg").textContent = `· lendo páginas: ${s.done} de ${s.total}, ${s.found} com contato novo`;
    setTimeout(pollEnrich, 1500);
  } else if (s.total) {
    $("#enrichMsg").textContent = `· páginas lidas: ${s.total}; ${s.found} leads ganharam contato novo`;
    $("#enrichBtn").disabled = false;
    loadLeads();
  }
}

/* ---------- lead drawer ---------- */
async function openLead(id) {
  const l = await api(`/api/leads/${id}`);
  const [siteTxt] = SITE_LABEL[l.site_state] || [""];
  const wa = (url, label) => url ? `<a class="btn wa small" href="${safeUrl(url)}" target="_blank" rel="noopener">${label}</a>` : "";
  $("#drawerBody").innerHTML = `
    <div class="row"><div class="tier ${esc(l.tier)}">${esc(l.tier)}</div><span class="score"><b>${l.score}</b> pontos</span></div>
    <h2 class="title" id="dTitle">${esc(l.name)}</h2>
    <p class="hint">${esc([l.street, l.neighborhood, l.city].filter(Boolean).join(" · "))}</p>

    <section><h2>Situação</h2>
      <div class="row">${state.meta.statuses.map((s) =>
        `<button class="btn small ${s === l.status ? "primary" : ""}" data-status="${s}" style="width:auto">${esc(STATUS_LABEL[s])}</button>`).join("")}</div>
    </section>

    <section><h2>Passo 1 · o "oi"</h2>
      <div class="msg">${esc(l.greeting)}</div>
      <div class="row" style="margin-top:8px">
        ${wa(l.wa_greeting, "Abrir no WhatsApp") || `<span class="hint">${state.meta.demo ? "WhatsApp desligado na demonstração." : "Sem celular: mande pelo direct do Instagram."}</span>`}
        <button class="btn small" data-copy="greeting">Copiar</button>
      </div>
    </section>

    <section><h2>Passo 2 · depois que responderem</h2>
      <div class="msg">${esc(l.step2)}</div>
      <div class="row" style="margin-top:8px">${wa(l.wa_step2, "Abrir no WhatsApp")}<button class="btn small" data-copy="step2">Copiar</button></div>
    </section>

    <section><h2>Passo 3 · disseram sim</h2>
      <p class="hint">Copie o pedido e cole na conversa do OCTA: é o que o gerador precisa para montar a prévia deste negócio.</p>
      <div class="row"><button class="btn small" data-copy="brief">Copiar pedido de prévia</button></div>
    </section>

    <section><h2>Retorno único · se não responderem em 3 dias</h2>
      <div class="msg">${esc(l.followup)}</div>
      <div class="row" style="margin-top:8px">${wa(l.wa_followup, "Abrir no WhatsApp")}<button class="btn small" data-copy="followup">Copiar</button></div>
    </section>

    ${l.audit ? `<section><h2>O que eu vi no site · nota ${l.audit.grade} de 100</h2>
      ${l.audit.findings.length ? `<ul class="reasons">${l.audit.findings.map((f) => `<li>O site ${esc(f)}</li>`).join("")}</ul>`
        : `<p class="hint">Nada de errado nos cinco pontos que eu confiro.</p>`}</section>` : ""}

    <section><h2>Por que essa nota</h2><ul class="reasons">${l.reasons.map((r) => `<li>${esc(r)}</li>`).join("")}</ul></section>

    <section><h2>Conferir</h2>
      <div class="row">
        ${l.instagram_url ? `<a class="btn small" href="${safeUrl(l.instagram_url)}" target="_blank" rel="noopener">Instagram</a>` : ""}
        <a class="btn small" href="${safeUrl(l.maps_url)}" target="_blank" rel="noopener">Google Maps</a>
        <a class="btn small" href="${safeUrl(l.search_url)}" target="_blank" rel="noopener">Buscar o Instagram</a>
        ${l.website ? `<a class="btn small" href="${safeUrl(/^https?:/i.test(l.website) ? l.website : "http://" + l.website)}" target="_blank" rel="noopener">Site (${esc(siteTxt)})</a>
          <button class="btn small" id="checkSite">Conferir site</button>
          <button class="btn small" id="enrichOne">Ler a página</button>` : ""}
        ${l.osm_url ? `<a class="btn small" href="${safeUrl(l.osm_url)}" target="_blank" rel="noopener">OpenStreetMap</a>` : ""}
      </div>
    </section>

    <section><h2>Parar de contatar</h2>
      <p class="hint">Se a pessoa pedir para não receber mais mensagem, o número fica bloqueado para sempre, em todas as caçadas.</p>
      <div class="row"><button class="btn small" id="suppressBtn">Pediu para não ser contatado</button></div>
    </section>

    <section><h2>Dados</h2>
      <form id="editForm">
        <div class="grid2">
          <label>Nome curto (usado no "oi")<input name="short_name" value="${esc(l.short_name)}"></label>
          <label>Artigo<select name="article"><option value="do" ${l.article === "do" ? "selected" : ""}>do</option><option value="da" ${l.article === "da" ? "selected" : ""}>da</option></select></label>
          <label>Celular<input name="mobile" value="${esc(l.mobile)}" placeholder="11 9XXXX-XXXX"></label>
          <label>Instagram<input name="instagram" value="${esc(l.instagram)}" placeholder="@perfil"></label>
        </div>
        <label>Site<input name="website" value="${esc(l.website)}"></label>
        <label>E-mail<input name="email" value="${esc(l.email)}"></label>
        <label>Anotações<textarea name="notes" rows="3">${esc(l.notes)}</textarea></label>
        <button class="btn primary" type="submit">Salvar</button>
      </form>
    </section>

    ${l.events.length ? `<section><h2>Histórico</h2><ul class="events">${l.events.map((e) => `<li>${esc(e.at.replace("T", " "))} · ${esc(e.what)}</li>`).join("")}</ul></section>` : ""}
  `;
  $("#drawer").hidden = false;
  const texts = { greeting: l.greeting, step2: l.step2, followup: l.followup, brief: l.brief };
  $$("[data-copy]", $("#drawerBody")).forEach((b) => b.onclick = () => copy(texts[b.dataset.copy]));
  $$("[data-status]", $("#drawerBody")).forEach((b) => b.onclick = async () => {
    const body = { status: b.dataset.status };
    if (b.dataset.status === "fechado") {
      const v = prompt("Valor da venda, em reais (só o número):", l.deal_value || "");
      if (v === null) return;
      body.deal_value = parseFloat(String(v).replace(/\./g, "").replace(",", ".")) || 0;
    }
    await patch(id, body);
    toast(STATUS_LABEL[b.dataset.status]); await openLead(id); refreshTab();
  });
  $("#suppressBtn").onclick = async () => {
    try { await api(`/api/leads/${id}/suppress`, { method: "POST" }); toast("Número bloqueado"); await openLead(id); refreshTab(); }
    catch (err) { toast(err.message); }
  };
  const cs = $("#checkSite");
  if (cs) cs.onclick = async () => { cs.disabled = true; cs.textContent = "Conferindo…";
    await api(`/api/leads/${id}/check-site`, { method: "POST" }); await openLead(id); refreshTab(); };
  const en = $("#enrichOne");
  if (en) en.onclick = async () => { en.disabled = true; en.textContent = "Lendo…";
    const r = await api(`/api/leads/${id}/enrich`, { method: "POST" });
    toast(r.enriched.length ? "Achei: " + r.enriched.join(", ") : "A página não trouxe contato novo");
    await openLead(id); refreshTab(); };
  $("#editForm").onsubmit = async (e) => {
    e.preventDefault();
    try { await patch(id, Object.fromEntries(new FormData(e.target))); toast("Salvo"); await openLead(id); refreshTab(); }
    catch (err) { toast(err.message); }
  };
}

function closeDrawer() { $("#drawer").hidden = true; }

/* ---------- plan ---------- */
async function loadPlan() {
  loadAgenda();
  const p = new URLSearchParams({ start: $("#planStart").value, end: $("#planEnd").value, per_hour: $("#planPer").value });
  if (state.hunt) p.set("hunt", state.hunt);
  const plan = await api("/api/plan?" + p);
  if (!plan.count) { $("#planOut").innerHTML = `<div class="empty">Nenhum lead pronto. Faça uma caçada primeiro.</div>`; return; }
  $("#planOut").innerHTML = `<p class="count">${plan.count} leads em ${plan.batches.length} levas</p>` + plan.batches.map((b) => `
    <div class="batch"><h3><span class="hour">${esc(b.label)}</span> ${b.leads.length} contato${b.leads.length === 1 ? "" : "s"}</h3>
      ${b.leads.map((l) => `<div class="plan-card">
        <div class="head"><div class="tier ${esc(l.tier)}">${esc(l.tier)}</div>
          <div><b>${esc(l.name)}</b><div class="hint">${esc([l.neighborhood, l.phone || l.instagram, l.channel].filter(Boolean).join(" · "))}</div></div></div>
        <div class="msg">${esc(l.greeting)}</div>
        <div class="row">
          ${l.wa_greeting ? `<a class="btn wa small" href="${safeUrl(l.wa_greeting)}" target="_blank" rel="noopener">Abrir no WhatsApp</a>` : ""}
          <button class="btn small" data-copy-text="${esc(l.greeting)}">Copiar "oi"</button>
          <button class="btn small" data-sent="${l.id}" data-variant="${l.variant}">Marquei: oi enviado</button>
          <button class="btn small" data-open="${l.id}">Detalhes</button>
        </div></div>`).join("")}
    </div>`).join("");
  $$("[data-copy-text]").forEach((b) => b.onclick = () => copy(b.dataset.copyText));
  $$("[data-open]").forEach((b) => b.onclick = () => openLead(b.dataset.open));
  $$("[data-sent]").forEach((b) => b.onclick = async () => {
    await patch(b.dataset.sent, { status: "oi_enviado", variant: b.dataset.variant });
    b.textContent = "✓ enviado"; b.disabled = true; refreshStats(); loadBackBadge();
  });
}

/* ---------- the schedule: a day of contacts reserved in advance ---------- */
const todayStr = () => new Date().toLocaleDateString("en-CA");

function planCards(batches, withSent = true) {
  return batches.map((b) => `
    <div class="batch"><h3><span class="hour">${esc(b.label)}</span> ${b.leads.length} contato${b.leads.length === 1 ? "" : "s"}</h3>
      ${b.leads.map((l) => `<div class="plan-card ${l.status !== "na_fila" && l.status !== "novo" ? "done" : ""}">
        <div class="head"><div class="tier ${esc(l.tier)}">${esc(l.tier)}</div>
          <div><b>${esc(l.name)}</b><div class="hint">${esc([l.neighborhood, l.city, l.phone || l.instagram, l.channel].filter(Boolean).join(" · "))}</div></div></div>
        <div class="msg">${esc(l.greeting)}</div>
        <div class="row">
          ${l.wa_greeting ? `<a class="btn wa small" href="${safeUrl(l.wa_greeting)}" target="_blank" rel="noopener">Abrir no WhatsApp</a>` : ""}
          <button class="btn small" data-copy-text="${esc(l.greeting)}">Copiar "oi"</button>
          ${withSent ? `<button class="btn small" data-sent="${l.id}" data-variant="${l.variant}" ${l.status !== "na_fila" && l.status !== "novo" ? "disabled" : ""}>
            ${l.status !== "na_fila" && l.status !== "novo" ? "✓ " + esc(STATUS_LABEL[l.status] || l.status) : "Marquei: oi enviado"}</button>` : ""}
          <button class="btn small" data-open="${l.id}">Detalhes</button>
        </div></div>`).join("")}
    </div>`).join("");
}

function wirePlanButtons(root) {
  $$("[data-copy-text]", root).forEach((b) => b.onclick = () => copy(b.dataset.copyText));
  $$("[data-open]", root).forEach((b) => b.onclick = () => openLead(b.dataset.open));
  $$("[data-sent]", root).forEach((b) => b.onclick = async () => {
    await patch(b.dataset.sent, { status: "oi_enviado", variant: b.dataset.variant });
    b.textContent = "✓ enviado"; b.disabled = true; refreshStats(); loadBackBadge();
  });
}

async function loadAgenda(day) {
  day = day || $("#agendaDay").value || todayStr();
  $("#agendaDay").value = day;
  const d = await api("/api/schedule?day=" + day);
  $("#agendaDays").innerHTML = d.days.map((x) => `<button type="button" class="chip-day ${x.day === day ? "on" : ""}" data-day="${x.day}">
    ${esc(new Date(x.day + "T12:00").toLocaleDateString("pt-BR", { weekday: "short", day: "2-digit", month: "2-digit" }))} · ${x.sent || 0}/${x.n}</button>`).join("");
  $$("#agendaDays [data-day]").forEach((b) => b.onclick = () => loadAgenda(b.dataset.day));
  $("#agendaOut").innerHTML = d.count
    ? `<p class="count">${d.count} leads agendados para ${esc(new Date(day + "T12:00").toLocaleDateString("pt-BR"))} · ${d.done} já feitos</p>` + planCards(d.batches)
    : `<div class="empty">Nada agendado para este dia.</div>`;
  wirePlanButtons($("#agendaOut"));
  return d;
}

async function submitAgenda(e) {
  e.preventDefault();
  const f = new FormData(e.target);
  const body = { city: f.get("city"), day: f.get("day"), start: +f.get("start"), end: +f.get("end"), per_hour: +f.get("per_hour"),
                 types: $$("#typeBox input:checked").map((c) => c.value) };
  $("#agendaMsg").textContent = "Montando…";
  try {
    const r = await api("/api/schedule", { method: "POST", body: JSON.stringify(body) });
    if (r.status === "hunting") {
      $("#agendaMsg").textContent = r.text;
      await loadHunts();
      const wait = setInterval(async () => {
        const hs = await Promise.all(r.hunts.map((id) => api("/api/hunts/" + id)));
        if (hs.every((h) => h.status === "done" || h.status === "error")) { clearInterval(wait); submitAgenda(e); }
      }, 4000);
      return;
    }
    $("#agendaMsg").textContent = `${r.added} leads reservados em ${r.city}.` + (r.short ? ` Faltaram ${r.short} para encher o dia: marque mais tipos ou outra cidade.` : "");
    await loadAgenda(body.day); refreshStats();
  } catch (err) { $("#agendaMsg").textContent = err.message; }
}

/* ---------- operation: one lead at a time ---------- */
const ops = { queue: [], i: 0, today: { sent_today: 0, last_sent_at: "" }, per: 3 };

async function loadOps() {
  ops.per = Math.max(1, +$("#planPer").value || 3);
  const agenda = await api("/api/schedule?day=" + todayStr());
  const pending = agenda.batches.flatMap((b) => b.leads).filter((l) => l.status === "na_fila" || l.status === "novo");
  if (agenda.count) {
    ops.queue = pending; ops.source = `agenda de hoje (${agenda.done} de ${agenda.count} feitos)`;
  } else {
    const p = new URLSearchParams({ start: $("#planStart").value, end: $("#planEnd").value, per_hour: ops.per });
    if (state.hunt) p.set("hunt", state.hunt);
    const plan = await api("/api/plan?" + p);
    ops.queue = plan.batches.flatMap((b) => b.leads); ops.source = "plano rápido (nada agendado para hoje)";
  }
  ops.i = 0;
  ops.today = await api("/api/today");
  renderOps();
}

function nextSendText() {
  if (!ops.today.last_sent_at) return "liberado agora";
  const next = new Date(new Date(ops.today.last_sent_at).getTime() + (60 / ops.per) * 60000);
  return next <= new Date() ? "liberado agora" : "às " + next.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
}

function renderOps() {
  const l = ops.queue[ops.i], total = ops.queue.length;
  const head = `<div class="ops-top"><span>Enviados hoje <b>${ops.today.sent_today}</b></span><span>Fila <b>${Math.min(ops.i + 1, total)} de ${total}</b></span>
    <span>Fonte <b>${esc(ops.source || "")}</b></span><span>Próximo envio <b>${esc(nextSendText())}</b></span></div>
    <div class="ops-bar"><i style="width:${total ? Math.round((100 * ops.i) / total) : 0}%"></i></div>`;
  if (!l) { $("#opsOut").innerHTML = head + `<div class="empty">${total ? "Fila do dia concluída." : "Nenhum lead pronto. Faça uma caçada primeiro."}</div>`; return; }
  $("#opsOut").innerHTML = head + `<div class="ops-card">
      <div class="head"><div class="tier ${esc(l.tier)}">${esc(l.tier)}</div>
        <div><h3>${esc(l.name)}</h3><div class="hint">${esc([l.neighborhood, l.phone || l.instagram, l.channel].filter(Boolean).join(" · "))}</div></div></div>
      <div class="msg big">${esc(l.greeting)}</div>
      <div class="row">
        ${l.wa_greeting ? `<a class="btn wa" id="opsWa" href="${safeUrl(l.wa_greeting)}" target="_blank" rel="noopener">Abrir no WhatsApp <kbd>W</kbd></a>` : ""}
        <button class="btn" id="opsCopy">Copiar <kbd>C</kbd></button>
        <button class="btn primary" id="opsSent" style="width:auto">Enviei, próximo <kbd>E</kbd></button>
        <button class="btn" id="opsSkip">Pular <kbd>P</kbd></button>
        <button class="btn" id="opsDrop">Descartar</button>
        <button class="btn" id="opsOpen">Detalhes</button>
      </div>
      <p class="hint">Depois que responderem: ${esc(l.step2)}</p>
    </div>
    <p class="hint">Um lead por vez. O programa não envia nada: o botão verde só abre a conversa com o texto escrito.</p>`;
  $("#opsCopy").onclick = () => copy(l.greeting);
  $("#opsOpen").onclick = () => openLead(l.id);
  $("#opsSkip").onclick = () => { ops.i++; renderOps(); };
  $("#opsSent").onclick = async () => {
    try { await patch(l.id, { status: "oi_enviado", variant: l.variant }); } catch (err) { return toast(err.message); }
    ops.today = await api("/api/today"); ops.i++; renderOps(); refreshStats(); loadBackBadge();
  };
  $("#opsDrop").onclick = async () => {
    const before = l.status;
    try { await patch(l.id, { status: "descartado" }); } catch (err) { return toast(err.message); }
    ops.i++; renderOps(); refreshStats();
    undoToast(`${l.name} descartado.`, async () => { await patch(l.id, { status: before }); ops.i--; renderOps(); refreshStats(); });
  };
}

function opsKey(e) {
  if (state.tab !== "ops" || !$("#drawer").hidden || e.ctrlKey || e.metaKey || e.altKey) return;
  if (/^(input|textarea|select)$/i.test(e.target.tagName)) return;
  // no shortcut for discarding: a key pressed by accident must not lose a client
  const id = { w: "opsWa", c: "opsCopy", e: "opsSent", p: "opsSkip" }[e.key.toLowerCase()];
  const el = id && $("#" + id);
  if (el) { e.preventDefault(); el.click(); }
}

/* ---------- follow-ups ---------- */
async function loadBackBadge() {
  const f = await api("/api/followups");
  const n = f.due.length + f.give_up.length;
  $("#backBadge").hidden = !n; $("#backBadge").textContent = n;
  return f;
}

async function loadBack() {
  const f = await loadBackBadge();
  const card = (l, kind) => `<div class="plan-card">
    <div class="head"><div class="tier ${esc(l.tier)}">${esc(l.tier)}</div>
      <div><b>${esc(l.name)}</b><div class="hint">${esc(kind === "due" ? "oi enviado em " + (l.contacted_at || "").slice(0, 10) : "retorno enviado em " + (l.followup_at || "").slice(0, 10))}</div></div></div>
    ${kind === "due" ? `<div class="msg">${esc(l.followup)}</div>` : ""}
    <div class="row">
      ${kind === "due" && l.wa_followup ? `<a class="btn wa small" href="${safeUrl(l.wa_followup)}" target="_blank" rel="noopener">Abrir no WhatsApp</a>` : ""}
      ${kind === "due" ? `<button class="btn small" data-copy-text="${esc(l.followup)}">Copiar</button>
        <button class="btn small" data-set="${l.id}" data-to="retorno_enviado">Marquei: retorno enviado</button>` : `<button class="btn small" data-set="${l.id}" data-to="sem_resposta">Encerrar: sem resposta</button>`}
      <button class="btn small" data-set="${l.id}" data-to="respondeu">Respondeu</button>
      <button class="btn small" data-open="${l.id}">Detalhes</button>
    </div></div>`;
  $("#backOut").innerHTML =
    `<div class="batch"><h3><span class="hour">Retornar hoje</span> ${f.due.length}</h3>${f.due.map((l) => card(l, "due")).join("") || `<div class="empty">Nenhum retorno vencido.</div>`}</div>
     <div class="batch"><h3><span class="hour">Encerrar</span> ${f.give_up.length}</h3>${f.give_up.map((l) => card(l, "give")).join("") || `<div class="empty">Ninguém para encerrar.</div>`}</div>
     <p class="hint">${f.waiting} conversa${f.waiting === 1 ? "" : "s"} ainda dentro do prazo, aguardando resposta.</p>`;
  $$("#backOut [data-copy-text]").forEach((b) => b.onclick = () => copy(b.dataset.copyText));
  $$("#backOut [data-open]").forEach((b) => b.onclick = () => openLead(b.dataset.open));
  $$("#backOut [data-set]").forEach((b) => b.onclick = async () => { await patch(b.dataset.set, { status: b.dataset.to }); toast(STATUS_LABEL[b.dataset.to]); loadBack(); refreshStats(); });
}

/* ---------- results panel ---------- */
async function loadDash() {
  const d = await api("/api/dashboard");
  const camps = await api("/api/campaigns");
  const f = d.funnel;
  const pct = (a, b) => (b ? Math.round((100 * a) / b) + "%" : "–");
  const table = (title, rows, label, note = "") => `<div class="card"><h2>${esc(title)}</h2>${note ? `<p class="hint">${esc(note)}</p>` : ""}
    ${rows.length ? `<table class="t"><thead><tr><th>${esc(label)}</th><th>Enviados</th><th>Responderam</th><th>Taxa</th></tr></thead><tbody>
      ${rows.map((r) => `<tr><td>${esc(r.text || r.label || r.key)}</td><td>${r.sent}</td><td>${r.replied}</td>
        <td><span class="bar"><i style="width:${Math.min(100, r.rate)}%"></i></span> ${r.rate}%</td></tr>`).join("")}</tbody></table>`
      : `<p class="hint">Sem dados ainda. Aparece depois dos primeiros "oi enviado".</p>`}</div>`;
  const brl = (v) => v.toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
  $("#dashOut").innerHTML = `
    <div class="money">
      <div class="step big"><b>${brl(d.money.per_hour)}</b><span>por hora de operação do Don</span>
        <small>${brl(d.money.revenue)} em vendas · ${d.money.hours} hora${d.money.hours === 1 ? "" : "s"} de operação (estimativa: horas com envio ou resposta)</small></div>
      <div class="step ${d.waiting.length ? "alert" : ""}"><b>${d.waiting.length}</b><span>interessados esperando você há mais de 24 horas</span>
        <small>${d.waiting.slice(0, 3).map((w) => esc(w.name)).join(" · ")}</small></div>
    </div>
    <div class="funnel">
      ${[["Oi enviado", f.sent, ""], ["Responderam", f.replied, pct(f.replied, f.sent)], ["Prévia enviada", f.preview, pct(f.preview, f.replied)],
         ["Call", f.call, pct(f.call, f.preview)], ["Fechados", f.closed, pct(f.closed, f.sent)]]
        .map(([k, v, p]) => `<div class="step"><b>${v}</b><span>${esc(k)}</span><small>${esc(p)}</small></div>`).join("")}
    </div>
    <div class="card fronts"><h2>Frentes · um ramo numa cidade</h2>
      ${camps.length ? `<table class="t"><thead><tr><th></th><th>Frente</th><th>Leads</th><th>Nota A</th><th>Enviados</th><th>Responderam</th><th>Fechados</th></tr></thead><tbody>
        ${camps.map((c) => `<tr><td><span class="dot ${c.active ? "on" : ""}" title="${c.active ? "prospectando: houve envio nas últimas 48 horas" : "parada"}"></span></td>
          <td>${esc(c.label)} · ${esc(c.city)}</td><td>${c.total}</td><td>${c.a}</td><td>${c.sent}</td><td>${c.replied}</td><td>${c.closed}</td></tr>`).join("")}
        </tbody></table><p class="hint">A bolinha fica verde quando a frente teve envio nas últimas 48 horas.</p>`
        : `<p class="hint">Nenhuma frente ainda. Cada caçada cria uma.</p>`}
    </div>
    <div class="dash-grid">
      ${table("Qual \"oi\" funciona melhor", d.by_variant, "Variação", d.ab.text)}
      ${table("Por tipo de negócio", d.by_type, "Tipo")}
      ${table("Por nota", d.by_tier, "Nota")}
      ${table("Por dia", d.by_day, "Dia")}
      <div class="card"><h2>Bairros com mais leads A e B ainda não contatados</h2>
        ${d.hot.length ? `<table class="t"><thead><tr><th>Bairro</th><th>A + B</th><th>Só A</th></tr></thead><tbody>
          ${d.hot.map((h) => `<tr><td>${esc(h.neighborhood)}</td><td>${h.n}</td><td>${h.a}</td></tr>`).join("")}</tbody></table>` : `<p class="hint">Sem bairros identificados ainda.</p>`}
      </div>
    </div>`;
}

/* ---------- map ---------- */
function loadLeaflet() {
  if (window.L) return Promise.resolve();
  return new Promise((ok, fail) => {
    const css = document.createElement("link");
    css.rel = "stylesheet"; css.href = "https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css";
    document.head.appendChild(css);
    const js = document.createElement("script");
    js.src = "https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js";
    js.onload = ok; js.onerror = () => fail(new Error("sem internet para carregar o mapa"));
    document.head.appendChild(js);
  });
}

async function loadMap() {
  try { await loadLeaflet(); } catch (err) { $("#map").innerHTML = `<div class="empty">${esc(err.message)}</div>`; return; }
  const leads = (await api("/api/leads?" + leadParams())).filter((l) => l.lat && l.lon);
  if (!state.map) {
    state.map = L.map("map", { preferCanvas: true }).setView([-23.55, -46.63], 11);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "© OpenStreetMap" }).addTo(state.map);
    state.map.on("popupopen", (e) => { const b = e.popup.getElement().querySelector("[data-open]"); if (b) b.onclick = () => openLead(b.dataset.open); });
  }
  if (state.mapLayer) state.mapLayer.remove();
  state.mapLayer = L.layerGroup(leads.map((l) => L.circleMarker([l.lat, l.lon], {
    radius: l.tier === "A" ? 8 : 6, color: TIER_COLOR[l.tier] || "#888", weight: 1, fillOpacity: 0.75,
  }).bindPopup(`<b>${esc(l.name)}</b><br>Nota ${esc(l.tier)} · ${l.score} pontos<br>${esc(l.phone_pretty || l.instagram || "sem contato")}<br>
    <button class="btn small" data-open="${l.id}" style="margin-top:6px">Abrir lead</button>`))).addTo(state.map);
  setTimeout(() => {
    state.map.invalidateSize();
    if (leads.length) state.map.fitBounds(L.latLngBounds(leads.map((l) => [l.lat, l.lon])).pad(0.05));
  }, 50);
}

/* ---------- city autocomplete ---------- */
const plain = (t) => (t || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();

async function wireCities() {
  const input = $("#cityInput"), list = $("#cityList");
  let cities = [], shown = [], active = -1;
  try { cities = (await (await fetch("cidades.json")).json()).map((n) => [n, plain(n)]); } catch { return; }
  const close = () => { list.hidden = true; input.setAttribute("aria-expanded", "false"); active = -1; };
  const pick = (name) => { input.value = name; close(); };
  const render = () => {
    const q = plain(input.value);
    if (q.length < 2) return close();
    const starts = [], inside = [];
    for (const [name, p] of cities) {
      if (p.startsWith(q)) starts.push(name); else if (p.includes(q)) inside.push(name);
      if (starts.length >= 8) break;
    }
    shown = starts.concat(inside).slice(0, 8);
    if (!shown.length || (shown.length === 1 && plain(shown[0]) === q)) return close();
    list.innerHTML = shown.map((n, i) => {
      const [city, uf] = n.split(", ");
      return `<li role="option" data-i="${i}" aria-selected="${i === active}">${esc(city)} <small>${esc(uf)}</small></li>`;
    }).join("");
    list.hidden = false; input.setAttribute("aria-expanded", "true");
  };
  input.addEventListener("input", () => { active = -1; render(); });
  input.addEventListener("focus", render);
  input.addEventListener("keydown", (e) => {
    if (list.hidden) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      active = (active + (e.key === "ArrowDown" ? 1 : -1) + shown.length) % shown.length; render();
    } else if (e.key === "Enter" && active >= 0) { e.preventDefault(); pick(shown[active]); }
    else if (e.key === "Escape") { e.stopPropagation(); close(); }
  });
  list.addEventListener("mousedown", (e) => { const li = e.target.closest("li"); if (li) { e.preventDefault(); pick(shown[+li.dataset.i]); } });
  input.addEventListener("blur", () => setTimeout(close, 120));
}

/* ---------- wiring ---------- */
function refreshTab() {
  ({ leads: loadLeads, ops: loadOps, plan: loadPlan, back: loadBack, dash: loadDash, map: loadMap })[state.tab]();
  if (state.tab !== "leads") refreshStats();
}

function wire() {
  $("#huntForm").onsubmit = async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    const body = { city: f.get("city"), neighborhoods: String(f.get("neighborhoods") || "").split(","), types: f.getAll("types"),
                   source: f.get("source") || "osm",
                   check_sites: f.get("check_sites") === "on" };
    if (!body.types.length) { $("#huntMsg").textContent = "Marque ao menos um tipo de negócio."; return; }
    $("#huntBtn").disabled = true;
    try {
      const { ids } = await api("/api/sweeps", { method: "POST", body: JSON.stringify(body) });
      state.hunt = ids.length === 1 ? String(ids[0]) : "";
      $("#huntMsg").textContent = ids.length === 1 ? "Caçada iniciada: leva cerca de um minuto. A lista aparece sozinha." : `${ids.length} caçadas na fila. Rodam uma por vez, cerca de um minuto cada.`;
      await loadHunts(); await loadLeads();
    } catch (err) { $("#huntMsg").textContent = err.message; }
    finally { $("#huntBtn").disabled = false; }
  };
  document.addEventListener("click", (e) => {
    const h = e.target.closest(".hunt-item");
    if (h) { state.hunt = h.dataset.hunt; loadHunts(); refreshTab(); return; }
    const l = e.target.closest(".lead");
    if (l) return openLead(l.dataset.id);
    if (e.target.closest("[data-close]")) closeDrawer();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeDrawer();
    if (e.key === "Enter" && e.target.classList?.contains("lead")) openLead(e.target.dataset.id);
  });
  $$("#tierChips .chip").forEach((c) => c.onclick = () => {
    c.classList.toggle("on");
    c.classList.contains("on") ? state.tiers.add(c.dataset.tier) : state.tiers.delete(c.dataset.tier);
    loadLeads();
  });
  $("#statusFilter").onchange = (e) => { state.status = e.target.value; loadLeads(); };
  let t; $("#search").oninput = (e) => { clearTimeout(t); t = setTimeout(() => { state.q = e.target.value.trim(); loadLeads(); }, 250); };
  $$(".tab").forEach((b) => b.onclick = () => {
    state.tab = b.dataset.tab;
    document.body.classList.toggle("focus", state.tab === "ops");
    $$(".tab").forEach((x) => { x.classList.toggle("active", x === b); x.setAttribute("aria-selected", x === b); });
    $$(".tabpanel").forEach((p) => { p.hidden = p.id !== "tab-" + state.tab; });
    refreshTab();
  });
  $("#planBtn").onclick = loadPlan;
  $("#agendaForm").onsubmit = submitAgenda;
  $("#agendaDay").value = todayStr();
  $("#agendaClear").onclick = async () => {
    const day = $("#agendaDay").value;
    const r = await api("/api/schedule/clear", { method: "POST", body: JSON.stringify({ day }) });
    $("#agendaMsg").textContent = `${r.freed} leads liberados deste dia.`; loadAgenda(day); refreshStats();
  };
  document.addEventListener("keydown", opsKey);
  $("#allTypes").onchange = (e) => $$("#typeBox input").forEach((c) => { c.checked = e.target.checked; });
  $("#enrichBtn").onclick = async () => {
    $("#enrichBtn").disabled = true;
    const r = await api("/api/enrich", { method: "POST", body: JSON.stringify({ hunt: state.hunt || null }) });
    if (!r.total) { $("#enrichMsg").textContent = "· nenhum lead com página para ler"; $("#enrichBtn").disabled = false; return; }
    pollEnrich();
  };
}

(async function init() {
  wire(); wireCities();
  try { await loadMeta(); await loadHunts(); await loadLeads(); await loadBackBadge(); }
  catch (err) { $("#leadList").innerHTML = `<div class="empty">O servidor não respondeu: ${esc(err.message)}</div>`; }
})();
