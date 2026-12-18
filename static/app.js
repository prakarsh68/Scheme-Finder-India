// Page logic. All text from the server is inserted with textContent, never as HTML.

import { initMap } from "./map.js";

const EDUCATION = {
  class_1_8: "Class 1 to 8",
  class_9_10: "Class 9 and 10",
  class_11_12: "Class 11 and 12",
  diploma: "Diploma",
  ug: "Undergraduate",
  pg: "Postgraduate",
  phd: "PhD",
};
const CATEGORIES = {
  general: "General", sc: "SC", st: "ST", obc: "OBC", ebc: "EBC", ews: "EWS", dnt: "DNT",
};
const GENDERS = { female: "Female", male: "Male", transgender: "Transgender" };
const UNKNOWN = "Not stated. Check the official page.";
const DRAFT_LABEL = "Draft – not verified"; // drafts are shown only when SHOW_DRAFTS=1

const $ = (id) => document.getElementById(id);
// Details typed into the form live only in this page: never saved or put in the URL.
const state = {
  code: "", data: null, statesByCode: {}, map: null, matching: false, results: null, matchSeq: 0,
  chatScheme: null, // { id, name } when the chat is about one scheme
};

// ---------------------------------------------------------------- helpers

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") node.className = v;
    else if (k === "dataset") Object.assign(node.dataset, v);
    else node.setAttribute(k, v);
  }
  for (const c of children) if (c !== null && c !== undefined && c !== false) node.append(c);
  return node;
}

function parseDate(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d);
}

