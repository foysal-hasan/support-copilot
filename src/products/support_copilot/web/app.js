import { $, action, api as call, busy, el, say, showUser } from "/static/common.js";

const api = (path, ...rest) => call("/support-copilot" + path, ...rest);
const STATUS = { working: "Working", review: "To review", approved: "Approved", escalated: "Escalated", resolved: "Resolved" };
const PAGE = 50, POLL_MS = 1500;
let ticket = null, tickets = [], documents = [], editing = null, timer = 0, indexTimer = 0;

// Tickets
async function loadList(older = false) {
  const status = $("status").value;
  const page = await api(`/tickets?limit=${PAGE}` + (status ? `&status=${status}` : "") + (older ? `&before=${tickets.at(-1).id}` : ""));
  if (status !== $("status").value) return;
  tickets = older ? [...tickets, ...page] : page;
  $("older").hidden = page.length < PAGE;
  renderList();
}
function renderList() {
  $("ticket-list").replaceChildren(...tickets.map((t) => {
    const b = action("", () => openTicket(t.id));
    b.append(el("span", { textContent: t.subject }), el("small", { textContent: `${STATUS[t.status]}, ${new Date(t.created_at).toLocaleDateString()}` }));
    if (ticket?.id === t.id) b.setAttribute("aria-current", "true");
    return el("li", {}, b);
  }));
  if (!tickets.length) $("ticket-list").append(el("li", { className: "soft", style: "padding:10px 16px", textContent: $("status").value ? "No tickets with this status." : "No tickets yet." }));
}
// A new ticket is answered in the background, so look again until it is done.
function follow() {
  clearTimeout(timer);
  if (ticket?.status !== "working") return;
  const id = ticket.id;
  timer = setTimeout(async () => {
    try {
      const fresh = await api(`/tickets/${id}`);
      if (ticket?.id !== id) return;
      if (fresh.status === "working") return follow();
      await show(fresh); say("");
    } catch (e) { say(e.message, true); follow(); }
  }, POLL_MS);
}
async function openTicket(id) {
  try { ticket = await api(`/tickets/${id}`); render(); mark(ticket); $("ticket").focus({ preventScroll: innerWidth > 680 }); say(""); } catch (e) { say(e.message, true); }
}
async function show(t) { ticket = t; render(); if (!mark(t)) await loadList(); }
// Older pages stay on the screen when one ticket changes.
function mark(t) {
  const known = tickets.some((x) => x.id === t.id);
  tickets = tickets.map((x) => (x.id === t.id ? t : x)); renderList();
  return known;
}

