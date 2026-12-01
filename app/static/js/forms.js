// Small progressive enhancements for forms. Every form still works with JavaScript off.
"use strict";

document.addEventListener("DOMContentLoaded", () => {
  // Preselect the browser's time zone in the register form, if it's one we offer.
  const zoneSelect = document.querySelector("select[data-detect-timezone]");
  if (zoneSelect) {
    try {
      const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
      if ([...zoneSelect.options].some((option) => option.value === zone)) {
        zoneSelect.value = zone;
      }
    } catch {
      // Very old browsers: keep the server's default (UTC).
    }
  }

  // Ask before destructive actions. Without JavaScript the form simply submits.
  for (const form of document.querySelectorAll("form[data-confirm]")) {
    form.addEventListener("submit", (event) => {
      if (!window.confirm(form.dataset.confirm)) {
        event.preventDefault();
      }
    });
  }

  // Disable submit buttons once a form is sent, so a double-click can't submit it twice.
  for (const form of document.querySelectorAll("form[data-disable-on-submit]")) {
    form.addEventListener("submit", () => {
      for (const button of form.querySelectorAll('button[type="submit"]')) {
        button.disabled = true;
      }
    });
  }
});
