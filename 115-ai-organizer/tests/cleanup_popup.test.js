const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const root = path.resolve(__dirname, '../extension/cleanup');
const html = fs.readFileSync(path.join(root, 'popup.html'), 'utf8');
const script = fs.readFileSync(path.join(root, 'popup.js'), 'utf8');
const tick = () => new Promise(resolve => setImmediate(resolve));

// Only the DOM surface used by popup.js. No browser, network, or real cloud.
class Element {
  children = [];
  events = {};
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  setAttribute(name, value) { this[name] = value; }
  addEventListener(type, callback) { this.events[type] = callback; }
  showModal() { this.open = true; }
  close() { this.open = false; this.events.close(); }
  async click() {
    if (!this.disabled && !this.hidden) this.events.click();
    await tick();
  }
  get all() { return [this, ...this.children.flatMap(child => child.all)]; }
}

async function mount(initial = {}) {
  const elements = Object.fromEntries(Array.from(html.matchAll(/\bid="(\w+)"/g), m => [m[1], new Element()]));
  const log = [];
  const state = { mode: 'off', ready: true, busy: false, ruleCount: 21, pending: 0, events: [], ...initial };
  const document = {
    getElementById: id => elements[id],
    createElement: () => new Element(),
    querySelectorAll: cls => elements.log.all.filter(child => '.' + child.className === cls)
  };
  const chrome = { runtime: { sendMessage: async msg => {
    log.push({ ...msg });
    if (msg.type === 'mode') state.mode = msg.mode;
    return { ...state };
  } } };
  vm.runInNewContext(script, { document, chrome, setTimeout() {}, clearTimeout() {} });
  await tick();
  return { ui: elements, log, state };
}

test('popup opens read-only, supports self-check and requires confirmation to isolate', async () => {
  const { ui, log } = await mount();
  assert.deepEqual(log, [{ type: 'status' }]);
  assert.equal(ui.checkLabel.textContent, '只读自检');
  await ui.check.click();
  assert.deepEqual(log.at(-1), { type: 'check' });
  await ui.toggle.click();
  assert.deepEqual(log.at(-1), { type: 'mode', mode: 'preview' });
  await ui.toggle.click();
  assert.equal(ui.confirm.open, true);
  assert.match(ui.explanation.textContent, /开启后.*云下载\/【广告隔离】.*不删除、不改名/);
  await ui.cancel.click();
  assert.equal(log.length, 3);
  await ui.toggle.click();
  await ui.accept.click();
  assert.deepEqual(log.at(-1), { type: 'mode', mode: 'auto' });
  await ui.stop.click();
  assert.deepEqual(log.at(-1), { type: 'mode', mode: 'off' });
});

test('restore selects exactly one reversible entry and never parses file names as markup', async () => {
  const hostile = '<img src=x onerror=alert(1)>';
  const { ui, log } = await mount({ events: [
    { kind: 'moved', id: 'item-a', name: hostile, canUndo: true },
    { kind: 'moved', id: 'item-b', canUndo: false },
    { kind: 'preview', id: 'item-c', canUndo: true }
  ] });
  assert.equal(ui.log.children.length, 3);
  await ui.recoverable.click();
  assert.equal(ui.log.children.length, 1);
  const undo = ui.log.all.find(c => c.className === 'undo');
  await undo.click();
  assert.equal(ui.target.textContent, hostile);
  assert.doesNotMatch(script, /innerHTML|insertAdjacentHTML|chrome\.storage|\bfetch\(/);
  await ui.cancel.click();
  assert.equal(log.length, 1);
  await undo.click();
  await ui.accept.click();
  assert.deepEqual(log.at(-1), { type: 'undo', id: 'item-a' });
});

test('busy and missing configuration prevent activation, pause remains available', async () => {
  for (const opts of [{ ready: false }, { busy: true }]) {
    const { ui, log } = await mount({ mode: 'preview', ...opts });
    assert.equal(ui.toggle.disabled, true);
    await ui.stop.click();
    assert.deepEqual(log.at(-1), { type: 'mode', mode: 'off' });
  }
});

test('popup contains only local assets and valid sized icons', () => {
  assert.doesNotMatch(html, /https?:\/\/|\bonclick=/);
  for (const px of [16, 32, 48, 128]) {
    const png = fs.readFileSync(path.join(root, 'icon' + px + '.png'));
    assert.equal(png.readUInt32BE(0), 0x89504e47);
    assert.equal(png.readUInt32BE(16), px);
    assert.equal(png.readUInt32BE(20), px);
  }
});
