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
  showingLayers: true, drawIslandMarker() {}, ResizeObserver: Observer, MutationObserver: Observer,
});
const script = fs.readFileSync(path.join(__dirname, '../desktop/workspace.js'), 'utf8');
const start = script.indexOf("const viewport=get('maskViewport')");
assert.ok(start >= 0);
const run = code => vm.runInContext(code, context);
run(script.slice(start));

// Fit the actual off-centre section, including a one-pixel section at an edge.
for(const bounds of [[0,0,1,1],[930,430,990,490],[400,200,600,300]]){
  run(`sourceBounds=${JSON.stringify(bounds)};fitMaskSection()`);
  const centre=run('measurementPoint({clientX:viewport.clientWidth/2,clientY:viewport.clientHeight/2})');
  assert.ok(Math.abs(centre[0]-(bounds[0]+bounds[2])/2)<1e-7);
  assert.ok(Math.abs(centre[1]-(bounds[1]+bounds[3])/2)<1e-7);
  const rect=element('layerMask').getBoundingClientRect();
  const scale=rect.width/1000;
  assert.ok((bounds[2]-bounds[0])*scale<=600-47.99);
  assert.ok((bounds[3]-bounds[1])*scale<=400-47.99);
  run('zoomMask(-1);resetMask()');
  assert.equal(run('sectionZoom'),null);
  assert.equal(run('panX'),0);assert.equal(run('panY'),0);
}
run('sourceBounds=null;fitMaskSection()');
assert.match(element('layerMessage').textContent,/пуст/);
// Histogram counts are exact and independent of source canvas / rendered colors.
run('sourceHistogram=Array(256).fill(0);sourceHistogram[0]=1;sourceHistogram[127]=2;sourceHistogram[255]=1;renderSourceHistogram()');
element('histogramLevel').value=127;run('updateHistogramLevel()');
assert.match(element('histogramValue').textContent,/127\/255 · 2 пикселей · 50 %/);
assert.ok(!element('histogramPanel').hidden);
assert.ok(element('histogramBars').d.includes('M254'));