function fmtDate(iso) {
  if (!iso) return "";
  return parseDate(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

function fmtRupees(n) {
  return "₹" + new Intl.NumberFormat("en-IN").format(n);
}

function fmtList(value, labels) {
  if (value === "any") return "No limit";
  if (value === null || value === undefined) return UNKNOWN;
  return value.map((v) => labels[v] || v).join(", ");
}

function fmtIncome(min, max) {
  if (min === "any" && max === "any") return "No limit";
  if (min === "any") return max === null ? UNKNOWN : `Family income up to ${fmtRupees(max)} a year`;
  const low = min === null ? "lowest income not stated" : `at least ${fmtRupees(min)}`;
  const high = max === "any" ? "no upper limit" : max === null ? "upper limit not stated" : `at most ${fmtRupees(max)}`;
  return `Family income ${low} and ${high} a year`;
}

function fmtAge(min, max) {
  if (min === "any" && max === "any") return "No limit";
  if (typeof min === "number" && typeof max === "number") return `${min} to ${max} years`;
  const part = (v, word) =>
    v === "any" ? `no ${word} age` : v === null ? `${word} age not stated` : `${word} ${v} years`;
  const text = `${part(min, "minimum")}; ${part(max, "maximum")}`;
  return text[0].toUpperCase() + text.slice(1);
}

function fmtMarks(v) {
  if (v === "any") return "No limit";
  if (v === null) return UNKNOWN;
  if (v.percentile) return `Class 12 result above the ${v.percentile}th percentile of your board`;
  return `At least ${v}% in the last exam`;
}

function fmtGroup(v, onlyText) {
  if (v === "any") return "No rule";
  if (v === null) return UNKNOWN;
  return onlyText;
}

function availabilityText(s) {
  if (s.availability === "closed") return "Closed";
  if (s.availability === "upcoming") return `Opens ${fmtDate(s.opens)}`;
  return s.deadline ? `Apply by ${fmtDate(s.deadline)}` : "Open. Deadline not stated";
}

// ---------------------------------------------------------------- states

async function loadStates() {
  const res = await fetch("/api/states");
  const data = await res.json();
  if (data.mode === "sample") $("sample-banner").hidden = false;
  if (data.chat_mode === "passages") {
    $("chat-about").textContent = "Answers are exact passages from the official guideline PDFs of the " +
      "checked schemes for your state, with the scheme and its official link. Questions are not sent to any AI " +
      "and this site does not save them.";
  }

  const select = $("state-select");
  const groups = { state: el("optgroup", { label: "States" }), ut: el("optgroup", { label: "Union territories" }) };
  for (const s of data.states) {
    state.statesByCode[s.code] = s;
    groups[s.kind].append(el("option", { value: s.code }, s.name));
  }
  select.append(groups.state, groups.ut);
  select.addEventListener("change", () => select.value && selectState(select.value));
}

async function selectState(code) {
  if (!state.statesByCode[code]) return;
  state.code = code;
  $("state-select").value = code;
  state.map?.highlight(code);
  if (location.hash !== `#${code}`) history.replaceState(null, "", `#${code}`);

  const res = await fetch(`/api/schemes?state=${encodeURIComponent(code)}`);
  if (!res.ok) return;
  const data = await res.json();
  if (state.code !== code) return; // a newer choice was made meanwhile
  state.data = data;

  $("schemes-scope").textContent = data.state_schemes_added
    ? `Central and ${data.state_name}`
    : "Central";
  const note = $("state-note");
  note.hidden = data.state_schemes_added;
  note.textContent = `State schemes not added yet for ${data.state_name}. Showing central schemes only.`;
  $("filters").hidden = false;
  if (state.chatScheme && !data.schemes.some((s) => s.id === state.chatScheme.id)) setChatScheme(null);
  if (state.matching) runMatch();
  else renderList();
}

// ---------------------------------------------------------------- list

function currentFilters() {
  return {
    level: document.querySelector('input[name="level"]:checked').value,
    edu: $("edu-filter").value,
  };
}

// Schemes whose education rule is unknown stay in the list, since they may apply.
function passesFilters(s) {
  const { level, edu } = currentFilters();
  return (level === "all" || s.level === level) &&
    (!edu || s.education === "any" || s.education === null || s.education.includes(edu));
}

function renderList() {
  if (state.results) return renderResults();
  $("scheme-list").hidden = false;
  $("match-results").hidden = true;
  $("match-note").hidden = true;

  const list = $("scheme-list");
  const empty = $("schemes-empty");
  const all = state.data.schemes;
  const shown = all.filter(passesFilters);

  list.replaceChildren(...shown.map((s) => schemeCard(s)));
  $("schemes-count").textContent = all.length ? `Showing ${shown.length} of ${all.length} schemes` : "";
  empty.hidden = shown.length > 0;
  empty.textContent = all.length
    ? "No schemes match these filters."
    : "No checked schemes have been added for this state yet.";
}

const OUTCOME_MARK = { pass: "✓", fail: "✗", unknown: "?" };
const OUTCOME_WORD = { pass: "Meets this rule: ", fail: "Does not meet this rule: ", unknown: "Not known yet: " };

function reasonsList(reasons) {
  return el("ul", { class: "reasons" }, ...reasons.map((r) =>
    el("li", { class: `reason ${r.outcome}`, dataset: { rule: r.rule } },
      el("span", { class: "mark", "aria-hidden": "true" }, OUTCOME_MARK[r.outcome]),
      el("span", { class: "sr-only" }, OUTCOME_WORD[r.outcome]),
      r.text)));
}

function resultExtras(s) {
  if (s.result === "likely_match") {
    const specific = s.reasons.filter((r) => r.outcome === "pass" && !r.is_any);
    return [
      specific.length ? reasonsList(specific)
        : el("p", { class: "muted small" }, "This scheme sets no limits on the details checked."),
      s.other_rules ? el("p", { class: "also-check" }, el("strong", {}, "Also check: "), s.other_rules) : null,
    ];
  }
  const want = s.result === "need_details" ? "unknown" : "fail";
  return [reasonsList(s.reasons.filter((r) => r.outcome === want))];
}

const GROUPS = [
  ["likely_match", "Likely matches"],
  ["need_details", "Need more details"],
  ["not_match", "Not a match"],
];

function renderResults() {
  const r = state.results;
  $("scheme-list").hidden = true;
  $("match-results").hidden = false;
  $("match-note").hidden = false;
  $("schemes-empty").hidden = true;

  const total = GROUPS.reduce((n, [key]) => n + r.groups[key].length, 0);
  const sections = [];
  const counts = [];
  for (const [key, title] of GROUPS) {
    const items = r.groups[key].filter(passesFilters);
    counts.push(`${items.length} ${title.toLowerCase()}`);
    const body = items.length
      ? el("ul", { class: "scheme-list" }, ...items.map((s) => schemeCard(s, resultExtras(s))))
      : el("p", { class: "muted" }, "None.");
    const heading = `${title} (${items.length})`;
    sections.push(key === "not_match"
      ? el("details", { class: `result-group ${key}`, dataset: { group: key } },
          el("summary", {}, heading), body)
      : el("section", { class: `result-group ${key}`, dataset: { group: key } },
          el("h3", {}, heading), body));
  }
  $("match-results").replaceChildren(...sections);
  $("schemes-count").textContent = total ? counts.join(", ") : "No checked schemes have been added for this state yet.";
}

function schemeCard(s, extras = []) {
  const levelLabel = s.level === "central" ? "Central" : state.data.state_name;
  const status = el("span", { class: `availability ${s.availability}` }, availabilityText(s));
  const card = el(
    "div",
    { class: "scheme-card", dataset: { id: s.id } },
    el("div", { class: "card-top" },
      el("button", { type: "button", class: "card-name" }, s.name),
      el("span", { class: "badges" },
        el("span", { class: `badge ${s.level}` }, levelLabel),
        s.status === "draft" ? el("span", { class: "badge draft" }, DRAFT_LABEL) : null)),
    el("p", { class: "card-summary" }, s.summary),
    el("p", { class: "card-meta" }, status,
      s.out_of_date ? el("span", { class: "stale" }, "May be out of date") : null),
    ...extras,
  );
  card.addEventListener("click", () => openDetail(s.id)); // the name button handles the keyboard
  return el("li", {}, card);
}

// ---------------------------------------------------------------- details form

function showDetailsError(text) {
  const box = $("details-error");
  box.textContent = text;
  box.hidden = !text;
}

function readDetails() {
  const f = $("details-form").elements;
  const d = {};
  for (const k of ["education", "category", "gender"]) if (f[k].value) d[k] = f[k].value;
  for (const k of ["disability", "minority"]) if (f[k].value) d[k] = f[k].value === "yes";

  const income = f.income.value.replace(/[\s,₹]/g, "");
  if (income) {
    if (!/^\d+$/.test(income)) return { error: "Family income: use digits only, for example 200000." };
    d.income = Number(income);
  }
  const age = f.age.value.trim();
  if (age) {
    if (!/^\d+$/.test(age) || Number(age) > 100) return { error: "Age: use whole years, from 0 to 100." };
    d.age = Number(age);
  }
  const marks = f.marks.value.trim().replace(/%$/, "");
  if (marks) {
    if (!/^\d+(\.\d+)?$/.test(marks) || Number(marks) > 100) return { error: "Marks: use a percentage from 0 to 100." };
    d.marks = Number(marks);
  }
  return { details: d };
}

async function runMatch() {
  if (!state.code) return showDetailsError("Choose your home state first.");
  const { details, error } = readDetails();
  if (error) return showDetailsError(error);
  showDetailsError("");

  const seq = ++state.matchSeq;
  const res = await fetch("/api/match", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ state: state.code, details }),
  });
  if (seq !== state.matchSeq || !state.matching) return; // a newer request, or details cleared
  if (!res.ok) return showDetailsError("Some details could not be used. Please check them.");
  state.results = await res.json();
  renderResults();
}

