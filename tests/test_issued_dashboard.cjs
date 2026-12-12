const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = process.env.PERMIT_REPO_ROOT || path.resolve(__dirname, '..');

async function dashboard(records) {
  class Node {
    constructor(tag = 'div') { this.tagName = tag.toUpperCase(); this.children = []; this.events = {}; this.dataset = {}; this.value = ''; this.style = {}; }
    set textContent(value) { this.text = String(value); this.children = []; }
    get textContent() { return (this.text || '') + this.children.map(child => typeof child === 'object' ? child.textContent : String(child)).join(''); }
    append(...children) { this.children.push(...children); }
    replaceChildren(...children) { this.text = ''; this.children = children; }
    setAttribute(name, value) { this[name] = value; }
    addEventListener(type, listener) { this.events[type] = listener; }
  }
  const nodes = new Map();
  const get = id => { if (!nodes.has(id)) nodes.set(id, new Node()); return nodes.get(id); };
  get('sort').value = 'newest';
  const geographic = {city: '', enabled: false, records: [], clear() { this.city = ''; }, setRecords(value) { this.records = value; }, matches(record) { return !this.city || record.city === this.city; }};
  const window = {};
  let details, exported;
  const context = vm.createContext({window, document: {getElementById: get, createElement: tag => new Node(tag)}, URL, Intl, Blob,
    PermitGeography: {mount: () => { geographic.enabled = true; return geographic; }},
    fetch: async url => ({ok: true, json: async () => url === 'data/permits.json'
      ? {generated_at: '2026-12-12T12:00:00Z', permits: records} : {generated_at: '2026-12-12T12:00:00Z', sources: []}})});
  vm.runInContext(fs.readFileSync(path.join(root, 'dashboard-assets/permit-ui-v1.js'), 'utf8'), context);
  context.PermitUI = {...window.PermitUI, installDetails: getter => { details = getter; }, downloadCsv: (filename, headers, rows) => { exported = {filename, headers, rows}; }};
  vm.runInContext(fs.readFileSync(path.join(root, 'dashboard-assets/issued-dashboard-v1.js'), 'utf8'), context);
  await new Promise(resolve => setImmediate(resolve));
  return {get, geographic, details: key => details(key), exported: () => exported, fire(id, type = 'click') { get(id).events[type](); }};
}

function permit(index, overrides = {}) {
  const number = 'P26-' + String(index).padStart(5, '0');
  return {key: 'TEST:' + number, issuer: index % 2 ? 'Issuer B' : 'Issuer A', state: 'NV', jurisdiction: 'Test',
    permit_number: number, permit_id: number, record_kind: 'building_permit', stage: 'issued', issued_flag: true,
    issue_date: '2026-12-11', issued_date: '2026-12-11', classification: 'SINGLE_FAMILY', address: 'Test address ' + index,
    city: index % 2 ? 'Town B' : 'Town A', description: 'Published description '.repeat(30), valuation: null, units: 0,
    source_url: 'https://services1.arcgis.com/F1v0ufATbBQScMtY/arcgis/rest/services/OpenData_Building_Permits_/FeatureServer/0/query?' + new URLSearchParams({where: "APNO = '" + number + "'"}),
    first_observed_at: '2026-12-11', last_observed_at: '2026-12-12', revisions: [{field: 'description', previous: null}], ...overrides};
}

function nodesOf(node, tag) { return [node, ...node.children.filter(child => typeof child === 'object').flatMap(child => nodesOf(child, tag))].filter(child => !tag || child.tagName === tag.toUpperCase()); }

