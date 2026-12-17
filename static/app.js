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

const $ = (id) => document.getElementById(id);
const state = { code: "", data: null, statesByCode: {}, map: null };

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

function fmtIncome(v) {
  if (v === "any") return "No limit";
  if (v === null) return UNKNOWN;
  return `Family income up to ${fmtRupees(v)} a year`;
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
  note.textContent = `State schemes for ${data.state_name} not added yet. Showing central schemes.`;
  $("filters").hidden = false;
  renderList();
}

// ---------------------------------------------------------------- list

function currentFilters() {
  return {
    level: document.querySelector('input[name="level"]:checked').value,
    edu: $("edu-filter").value,
  };
}

function renderList() {
  const list = $("scheme-list");
  const empty = $("schemes-empty");
  const all = state.data.schemes;
  const { level, edu } = currentFilters();

  // Schemes whose education rule is unknown stay in the list, since they may apply.
  const shown = all.filter(
    (s) =>
      (level === "all" || s.level === level) &&
      (!edu || s.education === "any" || s.education === null || s.education.includes(edu)),
  );

  list.replaceChildren(...shown.map(schemeCard));
  $("schemes-count").textContent = all.length ? `Showing ${shown.length} of ${all.length} schemes` : "";
  empty.hidden = shown.length > 0;
  empty.textContent = all.length
    ? "No schemes match these filters."
    : "No checked schemes have been added for this state yet.";
}

function schemeCard(s) {
  const levelLabel = s.level === "central" ? "Central" : state.data.state_name;
  const status = el("span", { class: `availability ${s.availability}` }, availabilityText(s));
  const button = el(
    "button",
    { type: "button", class: "scheme-card", dataset: { id: s.id } },
    el("span", { class: "card-top" },
      el("span", { class: "card-name" }, s.name),
      el("span", { class: `badge ${s.level}` }, levelLabel)),
    el("span", { class: "card-summary" }, s.summary),
    el("span", { class: "card-meta" }, status,
      s.out_of_date ? el("span", { class: "stale" }, "May be out of date") : null),
  );
  button.addEventListener("click", () => openDetail(s.id));
  return el("li", {}, button);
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
    ["Income", fmtIncome(s.income_max)],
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
    el("p", { class: "muted" }, s.department),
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
      el("a", { href: s.official_url, target: "_blank", rel: "noopener noreferrer" }, "Official page"),
      s.pdf_file
        ? ` · Guidelines PDF (${s.pdf_file})${s.source_pages.length ? `, page${s.source_pages.length > 1 ? "s" : ""} ${s.source_pages.join(", ")}` : ""}`
        : ""),
    el("p", { class: "muted" }, `Checked on ${fmtDate(s.last_checked)} by ${s.checked_by}.`),
    s.out_of_date
      ? el("p", { class: "notice" }, "May be out of date: checked more than 90 days ago. Confirm on the official page.")
      : null,
    el("p", { class: "muted small" },
      "This is a summary, not an official decision. The department decides who receives the scheme."),
  ));
  $("detail").showModal();
}

// ---------------------------------------------------------------- start

async function start() {
  for (const [value, label] of Object.entries(EDUCATION)) {
    $("edu-filter").append(el("option", { value }, label));
  }
  $("edu-filter").addEventListener("change", () => state.data && renderList());
  for (const r of document.querySelectorAll('input[name="level"]')) {
    r.addEventListener("change", () => state.data && renderList());
  }
  $("detail-close").addEventListener("click", () => $("detail").close());
  $("detail").addEventListener("click", (e) => {
    if (e.target === $("detail")) $("detail").close(); // click on the backdrop
  });

  await loadStates();
  state.map = await initMap($("map"), $("map-notice"), selectState, state.statesByCode);

  const fromHash = location.hash.slice(1).toUpperCase();
  if (state.statesByCode[fromHash]) selectState(fromHash);
}

start();
