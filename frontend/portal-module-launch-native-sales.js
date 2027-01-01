"use strict";
// Sales is a scoped, read-only GET: the server checks the current native session
// and live restaurant scope on every read. Do not convert it to a navigation
// POST (no-referrer can produce Origin:null in Chromium/Yandex). Other module
// launch behavior is unchanged.
const launchDestinations = new Set(["/admin", "/schedule", "/timesheet", "/mobile/control", "/control/mobile"]);
document.addEventListener("click", event => {
  const link = event.target.closest("a[href]");
  if (!link || event.defaultPrevented || event.button !== 0 || event.altKey || event.shiftKey) return;
  const destination = link.getAttribute("href");
  if (!launchDestinations.has(destination)) return;
  event.preventDefault();
  const form = document.createElement("form");
  form.hidden = true;
  form.method = "POST";
  form.action = "/api/portal/launch";
  if (event.ctrlKey || event.metaKey) form.target = "_blank";
  const input = document.createElement("input");
  input.type = "hidden";
  input.name = "destination";
  input.value = destination;
  form.append(input);
  document.body.append(form);
  form.submit();
  // Keep the submitted form connected until navigation starts, including Safari.
});
