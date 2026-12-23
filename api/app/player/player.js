// Runs beside an uploaded package on the package's own origin. The package can change anything
// here, so the server judges every report. The app shows all messages: this page has no words.
"use strict";

const SCORM12 = {
  init: "cmi.core.", done: "cmi.core.lesson_status", exit: "cmi.core.exit",
  time: "cmi.core.session_time", total: "cmi.core.total_time",
  // Written only by the LMS, and written only by the package.
  readOnly: /^cmi\.(core\.(student_id|student_name|credit|entry|total_time|lesson_mode)|launch_data|comments_from_lms|student_data\..*)$|\._(children|count)$/,
  writeOnly: /^cmi\.(core\.(session_time|exit)|interactions\.\d+\..*(?<!_count))$/,
  known: /^cmi\.(core\.(student_id|student_name|lesson_location|credit|lesson_status|entry|score(\.(raw|min|max))?|total_time|lesson_mode|exit|session_time)|suspend_data|launch_data|comments|comments_from_lms|objectives|student_data|student_preference|interactions)\b/,
  words: { [`cmi.core.lesson_status`]: /^(passed|completed|failed|incomplete|browsed)$/ },
  codes: { early: 301, late: 301, name: 201, readOnly: 403, writeOnly: 404, type: 405, order: 201 },
};
const SCORM2004 = {
  done: "cmi.completion_status", exit: "cmi.exit", time: "cmi.session_time", total: "cmi.total_time",
  readOnly: /^cmi\.(_version|learner_id|learner_name|credit|entry|total_time|mode|launch_data|completion_threshold|scaled_passing_score|max_time_allowed|time_limit_action|comments_from_lms\..*)$|\._(children|count)$/,
  writeOnly: /^cmi\.(session_time|exit)$|^adl\.nav\.request$/,
  known: /^(cmi\.(_version|learner_id|learner_name|location|credit|completion_status|success_status|entry|score|total_time|mode|exit|session_time|suspend_data|launch_data|completion_threshold|scaled_passing_score|progress_measure|max_time_allowed|time_limit_action|comments_from_learner|comments_from_lms|objectives|learner_preference|interactions)|adl\.nav)\b/,
  words: {
    "cmi.completion_status": /^(completed|incomplete|not attempted|unknown)$/,
    "cmi.success_status": /^(passed|failed|unknown)$/,
    "cmi.exit": /^(time-out|suspend|logout|normal|)$/,
  },
  codes: { name: 401, readOnly: 404, writeOnly: 405, type: 406, order: 351 },
};
const CHILDREN = {
  "cmi.core._children": "student_id,student_name,lesson_location,credit,lesson_status,entry,score,total_time,lesson_mode,exit,session_time",
  "cmi.core.score._children": "raw,min,max",
  "cmi.score._children": "scaled,raw,min,max",
  "cmi.objectives._children": "id,score,status,success_status,completion_status,progress_measure,description",
  "cmi.interactions._children": "id,type,objectives,time,timestamp,correct_responses,weighting,learner_response,student_response,result,latency,description",
};
const RETRY_MS = 5000;

const $ = (id) => document.getElementById(id);
let info;
let current = -1;
let save = () => {};

function tell(event) {
  // The app, or the client's own portal. A message for another origin is never delivered.
  const around = window.location.ancestorOrigins?.[0];
  const known = info.app_origins.includes(around) ? [around] : new Set(info.app_origins);
  for (const origin of known) window.parent.postMessage({ swift: event }, origin);
}

async function post(body, leaving) {
  const text = JSON.stringify(body);
  const reply = await fetch("/player/commit", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: text,
    // Browsers refuse a kept-alive request above 64 KB.
    keepalive: leaving && text.length < 60000,
  });
  if (reply.status === 401) {
    tell("closed");
    return true;
  }
  if (!reply.ok && reply.status >= 500) throw new Error("not saved");
  return true;
}

/** One report at a time, always the newest. A lost connection is tried again. */
function reporter(item) {
  let seq = 0;
  let waiting = null;
  let busy = false;
  async function run() {
    busy = true;
    while (waiting) {
      const next = waiting;
      waiting = null;
      try {
        await post({ item, seq: next.seq, values: next.values }, next.leaving);
        tell("saved");
      } catch {
        tell("offline");
        waiting ??= next;
        await new Promise((r) => setTimeout(r, RETRY_MS));
      }
    }
    busy = false;
  }
  return (values, leaving = false) => {
    seq += 1;
    waiting = { seq, values: { ...values }, leaving };
    if (leaving) {
      const last = waiting;
      waiting = null;
      post({ item, seq: last.seq, values: last.values }, true).then(() => tell("saved"), () => {
        waiting ??= last;
        if (!busy) void run();
      });
    } else if (!busy) void run();
  };
}

