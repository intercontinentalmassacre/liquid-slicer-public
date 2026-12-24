const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const elements = new Map();
function element(id) {
  if (elements.has(id)) return elements.get(id);
  const classes = new Set();
  const node = {
    style: {}, hidden: false, clientWidth: 600, clientHeight: 400,
    naturalWidth: 1000, naturalHeight: 500,
    classList: {
      toggle(key, value) { if (value) classes.add(key); else classes.delete(key); },
      contains(key) { return classes.has(key); },
    },
    setAttribute(key, value) { this[key] = value; },
    toggleAttribute(key, value) { this[key] = value; },
    getBoundingClientRect() {
      return {
        left: parseFloat(this.style.left) || 0, top: parseFloat(this.style.top) || 0,
        width: parseFloat(this.style.width) || 600, height: parseFloat(this.style.height) || 400,
      };
    },
    querySelector() { return element('line'); },
    querySelectorAll() { return [element('startMarker'), element('endMarker')]; },
    focus() {},
  };
  elements.set(id, node);
  return node;
}

const Observer = class { observe() {} };
const context = vm.createContext({
  clearTimeout() {}, get: element, mm: new Intl.NumberFormat('ru', { maximumFractionDigits: 2 }),
  layerGeometry: { bed: [100, 100], pixels: [1000, 500] },
  showingLayers: true, syncLayerNavigation() {}, drawIslandMarker() {}, ResizeObserver: Observer, MutationObserver: Observer,
});
const script = fs.readFileSync(path.join(__dirname, '../desktop/workspace.js'), 'utf8');
const start = script.indexOf("const viewport=get('maskViewport')");
assert.ok(start >= 0);
const run = code => vm.runInContext(code, context);
run(script.slice(start));

// 300 px in X and 200 px in Y correspond to 30 mm and 40 mm.
run('drawMask();setMeasuring(true);measureStart=[100,100];measureEnd=[400,300];drawMeasurement();');
assert.match(element('maskMeasureInfo').textContent, /^50 мм/);
const initialX = element('line').x1;
run('zoomMask(1);resetMask();');
assert.equal(element('line').x1, initialX);
const picked = run(`
  const r=mask.getBoundingClientRect();
  measurementPoint({clientX:r.left+r.width*.4,clientY:r.top+r.height*.6})
`);
assert.ok(Math.abs(picked[0] - 400) < 1e-8 && Math.abs(picked[1] - 300) < 1e-8);
run('clearMeasurement()');
assert.ok(element('maskRuler').hidden);
run("viewport.onkeydown({key:'Escape',preventDefault(){}})");
assert.ok(element('maskMeasureInfo').hidden);

// Keep the source pixel under the cursor fixed on zoom, and keep the image
// centre of interest fixed when the viewport changes shape.
const pixelAt = (dx,dy) => Array.from(run(`measurementPoint({
  clientX:viewport.clientWidth/2+${dx},clientY:viewport.clientHeight/2+${dy}})`));
const anchor = pixelAt(80,20);
run('zoomMask(2,80,20)');
function samePixel(actual, expected) {
  assert.ok(actual.every((n,i)=>Math.abs(n-expected[i])<1e-8));
}
samePixel(pixelAt(80,20),anchor);
const centre = pixelAt(0,0);
run('viewport.clientWidth=420;viewport.clientHeight=300;drawMask()');
samePixel(pixelAt(0,0),centre);
