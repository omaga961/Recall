// The study session (spec F4). One page load, then everything runs on fetch():
//   GET  /api/decks/{id}/queue      → the cards due now (+ new ones), with interval previews
//   POST /api/cards/{id}/review     → grade one card; the server runs the scheduler
// All user text is written with textContent (never innerHTML), so card text can't run code.
"use strict";

(() => {
  const root = document.getElementById("study");
  if (!root) return;

  const deckId = root.dataset.deckId;
  const csrfToken = document.querySelector('meta[name="csrf-token"]').content;
  const GRADE_KEYS = { 1: "again", 2: "hard", 3: "good", 4: "easy" };
  const GRADE_LABELS = { again: "Again", hard: "Hard", good: "Good", easy: "Easy" };
  const RETRY_DELAY_MS = 1000;

  const el = (id) => document.getElementById(id);
  const ui = {
    left: el("study-left"),
    status: el("study-status"),
    card: el("study-card"),
    front: el("study-front"),
    hint: el("study-hint"),
    divider: el("study-divider"),
    back: el("study-back"),
    actions: el("study-actions"),
    reveal: el("study-reveal"),
    grades: el("grade-buttons"),
    gradeButtons: [...document.querySelectorAll(".grade")],
    error: el("study-error"),
    retry: el("study-retry"),
    summary: el("study-summary"),
    summaryTitle: el("summary-title"),
    summaryText: el("summary-text"),
  };

  const session = {
    queue: [], // cards still to show; "Again" pushes a card back onto the end
    current: null,
    revealed: false,
    busy: false, // a review request is in flight: ignore further grading
    pendingGrade: null, // what to resend when the user presses "Try again"
    reviewed: 0,
    goodOrEasy: 0,
    startedAt: Date.now(),
  };

  // ---- Helpers -----------------------------------------------------------------------------

  function setStatus(message) {
    ui.status.textContent = message;
    ui.status.hidden = !message;
  }

  function show(element, visible) {
    element.hidden = !visible;
  }

  function formatInterval(days) {
    return `${days}d`;
  }

  function daysBetween(fromIso, toIso) {
    const ms = Date.parse(`${toIso}T00:00:00Z`) - Date.parse(`${fromIso}T00:00:00Z`);
    return Math.round(ms / 86_400_000);
  }

  async function api(method, url, body) {
    const options = { method, headers: { Accept: "application/json" } };
    if (body !== undefined) {
      options.headers["Content-Type"] = "application/json";
      options.headers["X-CSRF-Token"] = csrfToken; // without it the server answers 403
      options.body = JSON.stringify(body);
    }
    const response = await fetch(url, options);
    let data = null;
    try {
      data = await response.json();
    } catch {
      // A non-JSON answer (e.g. a proxy error page): treat it like a server error.
    }
    return { status: response.status, data };
  }

  function updateLeft() {
    const remaining = session.queue.length + (session.current ? 1 : 0);
    ui.left.textContent = remaining ? `${remaining} left` : "";
  }

  // ---- Loading -------------------------------------------------------------------------------

  async function load() {
    let result;
    try {
      result = await api("GET", `/api/decks/${deckId}/queue`);
    } catch {
      setStatus("Couldn't load your cards. Check your connection and reload the page.");
      return;
    }
    if (result.status === 401) return goToLogin();
    if (result.status === 404) {
      setStatus("This deck no longer exists.");
      return;
    }
    if (result.status !== 200 || !result.data) {
      setStatus("Couldn't load your cards. Please reload the page.");
      return;
    }

    const { cards, today, next_due_on: nextDue } = result.data;
    if (cards.length === 0) {
      if (nextDue) {
        const days = daysBetween(today, nextDue);
        setStatus(`All done for today 🎉. Next card due in ${days} ${days === 1 ? "day" : "days"}.`);
      } else {
        setStatus("Nothing to study here yet. Add some cards to this deck first.");
      }
      return;
    }
    session.queue = cards;
    setStatus("");
    next();
  }

  // ---- Showing cards ------------------------------------------------------------------------

  function next() {
    session.current = session.queue.shift() || null;
    session.revealed = false;
    session.pendingGrade = null;
    show(ui.error, false);
    if (!session.current) return finish();

    const card = session.current;
    ui.front.textContent = card.front;
    ui.back.textContent = ""; // filled in on reveal, so the live region announces it
    ui.hint.textContent = card.hint ? `Hint: ${card.hint}` : "";
    show(ui.hint, Boolean(card.hint));
    show(ui.divider, false);
    show(ui.card, true);
    show(ui.actions, true);
    show(ui.reveal, true);
    show(ui.grades, false);
    for (const button of ui.gradeButtons) {
      const grade = button.dataset.grade;
      button.textContent = `${GRADE_LABELS[grade]} · ${formatInterval(card.preview[grade])}`;
      button.setAttribute("aria-keyshortcuts", button.dataset.key);
      button.disabled = false;
    }
    updateLeft();
    ui.reveal.focus();
  }

  function reveal() {
    if (!session.current || session.revealed) return;
    session.revealed = true;
    show(ui.divider, true);
    ui.back.textContent = session.current.back; // aria-live: screen readers announce it
    show(ui.reveal, false);
    show(ui.grades, true);
    ui.gradeButtons[2].focus(); // "Good" is the most common answer
  }

  // ---- Grading -------------------------------------------------------------------------------

  async function grade(name, attempt = 1) {
    if (!session.current || !session.revealed || (session.busy && attempt === 1)) return;
    const card = session.current;
    session.busy = true;
    session.pendingGrade = name;
    setButtonsDisabled(true);

    let result;
    try {
      result = await api("POST", `/api/cards/${card.id}/review`, {
        grade: name,
        card_version: card.version,
      });
    } catch {
      result = { status: 0, data: null }; // network down
    }

    if (result.status === 200) {
      session.busy = false;
      setStatus("");
      session.reviewed += 1;
      if (name === "good" || name === "easy") session.goodOrEasy += 1;
      if (name === "again") {
        // Seen again later in this session; the server already scheduled it for tomorrow.
        // Keep the NEW version, or the second grading would be rejected as stale (409).
        session.queue.push({
          ...card,
          version: result.data.version,
          is_new: false,
          preview: result.data.preview,
        });
      }
      return next();
    }

    if (result.status === 401) return goToLogin();
    if (result.status === 409 || result.status === 404) {
      session.busy = false;
      setStatus(
        result.status === 409
          ? "This card changed in another tab. It was skipped."
          : "This card no longer exists. It was skipped.",
      );
      return next();
    }

    if ((result.status === 0 || result.status >= 500) && attempt === 1) {
      setStatus("Couldn't save, retrying…");
      await new Promise((resolve) => setTimeout(resolve, RETRY_DELAY_MS));
      return grade(name, 2);
    }

    // Still failing: say so, keep the card on screen, nothing is lost.
    session.busy = false;
    setStatus("Couldn't save your answer. Check your connection, then try again.");
    show(ui.error, true);
    setButtonsDisabled(false);
    ui.retry.focus();
  }

  function setButtonsDisabled(disabled) {
    for (const button of ui.gradeButtons) button.disabled = disabled;
  }

  // ---- The end -------------------------------------------------------------------------------

  function finish() {
    show(ui.card, false);
    show(ui.actions, false);
    updateLeft();
    const seconds = Math.round((Date.now() - session.startedAt) / 1000);
    const minutes = Math.floor(seconds / 60);
    const time = `${minutes}:${String(seconds % 60).padStart(2, "0")}`;
    const percent = session.reviewed ? Math.round((100 * session.goodOrEasy) / session.reviewed) : 0;
    ui.summaryTitle.textContent = "Session complete 🎉";
    ui.summaryText.textContent =
      `You reviewed ${session.reviewed} ${session.reviewed === 1 ? "card" : "cards"} in ${time}. ` +
      `${percent}% were Good or Easy.`;
    show(ui.summary, true);
    ui.summary.focus();
  }

  function goToLogin() {
    window.location.assign("/login");
  }

  // ---- Wiring --------------------------------------------------------------------------------

  ui.reveal.addEventListener("click", reveal);
  for (const button of ui.gradeButtons) {
    button.addEventListener("click", () => grade(button.dataset.grade));
  }
  ui.retry.addEventListener("click", () => {
    if (session.pendingGrade) grade(session.pendingGrade);
  });

  document.addEventListener("keydown", (event) => {
    // Never steal keys while the user types in a field, or uses a shortcut like Ctrl+1.
    const target = event.target;
    const typing =
      target instanceof HTMLElement &&
      (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName));
    if (typing || event.ctrlKey || event.metaKey || event.altKey || event.repeat) return;

    if (event.code === "Space" && session.current) {
      // While a card is on screen, Space only ever means "show answer". After the reveal,
      // focus sits on the Good button, and the browser's default "Space clicks the focused
      // button" would silently grade the card on a double-tap. Found in the P16 browser pass.
      event.preventDefault(); // also stops the page from scrolling
      if (!session.revealed) reveal();
    } else if (GRADE_KEYS[event.key] && session.revealed) {
      event.preventDefault();
      grade(GRADE_KEYS[event.key]);
    }
  });

  load();
})();