function newTicket() {
  ticket = null; clearTimeout(timer); $("evidence").replaceChildren();
  const form = el("form", {}, el("h2", { textContent: "What did the customer ask?" }),
    el("label", {}, "Subject", el("input", { name: "subject", maxLength: 300 })),
    el("label", {}, "Message", el("textarea", { name: "body", rows: 9, maxLength: 20000, required: true })),
    el("div", { className: "row" }, el("button", { className: "main", textContent: "Find answer and draft reply" })));
  form.onsubmit = (e) => { e.preventDefault(); const data = Object.fromEntries(new FormData(form)); busy(e.submitter, "Saving…", async () => show(await api("/tickets", "POST", data))); };
  $("ticket").replaceChildren(form);
  api("/documents").then((d) => { if (!d.length && !ticket) form.prepend(el("p", { className: "note" }, "The knowledge base is empty, so every ticket will be escalated. ", el("a", { href: "#knowledge", textContent: "Add documents first." }))); }, () => {});
  loadList().catch((e) => say(e.message, true));
}
function render() {
  const t = ticket, parts = [el("h2", { textContent: t.subject }), el("small", { textContent: `${STATUS[t.status]}, ${new Date(t.created_at).toLocaleString()}${t.handled_by ? `, by ${t.handled_by}` : ""}` }), el("p", { className: "customer", textContent: t.body || t.subject })];
  if (t.status === "working") parts.push(el("p", { className: "note", textContent: "Searching the help documents and drafting. This can take a minute. You can open another ticket meanwhile." }));
  if (t.reason) parts.push(el("p", { className: "note", textContent: `Escalated: ${t.reason}.` }));
  if (t.error) parts.push(el("p", { className: "note", textContent: `No AI draft: ${t.error} You can write the reply from the passages.` }));
  if (t.sentences.length) parts.push(el("h3", { textContent: "AI draft" }), el("small", { textContent: "Every quote and number was found in the passage it cites. Read the passage to see whether it supports the sentence." }), el("ul", { className: "sentences" }, ...t.sentences.map((s) => el("li", {}, s.text, ...s.citations.map((c) => { const b = action(String(c.number), () => focusPassage(c.passage_id), "cite"); b.setAttribute("aria-label", `Show source ${c.number}`); b.title = c.quote; return b; })))));
  if (t.problems.length) parts.push(el("details", {}, el("summary", { textContent: `${t.problems.length} AI ${t.problems.length === 1 ? "sentence" : "sentences"} removed because of failed checks` }), el("ul", {}, ...t.problems.map((textContent) => el("li", { textContent })))));
  if (t.status === "review" || t.status === "escalated") parts.push(replyForm(t));
  if (t.reply) parts.push(el("h3", { textContent: t.status === "approved" ? (t.edited ? "Approved reply (edited)" : "Approved reply") : "Reply given" }), el("p", { className: "customer", textContent: t.reply }), el("div", { className: "row" }, action("Copy reply", async () => { try { await navigator.clipboard.writeText(t.reply); say("Copied."); } catch { say("Could not copy. Select the text instead.", true); } })));
  parts.push(el("div", { className: "row" }, action("Delete ticket", (e) => { if (confirm("Delete this ticket and its votes?")) busy(e.target, "Deleting…", async () => { await api(`/tickets/${t.id}`, "DELETE"); newTicket(); }); })));
  $("ticket").replaceChildren(...parts);
  renderEvidence(t);
  follow();
}
function replyForm(t) {
  const review = t.status === "review";
  const text = el("textarea", { name: "reply", rows: 9, maxLength: 20000, required: true, value: review ? t.sentences.map((s) => s.text).join(" ") : "" });
  const send = (path, body, note) => (e) => busy(e.submitter ?? e.target, note, async () => show(await api(`/tickets/${t.id}/${path}`, "POST", body)));
  const form = el("form", {}, el("label", {}, review ? "Reply (edit before you approve)" : "Your reply", text), el("div", { className: "row" }, el("button", { className: "main", textContent: review ? "Approve reply" : "Mark as resolved" }),
    review && action(t.error ? "Try the AI again" : "Draft again", send("draft-again", undefined, "Drafting again…")), review && action("Escalate", send("escalate", {}, "Escalating…"))),
    el("small", { textContent: "Nothing is sent to the customer. Copy the approved reply into your helpdesk." }));
  form.onsubmit = (e) => { e.preventDefault(); const reply = text.value; send(review ? "approve" : "resolve", { reply }, "Saving…")(e); };
  return form;
}
function renderEvidence(t) {
  if (t.status === "working") return $("evidence").replaceChildren();
  if (!t.passages.length) return $("evidence").replaceChildren(el("p", { className: "soft", textContent: t.confidence ? "No passages found." : "No passages: this ticket went to a person before the search was done." }));
  const c = t.confidence;
  $("evidence").replaceChildren(el("h2", { textContent: "Help passages" }), el("small", { textContent: `Evidence is ${c.enough ? "strong enough to draft from" : "too weak to draft from"}: word coverage ${Math.round(c.coverage * 100)}%${c.similarity === null ? "" : `, similarity ${c.similarity.toFixed(2)}`}.` }), ...t.passages.map((p, i) => {
    const quotes = t.sentences.flatMap((s) => s.citations).filter((x) => x.passage_id === p.id).map((x) => x.quote);
    const votes = [[true, "Helpful"], [false, "Not helpful"]].map(([helpful, label]) => { const b = action(label, (e) => busy(e.target, "Saving…", async () => { ticket = await api(`/tickets/${t.id}/votes/${p.id}`, "PUT", { helpful }); renderEvidence(ticket); })); b.setAttribute("aria-pressed", t.votes[p.id] === helpful); return b; });
    return el("article", { className: "passage", id: `passage-${p.id}`, tabIndex: -1 }, el("strong", { textContent: `${i + 1}. ${p.title}${p.heading ? `: ${p.heading}` : ""}` }), highlight(p.text, quotes), el("div", { className: "row" }, ...votes));
  }));
}
function highlight(text, quotes) {
  const node = el("p"), spans = [];
  for (const q of quotes) { const pattern = q.trim().split(/\s+/).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/['‘’]/g, "['‘’]").replace(/["“”]/g, '["“”]')).join("\\s+"); const m = new RegExp(pattern, "i").exec(text); if (m) spans.push([m.index, m.index + m[0].length]); }
  let at = 0;
  for (const [from, to] of spans.sort((a, b) => a[0] - b[0])) { if (to <= at) continue; const start = Math.max(from, at); node.append(text.slice(at, start), el("mark", { textContent: text.slice(start, to) })); at = to; }
  node.append(text.slice(at)); return node;
}
function focusPassage(id) {
  document.querySelectorAll(".passage.on").forEach((n) => n.classList.remove("on"));
  const node = $(`passage-${id}`); node?.classList.add("on"); node?.scrollIntoView({ block: "center" }); node?.focus({ preventScroll: true });
}

