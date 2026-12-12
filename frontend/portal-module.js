"use strict";
// A consumed browser entry must not reappear from a document restored by Back/Forward.
addEventListener("pagehide", () => { document.documentElement.classList.add("portal-history-hidden"); }, true);
addEventListener("pageshow", event => {
  if (!event.persisted) return;
  event.stopImmediatePropagation();
  location.replace("/");
}, true);
