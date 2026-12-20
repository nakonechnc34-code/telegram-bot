/* Presentation only. No account data, navigation or session changes. */
(() => {
  "use strict";
  const config = document.querySelector('meta[name="wokker-desktop-holiday"]');
  if (location.pathname !== "/" || !config) return;
  const root = document.documentElement;
  const desktop = matchMedia("(min-width: 850px) and (hover: hover) and (pointer: fine)");
  const lease = 65_000;
  const refreshAfter = 45_000;
  const greeting = "С наступающим Новым годом!";
  const thanks = "Спасибо за вашу работу";
  const svgNS = "http://www.w3.org/2000/svg";
  let anchor = 0, serverNow = 0, begins = 0, ends = 0;
  let timer = 0, pending = false, art = null;

  function element(tag, classes, value) {
    const node = document.createElement(tag);
    node.className = classes;
    if (value) node.textContent = value;
    return node;
  }
  function star() {
    const node = document.createElementNS(svgNS, "svg");
    node.setAttribute("viewBox", "0 0 16 16");
    node.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(svgNS, "path");
    path.setAttribute("fill", "currentColor");
    path.setAttribute("d", "M8 0c.8 5 2.4 6.7 8 8-5.6 1.3-7.2 3-8 8-.8-5-2.4-6.7-8-8 5.6-1.3 7.2-3 8-8");
    node.append(path);
    return node;
  }
  function at(node, x, y, angle, phase, tempo) {
    node.style.setProperty("--x", x + "%");
    node.style.setProperty("--y", y + "%");
    if (angle !== undefined) node.style.setProperty("--angle", angle + "deg");
    if (phase !== undefined) node.style.setProperty("--phase", phase + "s");
    if (tempo !== undefined) node.style.setProperty("--tempo", tempo + "s");
    return node;
  }
  function snow(scene) {
    const layer = element("span", "desk-snow desk-snow-" + scene);
    layer.setAttribute("aria-hidden", "true");
    for (let i=0; i<64; i++) {
      const flake=element("i", "desk-flake " + (i%6===0 ? "desk-crystal" : "desk-dot"));
      flake.style.setProperty("--sx", (2+i*41.7%96)+"%");
      flake.style.setProperty("--size", (i%6===0 ? 12+i%5 : 4+i*7%6/1.6)+"px");
      flake.style.setProperty("--duration", (9+i*3%13)+"s");
      flake.style.setProperty("--delay", -(1+i*7.37%25)+"s");
      flake.style.setProperty("--drift", (i%2?1:-1)*(8+i*11%21)+"px");
      if (i%6===0) {
        const node=document.createElementNS(svgNS,"svg");
        node.setAttribute("viewBox","0 0 20 20");
        const lines=document.createElementNS(svgNS,"path");
        lines.setAttribute("d","M10 1v18 M2.2 5.5l15.6 9 M2.2 14.5l15.6-9 M7 3.8l3 2.2 3-2.2 M7 16.2l3-2.2 3 2.2 M3 9l2.5-1.6-.1-3 M17 11l-2.5 1.6.1 3 M3 11l2.5 1.6-.1 3 M17 9l-2.5-1.6-.1-3");
        node.append(lines);
        flake.append(node);
      }
      layer.append(flake);
    }
    document.body.prepend(layer);
    return layer;
  }
  function buildTree() {
    const scene = element("div", "desk-season-gifts");
    scene.setAttribute("aria-hidden", "true");
    const tree = element("span", "scene-tree");
    tree.append(element("i", "scene-star"));
    const bulbs = [[50,14],[42,23],[55,26],[61,28],[39,32],[48,34],[59,37],[34,39],[45,42],[54,45],[66,43],[30,46],[39,48],[66,62],[77,64],[24,68],[34,69],[48,70],[60,72],[69,74],[80,76],[22,80],[31,82],[43,81],[54,84],[66,84],[75,86],[49,89]];
    bulbs.forEach(([x, y], i) => tree.append(at(element("i", "scene-light"), x, y, 0,
      -(i * 197 % 600) / 100, 2.6 + (i * 67 % 220) / 100)));
    [[56,34,10],[62,44,5],[36,67,-9],[53,76,6],[72,83,8]].forEach(([x, y, angle]) =>
      tree.append(at(element("i", "scene-icicle"), x, y, angle)));
    const wire = document.createElementNS(svgNS, "svg");
    wire.setAttribute("viewBox", "0 0 100 100");
    wire.setAttribute("preserveAspectRatio", "none");
    wire.setAttribute("class", "scene-word-wire");
    [["M22 48 Q50 62 79 48", "#674624", ".58"], ["M22 47.8 Q50 61.8 79 47.8", "#e4b976", ".27"]]
      .forEach(([shape, color, width]) => {
        const path = document.createElementNS(svgNS, "path");
        path.setAttribute("d", shape);
        path.setAttribute("fill", "none");
        path.setAttribute("stroke", color);
        path.setAttribute("stroke-width", width);
        wire.append(path);
      });
    tree.append(wire);
    [[24,52,-10],[34.5,55,-7],[45,57,-3],[55.5,57,3],[66,55,7],[76.5,52,10]]
      .forEach(([x,y,angle], i) => tree.append(at(element("b", "scene-lantern", "WOKKER"[i]), x, y, angle, -i * .53)));
    [[38,42],[51,25],[65,72]].forEach(([x,y], i) => {
      const bauble = at(element("i", "scene-wokker-bauble"), x, y, 0, -i * .92);
      const smile = document.querySelector(".entry-smile")?.cloneNode(true);
      smile?.removeAttribute("class");
      if (smile) bauble.append(smile);
      tree.append(bauble);
    });
    scene.append(tree, element("span", "scene-boxes"));
    return scene;
  }
  function installArt() {
    const top = element("div", "top-holiday");
    top.setAttribute("aria-hidden", "true");
    top.append(element("span", "corner corner--left"), element("span", "corner corner--right"), element("span", "hanging"));
    document.body.prepend(top);
    const heading = element("p", "wokker-winter-greeting");
    heading.append(star(), element("span", "", greeting), star());
    document.getElementById("login")?.prepend(heading);
    const gift = element("div", "hall-gift");
    gift.append(element("span", "hall-gift-image"), element("p", "", thanks));
    document.querySelector("#entry .entry-catalog")?.append(gift);
    const message = element("aside", "desk-season");
    const copy = element("div", "");
    copy.append(element("strong", "", greeting), element("small", "", thanks));
    message.append(copy);
    document.getElementById("workspace")?.prepend(message);
    const tree = buildTree();
    document.getElementById("workdesk-news")?.append(tree);
    return [top, heading, gift, message, tree, snow("entry"), snow("home")];
  }

  function apply(now, start, stop) {
    const valid = Number.isSafeInteger(now) && now > 0 && Number.isSafeInteger(start) && start > 0
      && (stop === 0 || (Number.isSafeInteger(stop) && stop > start));
    serverNow = valid ? now : 0;
    begins = valid ? start : 0;
    ends = valid ? stop : 0;
    anchor = performance.now();
    sync();
  }
  function sync() {
    clearTimeout(timer);
    const elapsed = Math.max(0, performance.now() - anchor);
    const now = serverNow + elapsed;
    const active = desktop.matches && serverNow > 0 && elapsed < lease && now >= begins && (!ends || now < ends);
    if (active && !art) art = installArt();
    root.classList.toggle("desktop-holiday", active);
    root.classList.toggle("desktop-holiday-foreground", active && !document.hidden);
    if (!active && art) {
      art.forEach(node => node.remove());
      art = null;
    }
    const next = Math.min(lease - elapsed, begins > now ? begins - now : Infinity, ends > now ? ends - now : Infinity);
    if (desktop.matches && serverNow && next > 0 && (!ends || now < ends)) timer = setTimeout(sync, Math.ceil(next) + 1);
  }
  async function refresh() {
    if (!desktop.matches || document.hidden || pending) return;
    pending = true;
    try {
      const response = await fetch("/api/portal/desktop/vitrine", {credentials: "same-origin", cache: "no-store"});
      if (!response.ok) return;
      const data = await response.json();
      const window = data.window;
      if (Array.isArray(window) && window.length === 2) apply(data.serverNowMs, window[0], window[1] ?? 0);
      else apply(0, 0, 0);
    } catch {
      // The last policy's short lease expires naturally when offline.
    } finally {
      pending = false;
    }
  }

  apply(...config.content.split(",").map(Number));
  desktop.addEventListener("change", () => { sync(); if (desktop.matches) void refresh(); });
  document.addEventListener("visibilitychange", () => { sync(); void refresh(); });
  window.addEventListener("pageshow", (event) => { if (event.persisted) void refresh(); });
  setInterval(refresh, refreshAfter);
})();
