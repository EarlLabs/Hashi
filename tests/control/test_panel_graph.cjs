// Exercise graph.js with captured pointer events and the HTMX request boundary.
// Run with node --test tests/control/test_panel_graph.cjs. No network or browser.
const assert = require("node:assert/strict");
const test = require("node:test");
const vm = require("node:vm");
const fs = require("node:fs");
const graph = fs.readFileSync(require.resolve("../../control/app/static/graph.js"), "utf8");

function mount() {
  const handlers = {}, requests = [], fields = {};
  const addEventListener = (name, fn) => { handlers[name] = fn; };
  const make = dataset => ({
    dataset, classList: {remove() {}}, focus() {}, setAttribute() {}, remove() {}, append() {},
    hasAttribute(name) { return name === "data-entry" && dataset.node === "node-a"; },
    closest() { return this; },
    dispatchEvent(triggeringEvent) {
      const parameters = {};
      handlers["htmx:configRequest"]({target: this, detail: {triggeringEvent, parameters}});
      requests.push([this.dataset.connect, parameters.leaf_node_id]);
    },
  });
  const nodes = ["clients", "node-a", "node-b", "admin-service"].map(node => make({node}));
  const port = make({connect: "node-a"});
  const fleet = {
    dataset: {}, querySelectorAll: () => [],
    querySelector: key => fields[key] ||= {...make({}), querySelectorAll: () => []},
  };
  const map = {
    clientWidth: 900, isConnected: true, closest: () => fleet, addEventListener,
    querySelector: () => nodes[3], setPointerCapture() {}, setAttribute() {},
    getScreenCTM: () => ({inverse() {}}),
    querySelectorAll: key => key === "[data-node]" ? nodes : [],
  };
  const document = {
    addEventListener, fonts: {ready: Promise.resolve()}, createElementNS: () => make({}),
    getElementById: key => key === "map" ? map : null,
    querySelector: key => key === "#fleet #map" ? map : fields["#fleet-selection"],
    elementFromPoint: x => nodes[x / 100],
  };
  vm.runInNewContext(graph, {
    document, cancelAnimationFrame() {}, ResizeObserver: class { observe() {} },
    CustomEvent: class { constructor(type, opts) { this.detail = opts.detail; } },
    DOMPoint: class { constructor(x, y) { Object.assign(this, {x, y}); } matrixTransform() { return this; } },
    htmx: {ajax(method, url, opts) { requests.push([method, url, opts.target]); }},
  });
  function pointer(type, x, id = 1) {
    map["on" + type]({type, target: port, clientX: x, clientY: 100, button: 0,
      pointerId: id, preventDefault() {}});
  }
  return {map, port, pointer, handlers, requests, document, fields};
}

test("PM-4: only a completed connector drop supplies a leaf for this request", () => {
  const {map, port, pointer, requests, fields} = mount();
  fields["#zoomIn"].onclick();
  for (const x of [0, 100, 300, 400, 200]) {
    pointer("pointerdown", 115);
    pointer("pointermove", x);
    pointer("pointerup", x);
    pointer("lostpointercapture", x);
  }
  pointer("pointerdown", 115);
  pointer("pointermove", 200);
  pointer("pointercancel", 200);
  pointer("pointerdown", 115);
  pointer("pointerup", 115);
  map.onkeydown({key: "Enter", target: port, preventDefault() {}});
  assert.deepEqual(requests, [["node-a", "b"], ["node-a", undefined], ["node-a", undefined]]);
});

test("PM-4: save selects the new ID for a partial refresh or returns from Hops", () => {
  const {handlers, fields, requests, document} = mount();
  const changed = handlers["nodes-changed"];
  const selection = fields["#fleet-selection"];
  selection.value = "node-a";
  changed({detail: {}});
  assert.equal(selection.value, "node-a");
  changed({detail: {inspect: "hop-new"}});
  assert.equal(selection.value, "hop-new");
  assert.deepEqual(requests, []);
  document.querySelector = () => null;
  changed({detail: {inspect: "hop-edited"}, stopPropagation() {}});
  assert.deepEqual(requests, [["GET", "/panel/?inspect=hop-edited", "#main"]]);
});

