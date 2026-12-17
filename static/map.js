// Wires up the inline map SVG (static/india_map.svg, inserted by the server).
// The SVG's shapes are never redrawn, simplified or reordered here: this file
// only adds and removes the classes "hover" and "selected" and sets aria-pressed.

export function initMap(container, notice, onSelect, statesByCode) {
  const svg = container.querySelector("svg");
  if (!svg) {
    container.hidden = true;
    showNotice(notice, "The map file is missing, so only the state list is shown.");
    return { highlight() {} };
  }

  const coded = [...svg.querySelectorAll("[data-code]")];
  const byCode = {};
  for (const node of coded) (byCode[node.dataset.code] ||= []).push(node);

  const unknown = Object.keys(byCode).filter((c) => !statesByCode[c]);
  const missing = Object.keys(statesByCode).filter((c) => !byCode[c]);
  const problems = [];
  if (missing.length) {
    problems.push(`Not on the map: ${missing.map((c) => statesByCode[c].name).join(", ")}. Use the list below.`);
  }
  if (unknown.length) problems.push(`Unknown codes in the map file: ${unknown.join(", ")}.`);
  if (problems.length) showNotice(notice, problems.join(" "));

  const codeOf = (target) => {
    const node = target instanceof Element ? target.closest("[data-code]") : null;
    return node && svg.contains(node) && statesByCode[node.dataset.code] ? node.dataset.code : null;
  };

  let hovered = null;
  function setHover(code) {
    if (code === hovered) return;
    for (const node of byCode[hovered] || []) node.classList.remove("hover");
    for (const node of byCode[code] || []) node.classList.add("hover");
    hovered = code;
  }

  // One listener per coded element, not one on the whole SVG: phone browsers
  // send a tap to the nearest element with its own click listener, so a
  // single listener on <svg> would make taps land on the map with no state.
  for (const node of coded) {
    if (!statesByCode[node.dataset.code]) continue;
    node.addEventListener("click", () => onSelect(node.dataset.code));
  }
  svg.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" && e.key !== " ") return;
    const control = e.target instanceof Element ? e.target.closest(".control[data-code]") : null;
    if (!control) return;
    e.preventDefault(); // stop Space from scrolling the page
    onSelect(control.dataset.code);
  });
  // Hover only for a real mouse: touch screens send a fake mouseover after a
  // tap, which would leave a state looking hovered.
  svg.addEventListener("pointerover", (e) => {
    if (e.pointerType === "mouse") setHover(codeOf(e.target));
  });
  svg.addEventListener("pointerleave", () => setHover(null));

  return {
    highlight(code) {
      for (const node of coded) node.classList.toggle("selected", node.dataset.code === code);
      for (const control of svg.querySelectorAll(".control[data-code]")) {
        control.setAttribute("aria-pressed", String(control.dataset.code === code));
      }
    },
  };
}

function showNotice(el, text) {
  el.textContent = text;
  el.hidden = false;
}
