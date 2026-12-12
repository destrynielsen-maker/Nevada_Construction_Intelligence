(() => {
  const detailPrefix = '#permit/';
  const sensitiveParameter = /^(?:(?:access|id|auth)[_-]?token|token|auth|authorization|api[_-]?key|session(?:[_-]?id)?|sid|signature|sig|x-amz-.+|x-goog-.+)$/i;
  const sensitiveHash = /([?&](?:(?:access|id|auth)[_-]?token|token|auth|authorization|api[_-]?key|session(?:[_-]?id)?|sid|signature|sig)=)[^&]*/ig;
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
      if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password) return null;
      // Temporary credentials are neither stable navigation nor displayable evidence.
      if ([...url.searchParams.keys()].some(key => sensitiveParameter.test(key))) return null;
      sensitiveHash.lastIndex = 0;
      if (sensitiveHash.test(url.hash)) return null;
      return url.href;
    } catch {
      return null;
    }
  }

  function element(tag, className, content) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (content != null) node.textContent = typeof content === 'string' ? redactText(content) : content;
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
      ...(record.score == null ? [] : [['Score', record.score]]),
      ...(record.facts || [])
    ];
    const facts = element('dl', 'permit-detail-facts');
    for (const [label, value] of values) {
      const pair = element('div');
      pair.append(element('dt', '', label), element('dd', '', displayValue(value)));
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
    if (evidence) links.append(externalLink(record.evidenceLabel || 'Open official record', evidence));
    if (source && source !== evidence) links.append(externalLink(record.sourceLabel || 'Open source information', source));
    if (links.childElementCount) body.append(links);
    if (record.linkNote) body.append(element('p', '', record.linkNote));
    if (!links.childElementCount && !record.linkNote) {
      body.append(element('p', '', 'A stable official record link was not provided in the published data.'));
    }

    appendCollectedFields(body, record.collectedRecord);
  }

  function appendCollectedFields(body, record) {
    if (record && typeof record === 'object') {
      const collected = element('details', 'permit-collected-fields');
      const entries = Object.entries(record);
      collected.append(element('summary', '', `All collected permit fields (${entries.length})`));
      collected.append(element('p', '', 'Every field in this published record is included below. Missing values are shown as Not reported; temporary access credentials are redacted.'));
      const list = element('dl', 'permit-detail-facts');
      list.style.display = 'block';
      for (const [name, value] of entries) {
        const pair = element('div');
        pair.style.marginBlock = '.75rem';
        const field = element('dd', '', displayValue(value, name));
        field.style.whiteSpace = 'pre-wrap';
        field.style.overflowWrap = 'anywhere';
        pair.append(element('dt', '', name), field);
        list.append(pair);
      }
      collected.append(list);
      body.append(collected);
    }
  }

  function redactText(value) {
    return value.replace(/https?:\/\/[^\s<>"']+/gi, candidate => {
      try {
        const url = new URL(candidate);
        let changed = Boolean(url.username || url.password);
        url.username = '';
        url.password = '';
        for (const key of [...url.searchParams.keys()]) {
          if (sensitiveParameter.test(key)) { url.searchParams.delete(key); changed = true; }
        }
        sensitiveHash.lastIndex = 0;
        url.hash = url.hash.replace(sensitiveHash, (_match, prefix) => { changed = true; return prefix + '[redacted]'; });
        return changed ? url.href + ' [temporary access credentials redacted]' : candidate;
      } catch { return candidate; }
    });
  }

  function publicValue(value, name = '') {
    if (sensitiveParameter.test(name) && value != null && value !== '') return '[redacted credential]';
    if (typeof value === 'string') return redactText(value);
    if (Array.isArray(value)) return value.map(item => publicValue(item));
    if (value && typeof value === 'object') return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, publicValue(item, key)]));
    return value;
  }

  function displayValue(value, name) {
    if (value == null || value === '') return 'Not reported';
    const safe = publicValue(value, name);
    return typeof safe === 'object' ? JSON.stringify(safe, null, 2) : String(safe);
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
      title.textContent = redactText(record?.title || 'Permit details');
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
    return syncDetail;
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

  window.PermitUI = Object.freeze({detailHref, installDetails, downloadCsv, appendCollectedFields, safeExternalUrl: externalUrl});
})();
