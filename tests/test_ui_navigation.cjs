const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const path = require("node:path");

const html = fs.readFileSync(path.join(__dirname, "../patentbridge/static/index.html"), "utf8");
const script = html.split("<script>")[1].split("</script>")[0];
const names = ["materials", "structures", "formulas", "review", "documents"];

function element(name, value) {
  return {
    dataset: name ? { [name]: value } : {}, attrs: {}, events: {}, hidden: false, disabled: false,
    setAttribute(key, value) { this.attrs[key] = value; },
    addEventListener(key, listener) { this.events[key] = listener; },
    querySelectorAll() { return []; }, appendChild() {},
  };
}

const nav = names.map((name, i) => ({ ...element("screenTarget", name), disabled: i !== 0 }));
const materials = element("screen", "materials");
const result = element();
let panels = [materials];
let markup = "";
Object.defineProperty(result, "innerHTML", {
  set(value) {
    markup = value;
    panels = [materials, ...Array.from(value.matchAll(/data-screen="([^"]+)"/g), match => element("screen", match[1]))];
  },
});
const elements = { "#job": materials, "#result": result };
const document = {
  querySelector(selector) { return elements[selector] ??= element(); },
  querySelectorAll(selector) { return selector === "[data-screen-target]" ? nav : selector === "[data-screen]" ? panels : []; },
  createElement() { return element(); },
};
const context = vm.createContext({ document, URL, fetch: async () => ({ json: async () => ({ saved: false }) }) });
vm.runInContext(script, context);
assert.equal(nav[0].attrs["aria-pressed"], "true");
assert(nav.slice(1).every(button => button.disabled));

vm.runInContext(`show({
  prior_art_hits: [
    { publication_id: "EP4582427A1", source_urls: ["https://data.epo.org/publication-server/"] },
    { publication_id: "EP4516779A1", source_urls: ["javascript:alert(0)"] }
  ],
  prior_art_model: { recommendations: [
    { publication_id: "EP4582427A1", url: "https://data.epo.org/publication-server/", locator: "[0006]", next_step: "Source-linked review" }
  ]}
})`, context);
assert(!markup.includes("javascript:alert"));
assert(markup.includes("https://data.epo.org/"));
assert(markup.includes("Source-linked review"));

for (const [i, name] of names.entries()) {
  nav[i].events.click();
  assert.deepEqual(panels.filter(panel => !panel.hidden).map(panel => panel.dataset.screen), [name]);
  assert.equal(nav.filter(button => button.attrs["aria-pressed"] === "true").length, 1);
}
assert(html.indexOf('id="help"') > html.indexOf('id="result"'));
console.log("Passed: five screens, navigation, bottom instructions and public source links");
