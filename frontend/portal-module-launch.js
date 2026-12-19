"use strict";
// The rendered URL is safe to copy. Only a form submitted here grants a module opening.
const launchDestinations = new Set(["/sales", "/sales/mobile", "/admin", "/schedule", "/timesheet", "/mobile/control", "/control/mobile"]);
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
