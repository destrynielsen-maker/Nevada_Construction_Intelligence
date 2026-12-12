(() => {
  const element = id => document.getElementById(id);
  const pageSize = 25;
  const issuedDate = /^\d{4}-\d{2}-\d{2}$/;
  const csvFields = [
    'key', 'state', 'jurisdiction', 'issuer', 'permit_number', 'permit_id',
    'record_kind', 'stage', 'issue_date', 'issued_date', 'issued_flag',
    'classification', 'address', 'project_name', 'description', 'permit_type',
    'source_status', 'contractor', 'valuation', 'units', 'city', 'county',
    'source_name', 'source_url', 'first_observed_at', 'last_observed_at', 'revisions'
  ];
  const byPermit = (first, second) => first.permit_number.localeCompare(second.permit_number, 'en-US', {numeric: true});
  const sortBy = {
    newest: (first, second) => second.issue_date.localeCompare(first.issue_date),
    oldest: (first, second) => first.issue_date.localeCompare(second.issue_date),
    permit: byPermit,
    issuer: (first, second) => first.issuer.localeCompare(second.issuer) || byPermit(first, second),
  };
  const sourceByIssuer = new Map();
  const dollar = new Intl.NumberFormat('en-US', {style: 'currency', currency: 'USD'});
  const snapshotTime = new Intl.DateTimeFormat('en-US', {
    timeZone: 'America/Denver', month: 'short', day: 'numeric', year: 'numeric',
    hour: 'numeric', minute: '2-digit', timeZoneName: 'short',
  });
  const typeCards = [['single-family', 'SINGLE_FAMILY'], ['multifamily', 'MULTIFAMILY'], ['commercial', 'COMMERCIAL']];
  const namedTypes = new Set(typeCards.map(([, type]) => type));
  let permits = [];
  let matched = [];
  let snapshotDay = '';
  let publishedStart = '';
  let publishedEnd = '';
  let page = 1;
  let loaded = false;
  const geography = PermitGeography.mount({
    countyHost: element('county-filter'), cityHost: element('city-filter'),
    getCounty: record => record.county, getCity: record => record.city, getState: record => record.state,
    onChange: () => render(true),
  });

  function textNode(tag, text, className) {
    const node = document.createElement(tag);
    node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function httpUrl(value) {
    try {
      const safe = PermitUI.safeExternalUrl(value);
      return safe ? new URL(safe) : null;
    } catch {
      return null;
    }
  }

  function officialEvidence(record) {
    const url = httpUrl(record.source_url);
    if (record.issuer === 'Elko County' && url?.origin === 'https://www.elkocountynv.net' &&
        /\.pdf$/i.test(url.pathname) && /^#page=[1-9]\d*$/.test(url.hash)) return url.href;
    if (record.issuer === 'Boulder City' && url?.origin === 'https://www.bcnv.org' &&
        url.pathname === '/Archive.aspx' && /^\?ADID=\d+$/.test(url.search) && !url.hash) return url.href;
    if (record.issuer === 'Lyon County' && url?.origin === 'https://www.lyon-county.org' &&
        /^\/DocumentCenter\/View\/[1-9]\d*(?:\/[^/]+)?$/.test(url.pathname) &&
        /^#page=[1-9]\d*$/.test(url.hash) && !url.search) return url.href;
    // The GIS issuers use an official ArcGIS query for the exact permit number.
    if (!url || !/\/(?:FeatureServer|MapServer)\/\d+\/query\/?$/i.test(url.pathname)) return null;
    const equality = url.searchParams.get('where')?.match(/^\s*[a-z_]\w*\s*=\s*'((?:[^']|'')*)'\s*$/i);
    return equality?.[1].replaceAll("''", "'") === record.permit_number ? url.href : null;
  }

  function officialAction(record) {
    const evidence = officialEvidence(record);
    const url = httpUrl(evidence || record.source_url);
    if (!url) return {url: null, label: 'Official link unavailable', note: 'A stable official link was not provided in this published record.'};
    if (!evidence && (url.searchParams.has('where') || url.searchParams.has('$where') || /^#\/permit\//i.test(url.hash))) {
      return {url: null, label: 'Official record link unavailable', note: 'The published record link could not be matched to this permit. Review the collected fields and source information.'};
    }
    const report = /\.pdf$/i.test(url.pathname) || /\/(?:DocumentCenter\/View|Archive\/ViewFile\/Item)\//i.test(url.pathname)
      || /\/Archive\.aspx$/i.test(url.pathname);
    if (report) return {url: url.href, label: 'Open official report', individual: false,
      note: url.hash.startsWith('#page=') ? `Report evidence is on page ${url.hash.slice(6)}. Find permit ${record.permit_number} on that page.`
        : `This official report contains multiple records. Find permit ${record.permit_number} in the report.`};
    if (evidence) return {url: url.href, label: 'Open official record', individual: true, note: ''};
    if (/\.csv$/i.test(url.pathname)) return {url: url.href, label: 'Open official dataset', individual: false,
      note: `An individual record URL is not provided. Find permit ${record.permit_number} in the official dataset.`};
    const search = /search|SearchForm/i.test(url.href);
    return {url: url.href, label: search ? 'Search official permits' : 'Open official source', individual: false,
      note: `An individual record URL is not provided. Use permit ${record.permit_number} to locate the record at the source.`};
  }

  function evidenceLink(url, label) {
    const link = textNode('a', label);
    link.href = url;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    return link;
  }

  function permitType(record) {
    return record.permit_type || record.classification || 'Unknown';
  }

  function permitTitle(record) {
    return record.project_name || record.address || record.permit_number;
  }

  function numberOrNull(value) {
    if (typeof value !== 'number' && (typeof value !== 'string' || !value.trim())) return null;
    const number = Number(value);
    return Number.isFinite(number) ? number : null;
  }

  function row(record) {
    const result = document.createElement('tr');
    result.dataset.permitKey = record.key;
    const site = document.createElement('div');
    site.append(textNode('strong', permitTitle(record)));
    if (record.project_name && record.address && record.address !== record.project_name) {
      site.append(textNode('div', record.address, 'record-context'));
    }
    if (record.contractor) site.append(textNode('div', record.contractor + ' · Reported contractor', 'record-context'));

    const action = officialAction(record);
    const permit = document.createElement('div');
    permit.append(action.individual ? evidenceLink(action.url, record.permit_number) : textNode('span', record.permit_number));
    const detail = textNode('a', 'View details');
    detail.href = PermitUI.detailHref(record.key);
    detail.setAttribute('aria-label', `View details for permit ${record.permit_number}`);
    const detailLine = document.createElement('div');
    detailLine.append(detail);
    permit.append(detailLine);
    const official = document.createElement('div');
    official.append(action.url ? evidenceLink(action.url, action.label) : textNode('span', action.label));
    if (!action.individual) official.append(textNode('div', action.note, 'record-context'));
    const valuation = numberOrNull(record.valuation);
    const cells = [
      ['Project or address', site], ['Issuer', record.issuer], ['Record', permit],
      ['Issued', record.issue_date], ['Permit type', permitType(record)],
      ['Valuation', valuation == null ? 'Unknown' : dollar.format(valuation)], ['Official source', official],
    ];
    for (const [label, content] of cells) {
      const cell = document.createElement('td');
      cell.dataset.label = label;
      cell.append(content);
      result.append(cell);
    }
    return result;
  }

  function renderSummary(records) {
    const totals = new Map();
    let reportedCents = 0;
    let reportedCount = 0;
    let otherTypes = 0;
    let otherResidential = 0;
    for (const record of records) {
      const type = record.classification;
      totals.set(type, (totals.get(type) || 0) + 1);
      if (!namedTypes.has(type)) otherTypes += 1;
      if (type === 'RESIDENTIAL') otherResidential += 1;
      const valuation = numberOrNull(record.valuation);
      if (valuation != null) {
        reportedCents += Math.round(valuation * 100);
        reportedCount += 1;
      }
    }
    element('matching').textContent = records.length.toLocaleString();
    for (const [id, type] of typeCards) element(id).textContent = (totals.get(type) || 0).toLocaleString();
    element('other-type-card').hidden = otherTypes === 0;
    element('other-type').textContent = otherTypes.toLocaleString();
    element('other-type-label').textContent = otherTypes === otherResidential ? 'Other residential' : 'Other or unspecified';
    element('valuation').textContent = reportedCount ? dollar.format(reportedCents / 100) : '—';
    element('valuation-coverage').textContent = 'Value reported for ' + reportedCount.toLocaleString()
      + ' of ' + records.length.toLocaleString() + ' records';
  }

  function render(resetPage) {
    if (!loaded) return;
    if (resetPage) page = 1;
    const terms = element('search').value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const issuer = element('issuer').value;
    const type = element('type').value;
    const start = element('start').value;
    const end = element('end').value;
    const invalidRange = start && end && end < start;
    const compare = sortBy[element('sort').value];
    matched = invalidRange ? [] : permits.filter(record => {
      const searchable = [record.permit_number, record.project_name, record.address, record.issuer,
        record.contractor, record.description].join(' ').toLowerCase();
      return terms.every(term => searchable.includes(term)) && (!issuer || record.issuer === issuer)
        && (!type || permitType(record) === type) && (!start || start <= record.issue_date)
        && (!end || record.issue_date <= end) && geography.matches(record);
    }).sort((first, second) => compare(first, second) || first.key.localeCompare(second.key));

    renderSummary(matched);
    const pages = Math.max(1, Math.ceil(matched.length / pageSize));
    page = Math.min(pages, page);
    const offset = (page - 1) * pageSize;
    const rows = matched.slice(offset, offset + pageSize);
    element('records').replaceChildren(...rows.map(row));
    const count = matched.length.toLocaleString();
    const first = matched.length ? offset + 1 : 0;
    const last = offset + rows.length;
    element('count').textContent = `${count} matching issued permits · Showing ${first.toLocaleString()}–${last.toLocaleString()}`
      + (invalidRange ? '. Choose an end date on or after the start date.' : '');
    element('window').textContent = start && end ? `Official issue dates ${start} to ${end}`
      : start ? `Official issue dates on or after ${start}`
      : end ? `Official issue dates on or before ${end}`
      : publishedStart ? `All published official issue dates (${publishedStart} to ${publishedEnd})` : 'All published official issue dates; no records available';
    element('export').disabled = matched.length === 0;
    element('pager').hidden = pages === 1;
    element('position').textContent = `Page ${page} of ${pages}`;
    element('previous').disabled = page === 1;
    element('next').disabled = page === pages;
  }

  function filterPeriod() {
    const period = element('period').value;
    if (!period) {
      element('start').value = '';
      element('end').value = '';
    } else if (period === 'custom') {
      element('custom-dates').open = true;
    } else if (snapshotDay) {
      const end = new Date(snapshotDay + 'T00:00:00Z');
      const start = new Date(end);
      start.setUTCDate(end.getUTCDate() - Number(period) + 1);
      element('start').value = start.toISOString().slice(0, 10);
      element('end').value = snapshotDay;
    }
    render(true);
  }

  function addChoices(id, values) {
    for (const value of [...new Set(values)].filter(Boolean).sort((first, second) => first.localeCompare(second))) {
      const option = textNode('option', value);
      option.value = value;
      element(id).append(option);
    }
  }

  function factList(facts) {
    const list = document.createElement('dl');
    for (const [label, value] of facts) list.append(textNode('dt', label), textNode('dd', value ?? 'Unavailable'));
    return list;
  }

  function updateHealth(status, generatedAt) {
    const statuses = status.source_health || status.sources || [];
    for (const source of statuses) {
      sourceByIssuer.set(source.issuer, source);
      const details = document.createElement('details');
      details.className = 'source-status';
      details.open = source.status !== 'successful' || source.freshness === 'stale';
      const state = {failed: 'Latest collection failed', successful: 'Latest collection succeeded', partial: 'Partial coverage'};
      details.append(textNode('summary', `${source.issuer} · ${state[source.status] || 'Collection status unavailable'}`));
      details.append(factList([
        ['Latest official issue', source.latest_official_record_date], ['Freshness', source.freshness],
        ['Last attempt', source.last_attempt_at], ['Last success', source.last_successful_refresh],
      ]));
      element('sources').append(details);

      const coverage = document.createElement('details');
      coverage.className = 'source-status';
      coverage.append(textNode('summary', source.issuer), factList([
        ['Scope', source.record_kind === 'building_permit' ? 'Building permits' : 'Reported issuer scope'],
        ['Retained records', source.retained_count],
        ...(['Boulder City', 'Lyon County'].includes(source.issuer) ? [
          ['First day covered', source.coverage_start], ['Last day covered', source.coverage_end],
        ] : []),
        ['Coverage', source.limitation],
      ]));
      const url = httpUrl(source.source_url);
      if (url) coverage.append(evidenceLink(url.href, 'Source information'));
      element('source-coverage').append(coverage);
    }
    const changed = status.generated_at !== generatedAt && generatedAt;
    element('health').textContent = `${changed ? 'Permit and health snapshots have different timestamps. ' : ''}Health snapshot ${status.generated_at || 'unavailable'}.`;
  }

  const fetchJson = async url => {
    const response = await fetch(url);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  };
  for (const id of ['search', 'issuer', 'type', 'sort']) element(id).addEventListener('input', () => render(true));
  for (const id of ['start', 'end']) element(id).addEventListener('input', () => {
    element('period').value = 'custom';
    render(true);
  });
  element('period').addEventListener('input', filterPeriod);
  element('show-all').addEventListener('click', () => {
    for (const id of ['search', 'issuer', 'type', 'period', 'start', 'end']) element(id).value = '';
    element('sort').value = 'newest';
    element('custom-dates').open = false;
    geography.clear();
    render(true);
  });
  element('previous').addEventListener('click', () => { page -= 1; render(false); });
  element('next').addEventListener('click', () => { page += 1; render(false); });
  element('export').addEventListener('click', () => {
    const csvValue = value => value != null && typeof value === 'object' ? JSON.stringify(value) : value;
    PermitUI.downloadCsv('filtered-issued-permits.csv', csvFields,
      matched.map(record => csvFields.map(field => csvValue(record[field]))));
  });

  const permitRequest = fetchJson('data/permits.json');
  const healthRequest = fetchJson('data/sources.json');
  Promise.allSettled([permitRequest, healthRequest]).then(([dataResult, statusResult]) => {
    const data = dataResult.value;
    const status = statusResult.value;
    if (status) updateHealth(status, data?.generated_at);
    else {
      element('health').textContent = 'The source-health snapshot could not be loaded.';
      element('source-coverage').textContent = 'The source-coverage snapshot could not be loaded.';
    }
    const observed = new Date(data?.generated_at || '');
    const time = element('updated');
    time.textContent = Number.isNaN(observed.getTime()) ? 'Unavailable' : snapshotTime.format(observed);
    if (!Number.isNaN(observed.getTime())) time.setAttribute('datetime', data.generated_at);
    if (!Array.isArray(data?.permits)) {
      element('published').textContent = 'Published permit count unavailable.';
      element('count').textContent = 'The published permit data could not be loaded.';
      return;
    }
    snapshotDay = data.generated_at?.slice(0, 10);
    permits = data.permits.filter(record => record.record_kind === 'building_permit'
      && record.stage === 'issued' && record.issued_flag === true && issuedDate.test(record.issue_date));
    const dates = permits.map(record => record.issue_date).sort();
    publishedStart = dates[0] || '';
    publishedEnd = dates[dates.length - 1] || '';
    element('published').textContent = permits.length.toLocaleString() + ' published issued permits';
    if (data.permits.length !== permits.length) element('published').textContent += ` · ${(data.permits.length - permits.length).toLocaleString()} other published records outside issued-permit scope`;
    element('show-all').disabled = false;
    geography.setRecords(permits);
    const recordsByKey = new Map(permits.map(record => [record.key, record]));
    addChoices('issuer', [...sourceByIssuer.keys(), ...permits.map(record => record.issuer)]);
    addChoices('type', permits.map(permitType));
    PermitUI.installDetails(key => {
      const record = recordsByKey.get(key);
      if (!record) return null;
      const action = officialAction(record);
      return {
        title: permitTitle(record), issuer: record.issuer, id: record.permit_number,
        classification: permitType(record), milestone: 'Issued', officialDate: record.issue_date,
        address: record.address, units: record.units, valuation: record.valuation,
        description: record.description, evidenceUrl: action.url, evidenceLabel: action.label,
        sourceUrl: sourceByIssuer.get(record.issuer)?.source_url,
        sourceLabel: 'Open source information', linkNote: action.note, collectedRecord: record,
        parties: record.contractor ? [{name: record.contractor, role: 'Reported contractor'}] : [],
        facts: [['Source status', record.source_status], ['First observed', record.first_observed_at],
          ['Last observed', record.last_observed_at], ['Record ID', record.key]]
      };
    });
    loaded = true;
    filterPeriod();
  });
})();
