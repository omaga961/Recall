// Reviews-per-day bar chart, drawn as SVG by hand (no chart library; see DECISIONS D24).
// Data: GET /api/stats/daily?days=30 → {"days": [{"date": "2026-11-02", "reviews": 3}, ...]}
// The server fills in zero days, so every date has a bar (zero-height when nothing happened).
"use strict";

(() => {
  const container = document.getElementById("daily-chart");
  if (!container) return;

  const SVG_NS = "http://www.w3.org/2000/svg";
  const WIDTH = 600;
  const HEIGHT = 160;
  const AXIS = 20; // room for the date labels underneath
  const GAP = 2;

  function svg(tag, attributes) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
    return node;
  }

  function shortDate(iso) {
    const [, month, day] = iso.split("-").map(Number);
    const names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    return `${names[month - 1]} ${day}`;
  }

  function showMessage(text) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = text;
    container.replaceChildren(p);
  }

  function draw(days) {
    const max = Math.max(1, ...days.map((d) => d.reviews));
    const total = days.reduce((sum, d) => sum + d.reviews, 0);
    const barWidth = WIDTH / days.length;
    const plotHeight = HEIGHT - AXIS;

    const chart = svg("svg", {
      viewBox: `0 0 ${WIDTH} ${HEIGHT}`,
      class: "chart-svg",
      role: "img",
      "aria-label": `Bar chart: ${total} reviews over the last ${days.length} days, at most ${max} in one day.`,
    });

    // Baseline, so zero days still read as "a day with nothing" rather than missing.
    chart.append(svg("line", { x1: 0, x2: WIDTH, y1: plotHeight, y2: plotHeight, class: "chart-axis" }));

    days.forEach((day, i) => {
      const height = (day.reviews / max) * (plotHeight - 4);
      const bar = svg("rect", {
        x: i * barWidth + GAP / 2,
        y: plotHeight - height,
        width: Math.max(1, barWidth - GAP),
        height,
        rx: 2,
        class: "chart-bar",
      });
      const tooltip = svg("title", {});
      tooltip.textContent = `${shortDate(day.date)}: ${day.reviews} ${day.reviews === 1 ? "review" : "reviews"}`;
      bar.append(tooltip);
      chart.append(bar);
    });

    for (const [index, anchor] of [[0, "start"], [days.length - 1, "end"]]) {
      const label = svg("text", {
        x: anchor === "start" ? 0 : WIDTH,
        y: HEIGHT - 4,
        "text-anchor": anchor,
        class: "chart-label",
      });
      label.textContent = shortDate(days[index].date);
      chart.append(label);
    }

    // The same numbers as a table, for screen readers (visually hidden).
    const table = document.createElement("table");
    table.className = "visually-hidden";
    const caption = document.createElement("caption");
    caption.textContent = "Reviews per day";
    table.append(caption);
    for (const day of days) {
      const row = table.insertRow();
      row.insertCell().textContent = day.date;
      row.insertCell().textContent = String(day.reviews);
    }

    container.replaceChildren(chart, table);
  }

  fetch(`/api/stats/daily?days=${container.dataset.days}`, { headers: { Accept: "application/json" } })
    .then((response) => {
      if (response.status === 401) {
        window.location.assign("/login");
        return null;
      }
      if (!response.ok) throw new Error(String(response.status));
      return response.json();
    })
    .then((data) => {
      if (data) draw(data.days);
    })
    .catch(() => showMessage("Couldn't load the chart right now."));
})();
