// Talks only to this host's own server. It never sees a Swift key.
const $ = (id) => document.getElementById(id);
const HAZARD = { warning: "⚠ Warning", prohibition: "⛔ Do not", escalation: "☎ Get help" };
const PLAIN = { condition: "Before you start", exception: "If this happens", note: "Note" };
const WHY = {
  NO_APPROVED_MATCH: "There is no approved guidance for this. Ask your supervisor.",
  LANGUAGE_NOT_APPROVED: "This guidance is not approved in this language.",
  WITHDRAWN: "This guidance was withdrawn. Do not use an older copy. Ask your supervisor.",
  RESTRICTED_ROLE: "This guidance is for another role.",
  AMBIGUOUS_CONTEXT: "More than one guide could apply. Say more about what you are doing.",
  expired: "The package on this server has expired and is not used. Ask for a new one.",
  withdrawn_content: "Swift withdrew something in this package, so none of it is used.",
  key_revoked: "The package was signed with a key that is no longer trusted.",
  no_search_in_package: "The package can only be used with the buttons above.",
  swift_unreachable: "Swift cannot be reached. Follow your normal procedure or ask your supervisor.",
  demo_data_missing: "The demonstration data is missing. Load it with the seed-demo command.",
};
let task = null;
let latest = 0;

function add(parent, tag, text, attributes = {}) {
  const el = document.createElement(tag);
  if (text) el.textContent = text;
  for (const [k, v] of Object.entries(attributes)) el.setAttribute(k, v);
  parent.append(el);
  return el;
}

function show(reply, language, names) {
  const box = $("answer");
  box.replaceChildren();
  if (reply.outcome !== "answer") {
    add(box, "h2", "No guidance to show");
    const why = reply.error ?? reply.reason;
    add(box, "p", WHY[why] ?? "Something went wrong. Ask your supervisor.", { "data-reason": why });
    const others = reply.available_languages?.map((x) => names[x] ?? x).join(", ");
    if (others) add(box, "p", `Approved in: ${others}`);
    return;
  }
  const text = add(box, "div", "", { lang: language, dir: "auto" });
  add(text, "h2", reply.title);
  let list = null;
  for (const block of reply.content) {
    if (block.type === "step") {
      list ??= add(text, "ol");
      add(list, "li", block.text);
      continue;
    }
    if (HAZARD[block.type]) {
      const card = add(text, "div", "", { class: `hazard ${block.type}`, role: "note", "aria-label": HAZARD[block.type].slice(2) });
      add(card, "strong", HAZARD[block.type], { lang: "en" });
      add(card, "span", block.text);
    } else {
      const p = add(text, "p");
      add(p, "strong", `${PLAIN[block.type]}: `, { lang: "en" });
      p.append(block.text);
    }
    if (list) {
      const start = list.start + list.children.length;
      list = null;
      if (reply.content.slice(reply.content.indexOf(block)).some((b) => b.type === "step")) {
        list = add(text, "ol", "", { start });
      }
    }
  }
  const from = reply.package
    ? `From the package on this server, valid until ${new Date(reply.package.expires_at).toLocaleDateString("en-GB")}.`
    : "Approved by Swift, checked now.";
  add(box, "p", `${from} Version ${reply.object_version}.`, { class: "quiet" });
}

async function ask(body, names) {
  const mine = ++latest;
  $("answer").setAttribute("aria-busy", "true");
  let reply;
  try {
    const r = await fetch("/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...body, user: $("user").value, language: $("language").value, package: $("source").value || null }),
    });
    reply = await r.json();
  } catch {
    reply = { error: "swift_unreachable" };
  }
  if (mine !== latest) return;
  $("answer").removeAttribute("aria-busy");
  show(reply, $("language").value, names);
}

const settings = load();
async function load() {
  const s = await (await fetch("/settings")).json();
  document.documentElement.dataset.host = s.key;
  document.title = s.name;
  $("name").textContent = s.name;
  for (const [id, label] of Object.entries(s.users)) add($("user"), "option", label, { value: id });
  for (const [id, label] of Object.entries(s.languages)) add($("language"), "option", label, { value: id, lang: id });
  for (const label of s.tasks) {
    add($("tasks"), "button", label, { type: "button", "aria-pressed": "false" }).addEventListener("click", (e) => {
      task = label;
      $("question").value = "";
      for (const b of $("tasks").children) b.setAttribute("aria-pressed", String(b === e.currentTarget));
      ask({ task }, s.languages);
    });
  }
  return s;
}

$("ask").addEventListener("submit", async (e) => {
  e.preventDefault();
  const question = $("question").value.trim();
  if (!question) return;
  task = null;
  for (const b of $("tasks").children) b.setAttribute("aria-pressed", "false");
  ask({ question }, (await settings).languages);
});
for (const id of ["user", "language", "source"]) {
  $(id).addEventListener("change", async () => {
    $("words").hidden = Boolean($("source").value);
    if (task) ask({ task }, (await settings).languages);
    else {
      latest++;
      $("answer").replaceChildren();
    }
  });
}
