(() => {
  const detailPrefix = '#permit/';
  const currency = new Intl.NumberFormat('en-US', {
    style: 'currency', currency: 'USD', maximumFractionDigits: 0
  });

  function detailHref(key) {
    return detailPrefix + encodeURIComponent(key);
  }

  function detailKey() {
    if (!location.hash.startsWith(detailPrefix)) return null;
    try {
      return decodeURIComponent(location.hash.slice(detailPrefix.length));
    } catch {
      return '';
    }
  }

  function externalUrl(value) {
    if (!value) return null;
    try {
      const url = new URL(value);
      return ['https:', 'http:'].includes(url.protocol) ? url.href : null;
    } catch {
      return null;
    }
  }

  function element(tag, className, content) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (content != null) node.textContent = content;
    return node;
  }

  function externalLink(label, target) {
    const link = element('a', '', label);
    link.href = target;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    return link;
  }

  function renderRecord(body, record) {
    const values = [
      ['Jurisdiction', record.issuer],
      ['Permit number', record.id],
      ['Milestone', record.milestone],
      ['Official date', record.officialDate],
      ['Jobsite address', record.address],
      ['Permit type', record.classification],
      ['Units', record.units],
      ['Valuation', record.valuation == null || record.valuation === ''
        ? null : currency.format(record.valuation)],
      ['Score', record.score],
      ...(record.facts || [])
    ];
    const facts = element('dl', 'permit-detail-facts');
    for (const [label, value] of values) {
      if (value == null || value === '') continue;
      const pair = element('div');
      pair.append(element('dt', '', label), element('dd', '', String(value)));
      facts.append(pair);
    }
    body.append(facts);

    const parties = (record.parties || []).filter(party => party.name);
    if (parties.length) {
      const list = element('ul', 'permit-detail-list');
      for (const party of parties) {
        list.append(element('li', '', party.role ? party.name + ' · ' + party.role : party.name));
      }
      body.append(element('h3', '', 'Named firms'), list);
    }

    if (record.description) body.append(element('p', '', record.description));
    const evidence = externalUrl(record.evidenceUrl);
    const source = externalUrl(record.sourceUrl);
    const links = element('div', 'permit-detail-links');
    if (evidence) links.append(externalLink('Official permit evidence', evidence));
    if (source && source !== evidence) links.append(externalLink('Source information', source));
    if (links.childElementCount) body.append(links);
  }

  function installDetails(getRecord) {
    const dialog = element('dialog', 'permit-detail');
    const heading = element('div', 'permit-detail-heading');
    const title = element('h2', '', 'Permit details');
    const close = element('button', '', 'Close');
    const body = element('div');
    let opener = null;

    title.id = 'western-permit-detail-title';
    close.type = 'button';
    close.autofocus = true;
    dialog.setAttribute('aria-labelledby', title.id);
    heading.append(title, close);
    dialog.append(heading, body);
    document.body.append(dialog);

    function syncDetail() {
      const key = detailKey();
      if (key === null) {
        if (dialog.open) dialog.close();
        if (opener && opener.isConnected) opener.focus();
        opener = null;
        return;
      }

      const record = getRecord(key);
      body.replaceChildren();
      title.textContent = record?.title || 'Permit details';
      if (record) {
        renderRecord(body, record);
      } else {
        body.append(element('p', '', 'This permit is unavailable in the current snapshot.'));
      }

      if (!dialog.open) {
        opener = document.activeElement;
        dialog.showModal();
      }
    }

    function dismiss() {
      const url = new URL(location.href);
      url.hash = '';
      history.replaceState(history.state, '', url);
      syncDetail();
    }

    close.addEventListener('click', dismiss);
    dialog.addEventListener('cancel', event => {
      event.preventDefault();
      dismiss();
    });
    window.addEventListener('hashchange', syncDetail);
    syncDetail();
  }

  function csvCell(value) {
    let field = String(value ?? '');
    // A text field that starts like a formula remains text in a spreadsheet.
    if (typeof value === 'string' && /^[\s\u0000-\u001f]*[=+@＝＋－＠-]/u.test(field)) field = "'" + field;
    return '"' + field.replaceAll('"', '""') + '"';
  }

  function downloadCsv(filename, headers, rows) {
    const data = [headers, ...rows].map(row => row.map(csvCell).join(',')).join('\r\n') + '\r\n';
    const blob = new Blob([data], {type: 'text/csv;charset=utf-8'});
    const href = URL.createObjectURL(blob);
    const link = element('a');
    link.href = href;
    link.download = filename;
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(href), 60_000);
  }

  window.PermitUI = Object.freeze({detailHref, installDetails, downloadCsv});
})();