let matchTimer;
function setUpDetailsForm() {
  const f = $("details-form").elements;
  const fill = (select, labels) => {
    for (const [value, label] of Object.entries(labels)) select.append(el("option", { value }, label));
  };
  fill(f.education, EDUCATION);
  fill(f.category, CATEGORIES);
  fill(f.gender, GENDERS);

  $("details-form").addEventListener("submit", (e) => {
    e.preventDefault();
    state.matching = true;
    clearTimeout(matchTimer);
    runMatch();
  });
  // After the first search, results follow every change.
  const rerun = () => {
    if (!state.matching) return;
    clearTimeout(matchTimer);
    matchTimer = setTimeout(runMatch, 250);
  };
  $("details-form").addEventListener("input", rerun);
  $("details-form").addEventListener("change", rerun);
  $("details-clear").addEventListener("click", () => {
    $("details-form").reset();
    clearTimeout(matchTimer);
    state.matching = false;
    state.results = null;
    state.matchSeq++;
    showDetailsError("");
    if (state.data) renderList();
  });
}

// ---------------------------------------------------------------- detail

async function openDetail(id) {
  const res = await fetch(`/api/schemes/${encodeURIComponent(id)}`);
  if (!res.ok) return;
  const s = await res.json();

  $("detail-title").textContent = s.name;
  const rows = [
    ["Education", fmtList(s.education, EDUCATION)],
    ["Category", fmtList(s.categories, CATEGORIES)],
    ["Gender", fmtList(s.gender, GENDERS)],
    ["Income", fmtIncome(s.income_min, s.income_max)],
    ["Age", fmtAge(s.age_min, s.age_max)],
    ["Marks", fmtMarks(s.marks_min)],
    ["Disability", fmtGroup(s.disability, "Only for students with a disability")],
    ["Minority", fmtGroup(s.minority, "Only for students from a minority community")],
  ];
  const states = s.states === "ALL" ? "All states and territories"
    : s.states.map((c) => state.statesByCode[c]?.name || c).join(", ");

  const body = $("detail-body");
  body.replaceChildren(); // el() skips empty parts; replaceChildren would print "null"
  body.append(el("div", {},
    el("p", { class: "muted" }, s.department || "Department: Not stated"),
    s.status === "draft" ? el("p", { class: "notice draft-note" }, `${DRAFT_LABEL}: not yet checked against the official PDF.`) : null,
    s.availability === "closed" ? el("p", { class: "notice closed-note" }, "This scheme is closed.") : null,
    el("h3", {}, "Benefit"),
    el("p", {}, s.benefit),
    el("p", {}, s.summary),
    el("h3", {}, "Rules"),
    el("dl", { class: "rules" },
      ...rows.flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, v)]),
      el("dt", {}, "Where"), el("dd", {}, states)),
    s.other_rules ? el("p", { class: "also-check" }, el("strong", {}, "Also check: "), s.other_rules) : null,
    el("h3", {}, "Documents"),
    s.documents.length
      ? el("ul", {}, ...s.documents.map((d) => el("li", {}, d)))
      : el("p", {}, UNKNOWN),
    el("h3", {}, "Dates"),
    el("dl", { class: "rules" },
      el("dt", {}, "Opens"), el("dd", {}, s.opens ? fmtDate(s.opens) : "Not stated"),
      el("dt", {}, "Deadline"), el("dd", {}, s.deadline ? fmtDate(s.deadline) : "Not stated"),
      el("dt", {}, "Academic year"), el("dd", {}, s.academic_year || "Not stated")),
    el("h3", {}, "Source"),
    el("p", {},
      s.official_url
        ? el("a", { href: s.official_url, target: "_blank", rel: "noopener noreferrer" }, "Official page")
        : "Official page not known",
      s.pdf_file ? ` · Guidelines PDF (${s.pdf_file})` : ""),
    s.last_checked
      ? el("p", { class: "muted" }, `Checked on ${fmtDate(s.last_checked)} by ${s.checked_by}.`)
      : el("p", { class: "muted" }, "Not checked yet."),
    s.out_of_date
      ? el("p", { class: "notice" }, "May be out of date: checked more than 90 days ago. Confirm on the official page.")
      : null,
    el("p", { class: "muted small" },
      "This is a summary, not an official decision. The department decides who receives the scheme."),
  ));
  const askButton = el("button", { type: "button", class: "secondary" }, "Ask about this scheme");
  askButton.addEventListener("click", () => {
    setChatScheme({ id: s.id, name: s.name });
    $("detail").close();
    $("chat-question").focus();
  });
  body.append(el("div", { class: "buttons" }, askButton));
  $("detail").showModal();
}

