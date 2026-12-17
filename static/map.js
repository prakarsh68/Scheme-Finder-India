// Draws the clickable map from /api/map. Works with mouse, touch and keyboard.
// All shapes come from the checked map file; nothing is drawn by hand here.

const SVG_NS = "http://www.w3.org/2000/svg";

export async function initMap(container, notice, onSelect, statesByCode) {
  let data;
  try {
    const res = await fetch("/api/map");
    data = await res.json();
  } catch {
    data = { available: false, message: "The map could not be loaded. Use the list below." };
  }

  if (!data.available) {
    container.hidden = true;
    showNotice(notice, data.message);
    return { highlight() {} };
  }

  const problems = [];
  if (data.missing.length) {
    const names = data.missing.map((c) => statesByCode[c]?.name || c);
    problems.push(`Not on the map: ${names.join(", ")}. Use the list below for these.`);
  }
  if (data.unmatched.length) {
    problems.push(`Shapes in the map file that were not recognised: ${data.unmatched.join(", ")}.`);
  }
  if (problems.length) showNotice(notice, problems.join(" "));

  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", data.viewBox);
  svg.setAttribute("role", "group");
  svg.setAttribute("aria-label", "Map of India. Select a state or territory.");

  const paths = {};
  for (const shape of data.shapes) {
    const state = statesByCode[shape.code];
    const p = document.createElementNS(SVG_NS, "path");
    p.setAttribute("d", shape.d);
    p.setAttribute("tabindex", "0");
    p.setAttribute("role", "button");
    p.setAttribute("aria-pressed", "false");
    p.setAttribute("aria-label", shape.name);
    p.dataset.code = shape.code;
    if (state?.state_schemes_added) p.classList.add("has-state-schemes");

    const title = document.createElementNS(SVG_NS, "title");
    title.textContent = shape.name;
    p.appendChild(title);

    p.addEventListener("click", () => onSelect(shape.code));
    p.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        onSelect(shape.code);
      }
    });
    svg.appendChild(p);
    paths[shape.code] = p;
  }

  container.replaceChildren(svg);
  const legend = document.createElement("p");
  legend.className = "map-legend";
  const swatch = document.createElement("span");
  swatch.className = "swatch";
  legend.append(swatch, " State schemes added");
  container.appendChild(legend);

  return {
    highlight(code) {
      for (const [c, p] of Object.entries(paths)) {
        const on = c === code;
        p.classList.toggle("selected", on);
        p.setAttribute("aria-pressed", String(on));
      }
      const p = paths[code];
      if (p) {
        // Draw the selected shape last so its outline is not hidden.
        const hadFocus = document.activeElement === p;
        svg.appendChild(p);
        if (hadFocus) p.focus();
      }
    },
  };
}

function showNotice(el, text) {
  el.textContent = text;
  el.hidden = false;
}
