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