// PM-8, PM-11 and PM-12 need geometry, so this harness keeps the attributes it is given.
function people(count, width) {
  const handlers = {}, fleet = {dataset: {}};
  const element = (dataset, children = {}) => ({
    dataset, attrs: {}, classes: new Set(), textContent: "",
    get classList() {
      const classes = this.classes;
      return {remove: n => classes.delete(n), toggle: (n, on) => on ? classes.add(n) : classes.delete(n)};
    },
    setAttribute(name, value) { this.attrs[name] = value; }, removeAttribute() {},
    hasAttribute(name) { return name === "data-entry" && dataset.node === "node-a"; },
    querySelector: key => children[key], querySelectorAll: () => [],
    getComputedTextLength() { return this.textContent.length * 8; },
    closest: () => fleet, focus() {},
  });
  const machines = ["node-a", "node-b", "node-c"].map(node => element({node}));
  const names = Array.from({length: count}, (_, i) => element(
    {node: `user-${i}`, person: `Someone with a long name ${i}`}, {text: element({}), rect: element({})}));
  const clients = count ? [] : [element({node: "clients"})];
  const nodes = [...clients, ...machines, ...names];
  const access = names.flatMap(el => machines.map(m => element({access: el.dataset.node, to: m.dataset.node})));
  const fields = {"#fleet-selection": {value: "user-1"}};
  const map = element({});
  Object.assign(map, {
    clientWidth: width, isConnected: true, addEventListener() {}, querySelector: () => null,
    querySelectorAll: key => key.startsWith("[data-node]") ? nodes : key === "[data-access]" ? access : [],
  });
  Object.assign(fleet, {
    querySelector: key => fields[key] ||= element({}),
    querySelectorAll: key => key === "[data-access]" ? access : [],
  });
  const document = {
    addEventListener: (name, fn) => { handlers[name] = fn; },
    fonts: {ready: {then() {}}}, getElementById: key => key === "map" ? map : null,
  };
  const DOMPoint = class { matrixTransform() { return {x: 0, y: 0}; } };
  vm.runInNewContext(graph, {document, DOMPoint, cancelAnimationFrame() {}, ResizeObserver: class { observe() {} }});
  const at = el => el.attrs.transform.match(/-?[\d.]+/g).map(Number);
  return {at, machines, names, access, map, fleet, handlers};
}

for (const width of [360, 700, 1000]) {
  test(`PM-8, PM-12: at ${width}px 50 users fit without moving a machine`, () => {
    const before = people(0, width), after = people(50, width);
    assert.deepEqual(after.machines.map(after.at), before.machines.map(before.at));
    const height = Number(after.map.attrs.height), spots = after.names.map(after.at);
    for (const [i, [x, y]] of spots.entries()) {
      assert.ok(x - 70 >= 0 && x <= width && y > 0 && y < height, `user ${i} is on the map`);
      for (const [ox, oy] of spots.slice(i + 1)) {
        assert.ok(Math.abs(x - ox) >= 130 || Math.abs(y - oy) >= 32, `user ${i} is clear of others`);
      }
      const shown = after.names[i].querySelector("text").textContent;
      assert.ok(Array.from(shown).length >= 8, `a readable part of ${shown}`);
    }
    assert.ok(after.access.every(line => line.attrs.d && !line.attrs.d.includes("NaN")));
  });
}

test("PM-11: only the selected user's lines stand out", () => {
  const {access, fleet} = people(4, 1000);
  assert.deepEqual(access.filter(line => line.classes.has("selected")).map(line => line.dataset.access),
    ["user-1", "user-1", "user-1"]);
  assert.equal(fleet.dataset.personSelected, "");
});

test("PM-12: with users a plain wheel scrolls the page even while the map has focus", () => {
  for (const [count, ctrlKey, zooms] of [[4, false, false], [4, true, true], [0, false, true]]) {
    const {map} = people(count, 1000);
    let prevented = false;
    map.contains = () => true;
    map.getScreenCTM = () => ({inverse: () => null});
    map.onwheel({ctrlKey, metaKey: false, deltaY: 10, clientX: 5, clientY: 5,
      preventDefault() { prevented = true; }});
    assert.equal(prevented, zooms, `${count} users, ctrl ${ctrlKey}`);
  }
});

test("PM-8: a failed change returns the checkbox to the map on screen", () => {
  const {handlers} = people(4, 1000);
  const target = {id: "users", checked: false, defaultChecked: true};
  handlers["htmx:afterRequest"]({target, detail: {successful: true}});
  assert.equal(target.checked, false);
  handlers["htmx:afterRequest"]({target, detail: {successful: false}});
  assert.equal(target.checked, true);
});