test('every matching permit is accessible across pages, and counts, filters and export use the complete result', async () => {
  const overrides = [
    {valuation: 123.45}, {classification: 'MULTIFAMILY', valuation: 0},
    {classification: 'COMMERCIAL'}, {classification: 'RESIDENTIAL', valuation: '2.30'},
  ];
  const issued = Array.from({length: 55}, (_, index) => permit(index, overrides[index]));
  const input = [...issued, permit(56, {record_kind: 'planning', stage: 'application'}), permit(57, {issued_flag: false})];
  const b = await dashboard(input);
  assert.match(b.get('published').textContent, /55 published issued permits/);
  assert.match(b.get('published').textContent, /2 other published records/);
  assert.match(b.get('count').textContent, /55 matching issued permits · Showing 1–25/);
  assert.equal(b.get('matching').textContent, '55');
  assert.equal(b.get('single-family').textContent, '52');
  assert.equal(b.get('multifamily').textContent, '1');
  assert.equal(b.get('commercial').textContent, '1');
  assert.equal(b.get('other-type').textContent, '1');
  assert.equal(b.get('other-type-label').textContent, 'Other residential');
  assert.equal(b.get('valuation').textContent, '$125.75');
  assert.equal(b.get('valuation-coverage').textContent, 'Value reported for 3 of 55 records');
  assert.match(b.get('updated').textContent, /MST/);
  assert.equal(b.get('updated').datetime, '2026-12-12T12:00:00Z');
  const ids = [];
  for (let page = 0; page < 3; page++) {
    ids.push(...b.get('records').children.map(row => row.dataset.permitKey));
    if (page < 2) b.fire('next');
  }
  assert.equal(new Set(ids).size, 55);
  assert.deepEqual([...ids].sort(), issued.map(record => record.key).sort());
  assert.match(b.get('count').textContent, /Showing 51–55/);
  assert.equal(b.get('valuation').textContent, '$125.75');
  b.fire('export');
  assert.equal(b.exported().rows.length, 55);
  const idColumn = b.exported().headers.indexOf('key');
  assert.deepEqual(Array.from(b.exported().rows, row => row[idColumn]).sort(), issued.map(record => record.key).sort());
  b.get('issuer').value = 'Issuer B'; b.fire('issuer', 'input');
  assert.match(b.get('count').textContent, /27 matching issued permits · Showing 1–25/);
  assert.equal(b.get('valuation').textContent, '$2.30');
  assert.equal(b.get('valuation-coverage').textContent, 'Value reported for 2 of 27 records');
  b.get('search').value = 'no record matches this'; b.fire('search', 'input');
  assert.match(b.get('count').textContent, /0 matching issued permits · Showing 0–0/);
  if (b.geographic.enabled) b.geographic.city = 'Town B'; b.get('period').value = 'custom'; b.get('start').value = '2026-12-10';
  b.fire('show-all');
  assert.equal(b.get('issuer').value, ''); assert.equal(b.get('search').value, ''); assert.equal(b.get('start').value, '');
  assert.equal(b.geographic.city, '');
  assert.match(b.get('count').textContent, /55 matching issued permits · Showing 1–25/);
  const original = issued[0], detail = b.details(original.key);
  assert.equal(detail.collectedRecord, original);
  assert.equal(detail.description, original.description);
  assert.equal(detail.evidenceUrl, original.source_url);
  const row = b.get('records').children.find(row => row.dataset.permitKey === original.key);
  const links = nodesOf(row, 'a');
  assert.equal(links.find(link => link.textContent === original.permit_number).href, original.source_url);
  assert.equal(links.find(link => link.textContent === 'View details').href, '#permit/' + encodeURIComponent(original.key));
});

test('unmatched record IDs and unsafe links never masquerade as the official permit', async () => {
  const wrong = permit(1, {source_url: permit(2).source_url});
  const unsafe = permit(3, {source_url: 'javascript:alert(1)'});
  const signed = permit(4, {source_url: 'https://agency.example/report?AuthToken=secret'});
  const b = await dashboard([wrong, unsafe, signed]);
  for (const record of [wrong, unsafe, signed]) {
    const row = b.get('records').children.find(item => item.dataset.permitKey === record.key);
    assert.equal(nodesOf(row, 'a').filter(link => link.href.startsWith('http')).length, 0);
    assert.equal(b.details(record.key).evidenceUrl, null);
  }
});

test('stored report, dataset, and manual-search links retain their original evidence URL and accurate label', async () => {
  const name = path.basename(root);
  const snapshot = JSON.parse(fs.readFileSync(path.join(root, 'data/permits.json'), 'utf8')).permits;
  const checks = name.startsWith('Montana') ? [['Billings', 'Open official report'], ['Kalispell', 'Open official record']]
    : name.startsWith('New_Mexico') ? [['Rio Rancho', 'Open official report'], ['Albuquerque', 'Open official dataset']]
    : name.startsWith('California') ? [['San Diego', 'Open official dataset'], ['Irvine', 'Search official permits']]
    : name.startsWith('Arizona') ? [['Maricopa County', 'Open official workbook'], ['Scottsdale', 'Open official record']]
    : [];
  const b = await dashboard(snapshot);
  for (const [issuer, label] of checks) {
    const records = snapshot.filter(record => record.issuer === issuer);
    assert.ok(records.length, issuer + ' published evidence fixture');
    for (const record of records) {
      const detail = b.details(record.key);
      assert.equal(detail.evidenceUrl, record.source_url, record.key);
      assert.equal(detail.evidenceLabel, label, record.key);
      assert.equal(detail.collectedRecord, record);
    }
  }
  if (name.startsWith('Nevada')) {
    const elko = snapshot.find(record => record.key === 'NV:ELKO COUNTY:26-0460');
    assert.ok(elko, 'Elko official report control');
    const detail = b.details(elko.key);
    assert.equal(detail.evidenceUrl, elko.source_url);
    assert.match(detail.evidenceUrl, /#page=3$/);
    assert.equal(detail.evidenceLabel, 'Open official report');
    assert.match(detail.linkNote, /page 3.*26-0460/);
  }
  assert.equal(new Set(snapshot.map(record => record.key)).size, snapshot.length);
});
