// "Look up definition" on the add-card form (spec F6). Asks OUR server, which validates,
// caches and calls the Free Dictionary API, then fills the back field for the user to edit.
// If the dictionary is down, the form keeps working; the user just types the answer.
"use strict";

document.addEventListener("DOMContentLoaded", () => {
  const box = document.querySelector("[data-lookup]");
  if (!box) return;

  const form = box.closest("form");
  const front = form.querySelector('[name="front"]');
  const back = form.querySelector('[name="back"]');
  const button = box.querySelector("[data-lookup-button]");
  const status = box.querySelector("[data-lookup-status]");

  const MESSAGES = {
    400: "Look up one word or a short phrase: letters, hyphens, apostrophes and spaces only.",
    429: "That's a lot of lookups. Please wait a minute.",
    503: "The dictionary is unavailable right now. You can still type the answer yourself.",
  };

  function say(text) {
    status.textContent = text; // textContent: dictionary text is untrusted, never HTML
  }

  function format(entry) {
    // e.g.  (adjective) lasting for a very short time. e.g. "fashions are ephemeral"
    const pos = entry.part_of_speech ? `(${entry.part_of_speech}) ` : "";
    const example = entry.example ? ` e.g. "${entry.example}"` : "";
    return `${pos}${entry.definition}${example}`;
  }

  button.addEventListener("click", async () => {
    const word = front.value.trim();
    if (!word) {
      say("Type a word in the front first.");
      front.focus();
      return;
    }

    button.disabled = true;
    say("Looking up…");
    try {
      const response = await fetch(`/api/dictionary/${encodeURIComponent(word)}`, {
        headers: { Accept: "application/json" },
      });
      if (response.status === 401) {
        window.location.assign("/login");
        return;
      }
      if (response.status === 404) {
        say(`No definition found for “${word}”.`);
        return;
      }
      if (!response.ok) {
        say(MESSAGES[response.status] || MESSAGES[503]);
        return;
      }

      const entry = await response.json();
      const text = format(entry);
      if (back.value.trim() && !window.confirm("Replace the answer you've written with the definition?")) {
        say("Kept your answer.");
        return;
      }
      back.value = text;
      say(`Definition from ${entry.source}. Edit it before saving if you like.`);
      back.focus();
    } catch {
      say(MESSAGES[503]);
    } finally {
      button.disabled = false;
    }
  });
});
