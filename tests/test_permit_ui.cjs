const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const helperPath = process.env.PERMIT_UI_PATH || [
  path.join(__dirname, '../dashboard-assets/permit-ui-v1.js'),
  path.join(__dirname, '../public/assets/permit-ui-v1.js'),
  path.join(__dirname, 'permit-ui-v1.js'),
].find(fs.existsSync);

function browser(hash = '') {
  let document;
  class Node {
    constructor(tag) { this.tagName = tag.toUpperCase(); this.children = []; this.style = {}; this.events = {}; this.isConnected = true; }
    set textContent(value) { this.text = String(value); this.children = []; }
    get textContent() { return (this.text || '') + this.children.map(node => typeof node === 'string' ? node : node.textContent).join(''); }
    append(...nodes) { this.children.push(...nodes); }
    replaceChildren(...nodes) { this.text = ''; this.children = nodes; }
    setAttribute(name, value) { this[name] = value; }
    addEventListener(type, callback) { this.events[type] = callback; }
    showModal() { this.open = true; }
    close() { this.open = false; }
    focus() { document.activeElement = this; this.focused = true; }
    get childElementCount() { return this.children.length; }
  }
  const opener = new Node('a');
  document = {body: new Node('body'), activeElement: opener, createElement: tag => new Node(tag)};
  const location = {href: 'https://example.test/dashboard.html' + hash, hash};
  const window = {events: {}, addEventListener(type, callback) { this.events[type] = callback; }};
  const history = {replaceState(_state, _title, value) { const u = new URL(value); location.href = u.href; location.hash = u.hash; }};
  vm.runInNewContext(fs.readFileSync(helperPath, 'utf8'), {window, document, location, history, URL, Intl, Blob});
  return {ui: window.PermitUI, window, document, location, opener};
}

function descendants(node, tag) {
  return [node, ...node.children.flatMap(child => typeof child === 'object' ? descendants(child, tag) : [])]
    .filter(child => !tag || child.tagName === tag.toUpperCase());
}

test('details preserve the exact evidence ID and every published field, including unknowns and nested data', () => {
  const key = 'MT:KALISPELL:R26-160 /?&';
  const b = browser('#permit/' + encodeURIComponent(key));
  const record = {key, zero: 0, flag: false, empty: null, description: '<img src=x onerror=alert(1)>', revisions: [{before: null, after: 'updated'}]};
  const before = JSON.stringify(record);
  let requested;
  b.ui.installDetails(id => {
    requested = id;
    return {title: 'Permit', id, issuer: 'Kalispell', milestone: 'Issued', description: record.description,
      evidenceUrl: 'https://official.example/report.pdf#page=7', evidenceLabel: 'Open official report',
      sourceUrl: 'https://official.example/reports', sourceLabel: 'Browse source reports',
      linkNote: 'Find this permit on page 7.', collectedRecord: record};
  });
  const dialog = descendants(b.document.body, 'dialog')[0];
  assert.equal(requested, key);
  assert.equal(dialog.open, true);
  assert.equal(dialog['aria-labelledby'], 'western-permit-detail-title');
  assert.match(dialog.textContent, /All collected permit fields \(6\)/);
  assert.match(dialog.textContent, /Not reported/);
  assert.match(dialog.textContent, /zero0/);
  assert.match(dialog.textContent, /flagfalse/);
  assert.match(dialog.textContent, /"before": null/);
  assert.match(dialog.textContent, /<img src=x onerror=alert\(1\)>/);
  assert.equal(descendants(dialog, 'img').length, 0);
  const links = descendants(dialog, 'a');
  assert.equal(links[0].textContent, 'Open official report');
  assert.equal(links[0].href, 'https://official.example/report.pdf#page=7');
  assert.equal(links[0].rel, 'noopener noreferrer');
  assert.equal(links[1].textContent, 'Browse source reports');
  assert.match(dialog.textContent, /Find this permit on page 7/);
  assert.equal(JSON.stringify(record), before);
});

test('official navigation rejects unsafe, credentialed, and temporary links', () => {
  const {ui} = browser();
  for (const bad of ['javascript:alert(1)', 'data:text/html,hello', 'https://user:secret@agency.example/permit',
    'https://agency.example/report?token=secret', 'https://agency.example/report?X-Amz-Signature=secret',
    'https://agency.example/report?AuthToken=secret', 'https://agency.example/report?auth_token=secret',
    'https://agency.example/report?auth-token=secret',
    'https://agency.example/report?sig=secret', 'https://agency.example/#/permit?id=1&access_token=secret']) {
    assert.equal(ui.safeExternalUrl(bad), null, bad);
  }
  assert.equal(ui.safeExternalUrl('https://agency.example/report.pdf#page=3'), 'https://agency.example/report.pdf#page=3');
  assert.equal(ui.safeExternalUrl('https://agency.example/query?where=ID%3D7'), 'https://agency.example/query?where=ID%3D7');
});

test('Escape closes details, clears only the permit hash, and restores focus', () => {
  const b = browser('#permit/exact-id');
  b.ui.installDetails(() => ({id: 'exact-id', title: 'Permit', collectedRecord: {id: 'exact-id'}}));
  const dialog = descendants(b.document.body, 'dialog')[0];
  let prevented = false;
  dialog.events.cancel({preventDefault() { prevented = true; }});
  assert.equal(prevented, true);
  assert.equal(dialog.open, false);
  assert.equal(b.location.hash, '');
  assert.equal(b.location.href, 'https://example.test/dashboard.html');
  assert.equal(b.opener.focused, true);
});

test('unknown deep links show a clear missing-record message', () => {
  const b = browser('#permit/not-published');
  b.ui.installDetails(() => null);
  assert.match(b.document.body.textContent, /unavailable in the current snapshot/);
});

test('nested published URLs and token fields redact temporary credentials without changing source data', () => {
  const b = browser('#permit/secured');
  const original = {id: 'secured', nested: {AuthToken: 'private-token', source_url: 'https://agency.example/report?AuthToken=secret-value&record=17'},
    links: ['https://user:password@agency.example/report.pdf?sig=signed-value'], description: 'https://agency.example/#/permit?auth_token=hash-secret'};
  const before = JSON.stringify(original);
  b.ui.installDetails(() => ({id: original.id, title: 'Permit', collectedRecord: original}));
  const visible = b.document.body.textContent;
  for (const secret of ['private-token', 'secret-value', 'password', 'signed-value', 'hash-secret']) assert.equal(visible.includes(secret), false, secret);
  assert.match(visible, /record=17/);
  assert.match(visible, /redacted/);
  assert.equal(JSON.stringify(original), before);
});

test('returned refresh callback resolves a deep link after asynchronous datasets arrive', () => {
  const b = browser('#permit/later');
  let record = null;
  const refresh = b.ui.installDetails(() => record);
  assert.match(b.document.body.textContent, /unavailable in the current snapshot/);
  record = {id: 'later', title: 'Newly loaded record', collectedRecord: {id: 'later'}};
  refresh();
  assert.match(b.document.body.textContent, /Newly loaded record/);
  assert.equal(b.document.body.textContent.includes('unavailable in the current snapshot'), false);
});
