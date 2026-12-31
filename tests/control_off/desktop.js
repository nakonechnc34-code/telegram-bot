// OFF staging only. Keep the existing desktop table, filters and dialog.
// Never fall back to legacy credentials, guest detail, evidence or writes.
async function ordinaryRead(path, body) {
  const operation = { "checks/registry": "registry", "checks/report": "report" }[path];
  if (!controlPortal || !operation) throw Error("Недоступно");
  const response = await fetch("/api/portal/control/" + operation, {
    method: "POST", credentials: "same-origin", cache: "no-store",
    headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)
  });
  const result = await response.json();
  if (!response.ok) throw Error(result.error || "Недоступно");
  if (operation === "report") return {report: result};
  return {...result, checks: result.checks.map(row => ({...row, restaurant_name: row.restaurant}))};
}
if (controlPortal && desktopWorkspace()) {
  for (const button of document.querySelectorAll("aside button")) {
    button.hidden = !["checks", "logout"].includes(button.id);
  }
  $("app").hidden = false;
  openChecks();
}