// Knowledge
async function loadDocuments(older = false) {
  const page = await api(`/documents?limit=${PAGE}` + (older ? `&before=${documents.at(-1).id}` : ""));
  documents = older ? [...documents, ...page] : page;
  $("older-documents").hidden = page.length < PAGE;
  renderDocuments(); followIndexing();
}
// Indexing runs in the background. Only the search column changes, so buttons keep the focus.
function followIndexing(wait = POLL_MS) {
  clearTimeout(indexTimer);
  if ($("knowledge-view").hidden || documents.every((d) => d.indexed)) return;
  indexTimer = setTimeout(async () => {
    try {
      for (const d of await api(`/documents?limit=${PAGE}`)) {
        const known = documents.find((x) => x.id === d.id);
        if (known) { known.indexed = d.indexed; $(`search-${d.id}`).textContent = searchText(d); }
      }
    } catch { /* The next round tries again. */ }
    followIndexing(Math.min(wait * 1.5, 30_000));
  }, wait);
}
const searchText = (d) => (d.indexed ? "Words and meaning" : "Words only, indexing");
function renderDocuments() {
  $("documents").replaceChildren(...documents.map((d) => el("tr", {}, el("td", { textContent: d.title }), el("td", { textContent: d.passages }), el("td", { id: `search-${d.id}`, textContent: searchText(d) }), el("td", { textContent: d.helpful }), el("td", { textContent: d.unhelpful }),
    el("td", {}, action("Edit", async () => { try { edit(await api(`/documents/${d.id}`)); } catch (e) { say(e.message, true); } }), " ", action("Delete", (e) => { if (confirm(`Delete “${d.title}”?`)) busy(e.target, "Deleting…", async () => { await api(`/documents/${d.id}`, "DELETE"); await loadDocuments(); }); })))));
  if (!documents.length) $("documents").append(el("tr", {}, el("td", { colSpan: 6, textContent: "No documents yet. Add your help articles, or try the example company." })));
}
function edit(d) { editing = d ?? null; $("editor").hidden = false; const f = $("editor").elements; f.title.value = d?.title ?? ""; f.body.value = d?.body ?? ""; f.title.focus(); }
$("write").onclick = () => edit(null);
$("cancel").onclick = () => { $("editor").hidden = true; };
$("editor").onsubmit = (e) => { e.preventDefault(); const data = Object.fromEntries(new FormData(e.target)); busy(e.submitter, "Saving…", async () => { await (editing ? api(`/documents/${editing.id}`, "PUT", { ...data, seen: editing.updated_at }) : api("/documents", "POST", data)); $("editor").hidden = true; await loadDocuments(); return "Saved."; }); };
$("files").onchange = (e) => { const data = new FormData(); for (const f of e.target.files) data.append("files", f); busy(e.target, "Adding files…", async () => { const added = await api("/documents/files", "POST", data); await loadDocuments(); return `${added.length} ${added.length === 1 ? "document" : "documents"} added.`; }).finally(() => { e.target.value = ""; }); };
$("sample").onclick = (e) => busy(e.target, "Adding…", async () => { await api("/documents/sample", "POST"); await loadDocuments(); });

// Quality
async function loadStats() {
  const s = await api("/stats"), n = (k) => s.by_status[k] ?? 0;
  if (!s.tickets) return $("stats").replaceChildren(el("p", { textContent: "Numbers appear after your first ticket." }));
  const rows = [["Tickets", s.tickets], ["Waiting for review", n("review")], ["Approved", n("approved")], ["Approved after editing the draft", s.approved_edited], ["Escalated, open", n("escalated")], ["Escalated, resolved", n("resolved")], ["Passages marked helpful", s.helpful_votes], ["Passages marked not helpful", s.unhelpful_votes]];
  $("stats").replaceChildren(el("dl", {}, ...rows.flatMap(([a, b]) => [el("dt", { textContent: a }), el("dd", { textContent: b })])), el("h3", { textContent: "Why tickets were escalated" }),
    s.escalation_reasons.length ? el("table", {}, el("tbody", {}, ...s.escalation_reasons.map((r) => el("tr", {}, el("td", { textContent: r.reason }), el("td", { textContent: r.tickets }))))) : el("p", { textContent: "No escalations." }),
    el("p", { className: "soft", textContent: "Questions the documents do not cover are a list of articles to write next." }));
}

const VIEWS = { tickets: () => (ticket ? loadList() : newTicket()), knowledge: loadDocuments, quality: loadStats };
async function route() {
  const [name, id] = location.hash.slice(1).split("/"), view = VIEWS[name] ? name : "tickets";
  for (const v of Object.keys(VIEWS)) $(`${v}-view`).hidden = v !== view;
  document.querySelectorAll("nav a").forEach((a) => (a.hash === `#${view}` ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
  say("Loading…");
  try { if (view === "tickets" && id) await openTicket(id); else await VIEWS[view](); say(""); } catch (e) { say(e.message, true); }
}
$("new-ticket").onclick = () => { say(""); newTicket(); };
$("older").onclick = (e) => busy(e.target, "Loading…", () => loadList(true));
$("older-documents").onclick = (e) => busy(e.target, "Loading…", () => loadDocuments(true));
$("status").onchange = () => loadList().catch((e) => say(e.message, true));
addEventListener("hashchange", route);
showUser().then(route, (e) => say(e.message, true));
