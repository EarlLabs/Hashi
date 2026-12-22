/* Overview diagram. Keep the approved geometry in SVG coordinates, so a
 * camera move never edits the fleet. Jinja owns all text and destinations.
 * Each mounted SVG owns its handlers, resize observer and animation frame. */
(() => {
  const regions = Intl.DisplayNames && new Intl.DisplayNames(["en"], {
    type: "region", fallback: "none"
  });

  function countries(root) {
    // Exit labels are free text. Only expand a recognized two-letter code.
    for (const el of root.querySelectorAll("[data-flag], [data-country]")) {
      const code = (el.dataset.flag || el.dataset.country || "").trim().toUpperCase();
      if (!/^[A-Z]{2}$/.test(code)) continue;
      const name = regions?.of(code);
      if (!name) continue;
      const flag = String.fromCodePoint(...Array.from(code, c => 127397 + c.charCodeAt(0)));
      el.textContent = el.hasAttribute("data-flag") ? flag : flag + " " + name;
    }
  }

  function selection(fleet) {
    const key = fleet.querySelector("#fleet-selection").value;
    for (const el of fleet.querySelectorAll("[data-selection]")) {
      const active = el.dataset.selection === key;
      if (active) el.setAttribute("aria-current", "true");
      else el.removeAttribute("aria-current");
      el.classList.toggle("selected", active);
    }
    for (const line of fleet.querySelectorAll("[data-access]")) {
      line.classList.toggle("selected", line.dataset.access === key);
    }
    if (key?.startsWith("user-")) fleet.dataset.personSelected = "";
    else delete fleet.dataset.personSelected;
    countries(fleet.querySelector("#inspect"));
  }

  function mount(map) {
    const fleet = map.closest("#fleet");
    const find = selector => fleet.querySelector(selector);
    const nodes = [...map.querySelectorAll("[data-node]")];
    const entries = nodes.filter(el => el.hasAttribute("data-entry"));
    const panel = map.querySelector('[data-node="admin-service"]');
    const client = nodes.find(el => el.dataset.node === "clients");
    const people = nodes.filter(el => el.dataset.person !== undefined);
    const access = [...map.querySelectorAll("[data-access]")];
    const ends = nodes.filter(el => el !== client && el !== panel && !entries.includes(el) && !people.includes(el));
    const edges = [...map.querySelectorAll("[data-edge]")];
    const leafKeys = new Set(ends.map(el => el.dataset.node));
    // Ports and the monitor have their own focus and click targets. Their
    // positions always come from the machine, including while dragging.
    const positioned = map.querySelectorAll("[data-node], [data-connect], [data-attached]");
    const lanes = new Map();
    for (const edge of edges) {
      const group = edge.dataset.from + "/" + edge.dataset.to;
      if (!lanes.has(group)) lanes.set(group, []);
      lanes.get(group).push(edge);
    }
    const tip = find("#deviceTip");
    const world = find("#mapWorld");
    const camera = {x: 0, y: 0, k: 1};
    // The sheet inside #fleet is replaced when users or the fleet change. Keep the
    // arrangement on the element that stays, so machines do not jump back.
    const saved = fleet.arrangement ||= new Map();
    // The machines are laid out in the first base units. Users only extend the height.
    let width, height, base, narrow, pos, drag, pinch, frame, nameWidth;
    const nameEnds = new Map();
    // HTMX restores class, width and height on matching IDs during settle.
    // This flag belongs only to the mounted SVG and survives that restoration.
    fleet.dataset.graphReady = "";
    find(".fleet-list").open = false;
    selection(fleet);
    countries(map);

    function defaults() {
      const rows = Math.max(2, ends.length, entries.length);
      const positions = new Map();
      const place = (el, x, y) => positions.set(el.dataset.node, {x, y});
      if (narrow) {
        const offset = Math.max(1, Math.ceil(entries.length / 2)) * 175;
        height = 171 + offset + Math.ceil(rows / 2) * 175;
        if (client) place(client, width / 2, 62);
        entries.forEach((el, i) => place(el, width * (entries.length === 1 ? .5 : i % 2 ? .74 : .26),
          212 + Math.floor(i / 2) * 175));
        ends.forEach((el, i) => place(el, width * (i % 2 ? .74 : .26),
          (entries.length ? 210 + offset : 212) + Math.floor(i / 2) * 175));
        if (panel) {
          if (entries.length === 1 || (!entries.length && ends.length <= 1)) {
            place(panel, width * .22, 208);
            const neighbor = entries[0] || ends[0];
            if (neighbor) place(neighbor, width * .74, 212);
          } else {
            // Both columns are occupied. Give the service a row of its own.
            place(panel, width / 2, Math.max(...[...positions.values()].map(p => p.y)) + 175);
            height = positions.get(panel.dataset.node).y + 145;
          }
        }
      } else {
        const top = panel && entries.length > 1 ? 145 : 0;
        height = Math.max(385, rows * 155 + 75) + top;
        if (client) place(client, width * .15, height * .50);
        if (panel) place(panel, width * .48, 74);
        entries.forEach((el, i) => place(el, width * .47, top + (height - top) * (i + .5) / entries.length));
        ends.forEach((el, i) => place(el, width * .83, height * (i + .58) / (rows + .16)));
      }
      base = height;
      if (people.length) placePeople(place);
      return positions;
    }

    // Wide, users take the side Clients had. On a phone they go below the machines.
    function placePeople(place) {
      const pitch = narrow ? 44 : 38;
      const pair = narrow || (width >= 760 && people.length * pitch > base - 60);
      const columns = !pair ? [Math.max(78, width * .15)]
        : narrow ? [width * .26, width * .76] : [78, width * .27];
      const rows = Math.ceil(people.length / columns.length);
      const top = narrow ? base + 20 : Math.max(30, (base - rows * pitch) / 2 + pitch / 2);
      // A name starts 48 units left of its icon's place and stops short of the next
      // column, or of the edge on a phone.
      nameWidth = !pair ? width * .3 - 30
        : Math.min(columns[1] - columns[0] - 32, narrow ? width - columns[1] + 40 : Infinity);
      people.forEach((el, i) => place(el, columns[Math.floor(i / rows)], top + i % rows * pitch));
      height = Math.max(base, top + rows * pitch + (narrow ? 40 : 20));
    }

    function accessWire(line) {
      const a = pos.get(line.dataset.access), b = pos.get(line.dataset.to);
      if (narrow) {
        const y = b.y + 84, my = (a.y + y) / 2;
        const x = a.x - 59;
        line.setAttribute("d", `M${x} ${a.y - 14} C${x} ${my} ${b.x} ${my} ${b.x} ${y}`);
        return;
      }
      const side = b.x < a.x ? -1 : 1;
      const x = a.x + (side < 0 ? -70 : nameEnds.get(line.dataset.access) ?? 70), ex = b.x - side * 48, mx = (x + ex) / 2;
      line.setAttribute("d", `M${x} ${a.y} C${mx} ${a.y} ${mx} ${b.y - 9} ${ex} ${b.y - 9}`);
    }

    // Keep the approved midpoint when clear. A long wire can cross entire
    // rows on a phone, so try the gap above its destination before moving
    // further along the wire. Reserve each badge for the remaining legs.
    function badge(x, y, b, placed) {
      const clamp = n => Math.max(55, Math.min(width - 55, n));
      const clear = p => !placed.some(q => Math.abs(q.x - p.x) < 108 && Math.abs(q.y - p.y) < 24)
        && ![...pos.values()].some(q => Math.abs(q.x - p.x) < 120
          && p.y > q.y - 54 && p.y < q.y + (q === pos.get("clients") ? 79 : 94));
      const middle = {x: clamp(x), y};
      if (!narrow) return {x, y};
      if (clear(middle)) return middle;
      const below = {x: middle.x, y: y + 6};
      if (clear(below)) return below;
      const near = {x: clamp(b.x), y: b.y - 76};
      if (clear(near)) return near;
      const candidates = [];
      for (const point of pos.values()) {
        for (const level of [point.y - 76, point.y + 95]) {
          if (level < 12 || level > height - 12) continue;
          for (const col of [middle.x, near.x, width * .26, width * .74, width / 2]) {
            candidates.push({x: clamp(col), y: level});
          }
        }
      }
      const distance = p => Math.hypot(p.x - x, p.y - y);
      return candidates.sort((p, q) => distance(p) - distance(q)).find(clear) || middle;
    }

    function directWire(a, b, lane, placed) {
      if (narrow) {
        const side = b.x < width / 2 ? -1 : 1;
        const gutter = (side < 0 ? 14 : width - 14) + lane * 5;
        const y = b.y - 55 + lane * 9;
        return {
          path: `M${a.x + side * 48} ${a.y + 24} Q${gutter} ${a.y + 30} ${gutter} ${a.y + 66}
                 L${gutter} ${y - 18} Q${gutter} ${y} ${b.x} ${y} L${b.x} ${b.y - 39}`,
          label: badge(b.x + side * 36, y + 3, b, placed),
        };
      }
      const clear = y => entries.every(entry => Math.abs(pos.get(entry.dataset.node).y - y) >= 63);
      const target = b.y - 9;
      const levels = [target, 16, height - 16];
      for (const entry of entries) {
        const y = pos.get(entry.dataset.node).y;
        levels.push(y - 71, y + 71);
      }
      const crossing = levels.filter(y => y >= 16 && y <= height - 16 && clear(y))
        .sort((x, y) => Math.abs(x - target) - Math.abs(y - target))[0] ?? target;
      const direction = b.x < a.x ? -1 : 1;
      const left = a.x + (b.x - a.x) * .22;
      const right = a.x + (b.x - a.x) * .83;
      const start = a.y + (crossing < a.y ? -21 : 18);
      const y = crossing + lane * 6;
      return {
        path: `M${a.x + direction * 39} ${start} C${left} ${start} ${left} ${y} ${left + direction * 20} ${y}
               L${right} ${y} Q${right + direction * 21} ${y} ${b.x - direction * 47} ${target}`,
        label: {x: left + (right - left) * .23, y: y - 12 + lane * 18},
      };
    }

    function wire(edge, lane, placed) {
      const {from, to} = edge.dataset;
      let a = pos.get(from), b = pos.get(to);
      // A broken pair has one known end. Draw a short stub to the missing end.
      if (!a) a = {x: b.x - 170, y: b.y};
      if (!b) b = {x: a.x + 170, y: a.y};
      const dx = b.x - a.x, dy = b.y - a.y;
      const vertical = Math.abs(dy) > Math.abs(dx) * 1.15;
      const sx = vertical ? a.x : a.x + Math.sign(dx) * 54;
      const ex = vertical ? b.x : b.x - Math.sign(dx) * 48;
      const sourceBottom = narrow && from !== "clients" ? 90 : 69;
      const sy = vertical ? a.y + (dy > 0 ? sourceBottom : -43) : a.y - 9;
      const ey = vertical ? b.y + (dy > 0 ? -45 : 68) : b.y - 9;
      const mx = (sx + ex) / 2, my = (sy + ey) / 2;
      const ordinary = vertical
        ? `M${sx} ${sy} C${sx} ${my} ${ex} ${my} ${ex} ${ey}`
        : `M${sx} ${sy} C${mx} ${sy + 1} ${mx + 2} ${ey - 1} ${ex} ${ey}`;
      const lx = mx + (vertical && narrow ? (from === "clients" ? 55 : Math.sign(dx) * 18) : 0);
      const ly = my - (vertical && from === "clients" && narrow ? 0 : 10) + lane * 24;
      const {path, label} = from === "clients" && entries.length && leafKeys.has(to)
        ? directWire(a, b, lane, placed)
        : {path: ordinary, label: badge(lx, ly, b, placed)};
      for (const line of edge.querySelectorAll("path")) line.setAttribute("d", path);
      placed.push(label);
      edge.querySelector("g").setAttribute("transform", `translate(${label.x} ${label.y})`);
    }

    function draw() {
      const placed = [];
      access.forEach(accessWire);
      for (const group of lanes.values()) {
        group.forEach((edge, i) => wire(edge, i - (group.length - 1) / 2, placed));
      }
      for (const node of positioned) {
        const {x, y} = pos.get(node.dataset.node || node.dataset.connect || node.dataset.attached);
        node.setAttribute("transform", `translate(${x} ${y})`);
      }
    }

    // Keep long placement and host labels inside the approved hit areas.
    // The accessible name and the inspector always carry the full text.
    function sizeLabels() {
      if (!map.isConnected) return;
      for (const edge of edges) {
        const {protocol, port} = edge.querySelector("g").dataset;
        const text = edge.querySelector(".edge-label");
        const letters = Array.from(protocol);
        text.textContent = protocol + " · " + port;
        while (letters.length > 1 && text.getComputedTextLength() > 96) {
          letters.pop();
          text.textContent = letters.join("") + "… · " + port;
        }
      }
      for (const el of people) {
        const text = el.querySelector("text"), letters = Array.from(el.dataset.person);
        text.textContent = el.dataset.person;
        while (letters.length > 1 && text.getComputedTextLength() > nameWidth) {
          letters.pop();
          text.textContent = letters.join("") + "…";
        }
        const end = text.getComputedTextLength() - 42;
        nameEnds.set(el.dataset.node, end);
        el.querySelector("rect").setAttribute("width", Math.max(140, end + 74));
      }
      access.forEach(accessWire);
      for (const text of map.querySelectorAll(".graph-node:not(.person) text")) {
        text.removeAttribute("textLength");
        const limit = Math.min(160, width * .46);
        if (text.getComputedTextLength() > limit) {
          text.setAttribute("textLength", limit);
          text.setAttribute("lengthAdjust", "spacingAndGlyphs");
        }
      }
    }

    function resize() {
      if (!map.isConnected || width === map.clientWidth) return;
      cancelAnimationFrame(frame);
      tip.hidden = true;
      width = Math.max(250, map.clientWidth);
      narrow = width < 570;
      pos = defaults();
      for (const [id] of pos) {
        const point = saved.get(narrow + id);
        if (point) pos.set(id, {x: point.x * width, y: point.y * base});
      }
      map.setAttribute("viewBox", `0 0 ${width} ${height}`);
      map.setAttribute("height", height);
      draw();
      sizeLabels();
      updateCamera(0, 0, 1);
    }

    function updateCamera(x, y, k) {
      tip.hidden = true;
      Object.assign(camera, {x, y, k});
      world.setAttribute("transform", `translate(${x} ${y}) scale(${k})`);
      find("#zoomValue").textContent = Math.round(100 * k) + "%";
      find("#zoomOut").disabled = k <= .451;
      find("#zoomIn").disabled = k >= 2.499;
    }

    const screen = e => new DOMPoint(e.clientX, e.clientY).matrixTransform(map.getScreenCTM().inverse());
    const point = p => ({x: (p.x - camera.x) / camera.k, y: (p.y - camera.y) / camera.k});
    const center = () => ({x: width / 2, y: height / 2});
    function zoom(next, p = center(), anchor = point(p)) {
      const k = Math.min(2.5, Math.max(.45, next));
      updateCamera(p.x - anchor.x * k, p.y - anchor.y * k, k);
    }
    function fit() {
      const pts = [...pos.values()], xs = pts.map(p => p.x), ys = pts.map(p => p.y);
      const x = Math.min(...xs) - 78, y = Math.min(...ys) - 62;
      const w = Math.max(...xs) + 78 - x, h = Math.max(...ys) + 80 - y;
      const k = Math.min(1.3, width / w, height / h);
      updateCamera(width / 2 - (x + w / 2) * k, height / 2 - (y + h / 2) * k, k);
    }
    find("#zoomIn").onclick = () => zoom(camera.k * 1.25);
    find("#zoomOut").onclick = () => zoom(camera.k / 1.25);
    find("#fitMap").onclick = fit;
    find("#resetMap").onclick = () => {
      cancelAnimationFrame(frame);
      saved.clear();
      updateCamera(0, 0, 1);
      const before = pos, goal = defaults(), began = performance.now();
      const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
      pos = new Map();
      function animate(now) {
        const t = reduced ? 1 : Math.min(1, (now - began) / 250);
        const weight = 1 - Math.pow(1 - t, 3);
        for (const [id, p] of goal) {
          const start = before.get(id);
          pos.set(id, {x: start.x + (p.x - start.x) * weight, y: start.y + (p.y - start.y) * weight});
        }
        draw();
        if (t < 1) frame = requestAnimationFrame(animate);
      }
      animate(began);
    };

    function showTip(node) {
      tip.hidden = true;
      const template = node && document.getElementById("tip-" + node.dataset.node);
      if (!template) return;
      tip.replaceChildren(template.content.cloneNode(true));
      countries(tip);
      tip.hidden = false;
      const rect = node.getBoundingClientRect(), area = map.getBoundingClientRect();
      tip.style.left = Math.max(5, Math.min(rect.right - area.left + 8, area.width - tip.offsetWidth - 5)) + "px";
      tip.style.top = Math.max(5, Math.min(rect.top - area.top, area.height - tip.offsetHeight - 5)) + "px";
    }
    map.onpointerover = e => {
      if (e.pointerType === "mouse" && !drag) showTip(e.target.closest("[data-node]"));
    };
    map.onpointerout = e => {
      if (e.pointerType === "mouse" && !e.relatedTarget?.closest?.("[data-node]")) tip.hidden = true;
    };
    map.onfocusin = e => showTip(e.target.closest("[data-node]"));
    map.onfocusout = () => { tip.hidden = true; };
    map.onwheel = e => {
      // With users the details can sit below the screen, so a plain wheel scrolls to them.
      if (!e.ctrlKey && !e.metaKey && (people.length || !map.contains(document.activeElement))) return;
      e.preventDefault();
      zoom(camera.k * Math.exp(-e.deltaY * .0025), screen(e));
    };

    // With users a touch on the map may scroll the page. Keep one that starts on a machine:
    // touch-action on a link inside an SVG does not override the SVG's own value.
    map.addEventListener("touchstart", e => {
      const machine = e.target.closest("[data-node], [data-connect]");
      if (people.length && machine && !people.includes(machine)) e.preventDefault();
    }, {passive: false});
    const points = new Map();
    const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
    const middle = (a, b) => ({x: (a.x + b.x) / 2, y: (a.y + b.y) / 2});
    map.onpointerdown = e => {
      if (e.button !== 0 || points.size >= 2) return;
      cancelAnimationFrame(frame);
      e.preventDefault();
      tip.hidden = true;
      map.setPointerCapture(e.pointerId);
      const s = screen(e);
      points.set(e.pointerId, s);
      if (points.size === 2) {
        const [a, b] = points.values();
        pinch = {distance: Math.max(1, dist(a, b)), k: camera.k, world: point(middle(a, b))};
        drag?.item?.classList.remove("dragging");
        drag?.wire?.remove();
        drag = null;
        return;
      }
      const item = e.target.closest("[data-selection], [data-connect]");
      const id = item?.dataset.node;
      drag = {item, id, origin: point(s), screen: s, start: pos.get(id), saved: saved.get(narrow + id), pan: {...camera}, pointer: e.pointerId};
      if (!item) map.focus({preventScroll: true});
    };
    map.onpointermove = e => {
      if (!points.has(e.pointerId)) return;
      const s = screen(e);
      points.set(e.pointerId, s);
      if (pinch && points.size === 2) {
        const [a, b] = points.values();
        zoom(pinch.k * dist(a, b) / pinch.distance, middle(a, b), pinch.world);
        return;
      }
      if (!drag || drag.pointer !== e.pointerId) return;
      if (dist(s, drag.screen) > 4) drag.moved = true;
      if (!drag.moved) return;
      if (!drag.item) {
        updateCamera(drag.pan.x + s.x - drag.screen.x, drag.pan.y + s.y - drag.screen.y, camera.k);
      } else if (drag.item.dataset.connect) {
        if (!drag.wire) {
          drag.wire = document.createElementNS(map.namespaceURI, "path");
          drag.wire.setAttribute("pointer-events", "none");
          drag.wire.setAttribute("stroke", "#678199");
          drag.wire.setAttribute("stroke-dasharray", "6 5");
          drag.wire.setAttribute("marker-end", "url(#arrow)");
          world.append(drag.wire);
        }
        const p = point(s);
        drag.wire.setAttribute("d", `M${drag.origin.x} ${drag.origin.y} L${p.x} ${p.y}`);
      } else if (drag.id) {
        drag.item.classList.add("dragging");
        const p = point(s);
        const x = drag.start.x + p.x - drag.origin.x, y = drag.start.y + p.y - drag.origin.y;
        pos.set(drag.id, {x, y});
        saved.set(narrow + drag.id, {x: x / width, y: y / base});
        draw();
      }
    };
    function select(item, leaf) {
      item.focus({preventScroll: true});
      item.dispatchEvent(new CustomEvent("fleet-select", {bubbles: true, detail: {leaf}}));
    }
    // Keep the drop local to this request. A later click still opens just the entry.
    map.addEventListener("htmx:configRequest", e => {
      const leaf = e.detail.triggeringEvent?.detail?.leaf;
      if (leaf && e.target.dataset.connect) e.detail.parameters.leaf_node_id = leaf;
    });
    function finish(e) {
      if (!points.delete(e.pointerId)) return;
      pinch = null;
      const d = drag;
      drag = null;
      d?.item?.classList.remove("dragging");
      d?.wire?.remove();
      if (e.type === "pointercancel" && d?.moved) {
        // The browser took the gesture to scroll the page. Undo its first few pixels.
        if (!d.item) updateCamera(d.pan.x, d.pan.y, d.pan.k);
        else if (d.id) {
          pos.set(d.id, d.start);
          if (d.saved) saved.set(narrow + d.id, d.saved);
          else saved.delete(narrow + d.id);
          draw();
        }
      }
      if (e.type !== "pointerup" || !d?.item) return;
      if (d.moved && d.item.dataset.connect) {
        // Pointer capture sends the release to the SVG. Hit-test the visible
        // station under the pointer, including after camera and layout moves.
        const station = document.elementFromPoint(e.clientX, e.clientY)?.closest("[data-node]");
        const key = station?.dataset.node;
        if (key?.startsWith("node-") && key !== d.item.dataset.connect && nodes.includes(station)) {
          select(d.item, key.slice(5));
        }
      } else if (!d.moved) {
        select(d.item);
        if (e.pointerType === "touch") showTip(d.item);
      }
    }
    map.onpointerup = map.onpointercancel = map.onlostpointercapture = finish;
    map.onclick = e => {
      e.preventDefault();
      const item = e.target.closest("[data-selection], [data-connect]");
      if (item && e.detail === 0) select(item);
    };
    map.onkeydown = e => {
      const delta = {ArrowLeft:[40,0], ArrowRight:[-40,0], ArrowUp:[0,40], ArrowDown:[0,-40]}[e.key];
      const item = e.target.closest("[data-selection], [data-connect]");
      if (delta) updateCamera(camera.x + delta[0], camera.y + delta[1], camera.k);
      else if (e.key === "0") fit();
      else if (["+", "=", "-"].includes(e.key)) zoom(camera.k * (e.key === "-" ? .8 : 1.25));
      else if (item && ["Enter", " "].includes(e.key)) select(item);
      else return;
      e.preventDefault();
    };

    resize();
    document.fonts.ready.then(sizeLabels);
    const observer = new ResizeObserver(resize);
    observer.observe(map);
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
      delete fleet.dataset.graphReady;
    };
  }

  let active, cleanup;
  // Set the key before HTMX collects #fleet-selection for its partial refresh.
  // From Hops or a standalone profile, load the selected Overview instead.
  document.addEventListener("nodes-changed", event => {
    const key = event.detail?.inspect;
    if (!key?.startsWith("hop-")) return;
    const selection = document.querySelector("#fleet #fleet-selection");
    if (selection && document.querySelector("#fleet #map")) {
      selection.value = key;
      return;
    }
    event.stopPropagation();
    htmx.ajax("GET", "/panel/?inspect=" + encodeURIComponent(key), {target: "#main", swap: "innerHTML"});
  }, true);
  document.addEventListener("close", e => {
    if (e.target.id === "panel-host-dialog") e.target.querySelector("form").reset();
  }, true);
  function refresh() {
    const map = document.getElementById("map");
    if (!map) {
      const profile = document.querySelector("#fleet .node-profile");
      if (profile) countries(profile);
    }
    if (map === active) return;
    cleanup?.();
    active = map;
    cleanup = map && mount(map);
  }
  // The checkbox must describe the map on screen, so undo a change that did not arrive.
  document.addEventListener("htmx:afterRequest", e => {
    if (e.target.id === "users" && !e.detail.successful) e.target.checked = e.target.defaultChecked;
  });
  // The answer replaces the checkbox itself. Return focus so a keyboard can undo the choice.
  // The toolbar is hidden until the map is mounted, and a hidden control refuses focus.
  let refocus = false;
  document.addEventListener("htmx:beforeSwap", () => { refocus = document.activeElement?.id === "users"; });
  document.addEventListener("htmx:beforeCleanupElement", e => {
    if (active && e.detail.elt.contains(active)) {
      cleanup();
      active = cleanup = null;
    }
  });
  document.addEventListener("htmx:afterSwap", e => {
    if (e.detail.target.id !== "inspect") return;
    const fleet = e.detail.target.closest("#fleet");
    if (!fleet) return;
    selection(fleet);
    const detail = fleet.querySelector("#fleet-detail");
    if (!detail) fleet.querySelector("#fleet-heading").focus();
    else if (!active?.contains(document.activeElement)) detail.focus();
    else if (innerWidth < 570) detail.scrollIntoView({block: "nearest"});
  });
  // An out-of-band navigation fragment can load before #main finishes
  // settling. Measure the new map once its dimensions are final.
  document.addEventListener("htmx:afterSettle", () => {
    refresh();
    if (refocus && document.activeElement === document.body) {
      document.getElementById("users")?.focus({preventScroll: true});
    }
    refocus = false;
  });
  document.addEventListener("htmx:historyRestore", refresh);
  refresh();
})();