// ---------------------------------------------------------------- chat

function setChatScheme(scheme) {
  state.chatScheme = scheme;
  $("chat-scope").hidden = !scheme;
  $("chat-scope-text").textContent = scheme ? `Asking about: ${scheme.name}.` : "";
}

function safeLink(url, text) {
  // Links come from our own checked data; still, only web addresses become links.
  return /^https?:\/\//i.test(url)
    ? el("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, text || url)
    : el("span", {}, url);
}

function fmtIsoDate(iso) {
  return iso ? fmtDate(iso) : "date not recorded";
}

// A passage shown word for word, with its scheme and official link (no page numbers).
function passageBlock(src) {
  return el("div", { class: "source" },
    el("p", { class: "small" }, el("strong", {}, `${src.scheme_name} guidelines`), " · ",
      safeLink(src.official_url, "Official page")),
    el("blockquote", {}, src.text));
}

// How an AI answer cites a source: the scheme's name and its official link.
function citation(src) {
  return el("p", { class: "small" }, el("strong", {}, "Source: "), `${src.scheme_name} guidelines`, " · ",
    safeLink(src.official_url, "Official page"));
}

function chatEntry(question, r) {
  const parts = [el("p", { class: "chat-q" }, el("strong", {}, "You asked: "), question)];
  if (r.found && r.mode === "passages") {
    parts.push(el("p", { class: "chat-label" }, r.label));
    if (r.reason) parts.push(el("p", { class: "muted small" }, r.reason));
    parts.push(...r.sources.map(passageBlock));
  } else if (r.found) {
    parts.push(el("p", { class: "chat-a" }, r.answer));
    parts.push(el("p", { class: "muted small" }, "Written by AI from the official guidelines. Check the official page before you rely on it."));
    parts.push(...r.sources.map(citation));
  } else {
    parts.push(el("p", { class: "chat-a" }, r.answer));
    if (r.reason) parts.push(el("p", { class: "muted small" }, r.reason));
  }
  for (const c of r.conflicts || []) {
    parts.push(el("p", { class: "notice" },
      `The guidelines${c.pdf_date ? ` (dated ${fmtDate(c.pdf_date)})` : ""} give the ${c.topic} as ${c.pdf_says}, ` +
      `but our checked record for ${c.scheme_name} (checked ${fmtIsoDate(c.record_checked)}) says ${c.record_says}. ` +
      "Confirm on the official page: ", safeLink(c.official_url)));
  }
  for (const n of r.notes || []) parts.push(el("p", { class: "muted small" }, n));
  if (r.links?.length && !r.found) {
    parts.push(el("p", { class: "small" }, "Official page: ",
      ...r.links.flatMap((u, i) => (i ? [", ", safeLink(u)] : [safeLink(u)]))));
  }
  return el("article", { class: "chat-entry" }, ...parts);
}

async function askChat(e) {
  e.preventDefault();
  const status = $("chat-status");
  const box = $("chat-question");
  const question = box.value.trim();
  if (!state.code) { status.textContent = "Choose your home state first."; return; }
  if (!question) { status.textContent = "Type a question first."; return; }

  const body = { state: state.code, question }; // never the details form
  if (state.chatScheme) body.scheme_id = state.chatScheme.id;
  $("chat-send").disabled = true;
  status.textContent = "Searching the official documents…";
  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      status.textContent = typeof data.detail === "string" ? data.detail : "That question couldn't be sent. Please check it.";
      return;
    }
    status.textContent = "";
    box.value = "";
    $("chat-log").prepend(chatEntry(question, data));
  } catch {
    status.textContent = "Couldn't reach the server. Check your connection and try again.";
  } finally {
    $("chat-send").disabled = false;
  }
}

// ---------------------------------------------------------------- start

async function start() {
  for (const [value, label] of Object.entries(EDUCATION)) {
    $("edu-filter").append(el("option", { value }, label));
  }
  setUpDetailsForm();
  $("chat-form").addEventListener("submit", askChat);
  $("chat-scope-clear").addEventListener("click", () => setChatScheme(null));
  $("edu-filter").addEventListener("change", () => state.data && renderList());
  for (const r of document.querySelectorAll('input[name="level"]')) {
    r.addEventListener("change", () => state.data && renderList());
  }
  $("detail-close").addEventListener("click", () => $("detail").close());
  $("detail").addEventListener("click", (e) => {
    if (e.target === $("detail")) $("detail").close(); // click on the backdrop
  });

  await loadStates();
  state.map = initMap($("map"), $("map-notice"), selectState, state.statesByCode);

  const fromHash = location.hash.slice(1).toUpperCase();
  if (state.statesByCode[fromHash]) selectState(fromHash);
}

start();