const clock = (s) =>
  `${String(Math.floor(s / 3600)).padStart(4, "0")}:${String(Math.floor(s / 60) % 60).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;

function start12(item, values) {
  return {
    "cmi.core.student_id": info.learner.id,
    "cmi.core.student_name": info.learner.name,
    "cmi.core.lesson_location": "",
    "cmi.core.credit": "credit",
    "cmi.core.lesson_status": "not attempted",
    "cmi.core.score.raw": "",
    "cmi.core.lesson_mode": "normal",
    "cmi.suspend_data": "",
    ...values,
    "cmi.launch_data": item.data,
    "cmi.student_data.mastery_score": item.mastery === null ? "" : String(item.mastery),
    "cmi.core.total_time": clock(item.seconds),
  };
}

function start2004(item, values) {
  return {
    "cmi._version": "1.0",
    "cmi.learner_id": info.learner.id,
    "cmi.learner_name": info.learner.name,
    "cmi.credit": "credit",
    "cmi.mode": "normal",
    "cmi.completion_status": "unknown",
    "cmi.success_status": "unknown",
    ...values,
    "cmi.launch_data": item.data,
    ...(item.mastery === null ? {} : { "cmi.scaled_passing_score": String(item.mastery) }),
    ...(item.threshold === null ? {} : { "cmi.completion_threshold": String(item.threshold) }),
    "cmi.total_time": `PT${item.seconds}S`,
  };
}

/** The objects that SCORM packages look for in the window around them. */
function api(index) {
  const item = info.items[index];
  const old = info.standard === "scorm12";
  const model = old ? SCORM12 : SCORM2004;
  const report = reporter(index);
  const kept = { ...item.values };
  delete kept[model.time];
  delete kept[model.exit];
  const values = (old ? start12 : start2004)(item, kept);
  // Some packages forget to ask for a resume, so anything that was kept is offered.
  values[old ? "cmi.core.entry" : "cmi.entry"] = Object.keys(kept).length ? "resume" : "ab-initio";
  let state = "new";
  let error = 0;
  let changed = false;

  const fail = (code, value) => {
    error = code;
    return value;
  };
  const count = (list) => {
    const found = new Set();
    for (const name of Object.keys(values)) {
      if (name.startsWith(`${list}.`)) {
        const n = /^\d+/.exec(name.slice(list.length + 1));
        if (n) found.add(n[0]);
      }
    }
    return found.size;
  };
  const own = () =>
    Object.fromEntries(Object.entries(values).filter(([k]) => !model.readOnly.test(k)));
  const send = (leaving) => {
    changed = false;
    item.values = own();
    report(item.values, leaving);
  };

  const get = (name) => {
    name = String(name);
    if (state !== "open") return fail(old ? 301 : state === "new" ? 122 : 123, "");
    if (CHILDREN[name]) return fail(0, CHILDREN[name]);
    if (name.endsWith("._count")) return fail(0, String(count(name.slice(0, -7))));
    if (!model.known.test(name)) return fail(model.codes.name, "");
    if (model.writeOnly.test(name)) return fail(model.codes.writeOnly, "");
    if (name in values) return fail(0, values[name]);
    return fail(old ? 0 : 403, "");
  };
  const set = (name, value) => {
    name = String(name);
    value = String(value);
    if (state !== "open") return fail(old ? 301 : state === "new" ? 132 : 133, "false");
    if (!model.known.test(name)) return fail(model.codes.name, "false");
    if (model.readOnly.test(name)) return fail(model.codes.readOnly, "false");
    if (model.words[name] && !model.words[name].test(value)) {
      return fail(model.codes.type, "false");
    }
    const row = /^(cmi\.(?:objectives|interactions|comments_from_learner))\.(\d+)\./.exec(name);
    if (row && Number(row[2]) > count(row[1])) return fail(model.codes.order, "false");
    values[name] = value;
    changed = true;
    return fail(0, "true");
  };
  const open = () => {
    if (state !== "new") return fail(old ? 101 : state === "open" ? 103 : 104, "false");
    state = "open";
    return fail(0, "true");
  };
  const commit = () => {
    if (state !== "open") return fail(old ? 301 : state === "new" ? 142 : 143, "false");
    send(false);
    return fail(0, "true");
  };
  const finish = () => {
    if (state !== "open") return fail(old ? 301 : state === "new" ? 112 : 113, "false");
    // A package that never says how far the learner got counts as completed when it ends.
    if (["not attempted", "unknown"].includes(values[model.done])) values[model.done] = "completed";
    send(true);
    state = "closed";
    tell("finished");
    return fail(0, "true");
  };
  save = (leaving) => {
    if (changed) send(leaving);
  };
  const lastError = () => String(error);
  const text = (code) => (Number(code) ? `Error ${code}` : "No error");
  if (old) {
    window.API = {
      LMSInitialize: open, LMSFinish: finish, LMSGetValue: get, LMSSetValue: set,
      LMSCommit: commit, LMSGetLastError: lastError, LMSGetErrorString: text, LMSGetDiagnostic: text,
    };
  } else {
    window.API_1484_11 = {
      Initialize: open, Terminate: finish, GetValue: get, SetValue: set,
      Commit: commit, GetLastError: lastError, GetErrorString: text, GetDiagnostic: text,
    };
  }
}

function show(index) {
  const frame = $("content");
  const item = info.items[index];
  const go = () => {
    current = index;
    save = () => {};
    if (item.tracked && info.standard.startsWith("scorm")) api(index);
    else if (!item.tracked) reporter(index)({});
    frame.title = item.title;
    frame.src = item.src;
  };
  if (current < 0) return go();
  // The old item reports while it closes, so its API must stay until then.
  frame.addEventListener("load", go, { once: true });
  frame.src = "about:blank";
}

async function main() {
  const reply = await fetch("/player/data");
  if (!reply.ok) return;
  info = await reply.json();
  document.title = info.title;
  document.documentElement.lang = info.language;
  const list = $("items");
  if (info.items.length > 1) {
    info.items.forEach((item, i) => {
      list.add(new Option(`${item.completed ? "✓ " : ""}${item.title}`, String(i)));
    });
    list.setAttribute("aria-label", info.title);
    list.hidden = false;
    list.addEventListener("change", () => show(Number(list.value)));
  }
  const first = Math.max(0, info.items.findIndex((i) => !i.completed));
  list.value = String(first);
  show(first);
  tell("ready");
  setInterval(() => save(false), 20000);
  addEventListener("pagehide", () => save(true));
}

void main();
