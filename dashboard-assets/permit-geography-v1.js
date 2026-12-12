(() => {
  const clean = value => String(value ?? '').trim();
  const normalize = value => clean(value).normalize('NFKD').replace(/\p{M}/gu, '')
    .toLowerCase().replace(/[^\p{L}\p{N}]/gu, '');

  function rank(option, query) {
    if (!query || option.term === query) return 0;
    if (option.term.startsWith(query)) return 1;
    if (option.term.includes(query)) return 2;
    return normalize(option.label + option.context).includes(query) ||
      normalize(option.context + option.label).includes(query) ? 3 : -1;
  }

  function combobox(host, label, plural, changed) {
    const inputId = `${host.id}-input`;
    const labelNode = document.createElement('label');
    const controls = document.createElement('div');
    const input = document.createElement('input');
    const clear = document.createElement('button');
    const popup = document.createElement('div');
    const list = document.createElement('div');
    const message = document.createElement('div');
    let options = [];
    let suggestions = [];
    let selected = null;
    let active = -1;
    let editing = false;

    host.classList.add('permit-geography');
    labelNode.htmlFor = inputId;
    labelNode.textContent = label;
    controls.className = 'permit-geography-controls';
    input.id = inputId;
    input.type = 'text';
    input.autocomplete = 'off';
    input.enterKeyHint = 'done';
    input.placeholder = `All ${plural}`;
    input.setAttribute('role', 'combobox');
    input.setAttribute('aria-autocomplete', 'list');
    input.setAttribute('aria-expanded', 'false');
    input.setAttribute('aria-controls', `${inputId}-options`);
    clear.type = 'button';
    clear.className = 'permit-geography-clear';
    clear.textContent = '×';
    clear.setAttribute('aria-label', `Clear ${label.toLowerCase()} filter`);
    clear.title = `Clear ${label.toLowerCase()} filter`;
    clear.hidden = true;
    popup.className = 'permit-geography-popup';
    popup.hidden = true;
    list.id = `${inputId}-options`;
    list.setAttribute('role', 'listbox');
    list.setAttribute('aria-label', `${label} suggestions`);
    message.className = 'permit-geography-message';
    message.setAttribute('role', 'status');
    controls.append(input, clear);
    popup.append(list, message);
    host.append(labelNode, controls, popup);

    function close() {
      input.value = selected?.display ?? '';
      editing = false;
      active = -1;
      popup.hidden = true;
      input.setAttribute('aria-expanded', 'false');
      input.removeAttribute('aria-activedescendant');
      clear.hidden = !selected;
    }

    function confirm(option) {
      const didChange = selected?.key !== option?.key;
      selected = option;
      close();
      if (didChange) changed();
    }

    function show() {
      const query = editing ? normalize(input.value) : '';
      suggestions = options.map(option => ({option, rank: rank(option, query)}))
        .filter(result => result.rank >= 0)
        .sort((first, second) => first.rank - second.rank)
        .map(result => result.option);
      active = -1;
      list.replaceChildren(...suggestions.map((option, index) => {
        const item = document.createElement('div');
        item.id = `${list.id}-${index}`;
        item.setAttribute('role', 'option');
        item.setAttribute('aria-selected', String(option.key === selected?.key));
        item.textContent = option.display;
        item.addEventListener('mousedown', event => event.preventDefault());
        item.addEventListener('click', () => confirm(option));
        return item;
      }));
      const noMatches = suggestions.length === 0;
      message.hidden = !noMatches;
      popup.hidden = false;
      message.textContent = noMatches ? `No matching ${plural}.` : '';
      input.setAttribute('aria-expanded', 'true');
      input.removeAttribute('aria-activedescendant');
      clear.hidden = !selected && !input.value;
    }

    function move(direction) {
      if (popup.hidden) show();
      if (!suggestions.length) return;
      list.children[active]?.classList.remove('is-active');
      active = active < 0 ? (direction > 0 ? 0 : suggestions.length - 1)
        : (active + direction + suggestions.length) % suggestions.length;
      const item = list.children[active];
      item.classList.add('is-active');
      input.setAttribute('aria-activedescendant', item.id);
      item.scrollIntoView({block: 'nearest'});
    }

    input.addEventListener('focus', () => {
      show();
      if (selected) input.select();
    });
    input.addEventListener('click', () => { if (popup.hidden) show(); });
    input.addEventListener('input', () => {
      editing = true;
      show();
    });
    input.addEventListener('keydown', event => {
      if (event.isComposing) return;
      switch (event.key) {
        case 'ArrowDown':
        case 'ArrowUp':
          event.preventDefault();
          move(event.key === 'ArrowDown' ? 1 : -1);
          break;
        case 'Enter':
          if (popup.hidden) return;
          event.preventDefault();
          if (suggestions.length) confirm(suggestions[Math.max(0, active)]);
          break;
        case 'Escape':
          if (popup.hidden) return;
          event.preventDefault();
          close();
          break;
      }
    });
    host.addEventListener('focusout', event => {
      if (!host.contains(event.relatedTarget)) close();
    });
    clear.addEventListener('click', () => {
      confirm(null);
      input.focus();
      close();
    });

    return {
      get selected() { return selected; },
      reset() {
        selected = null;
        close();
      },
      setOptions(next) {
        options = next;
        selected = next.find(option => option.key === selected?.key) ?? null;
        close();
      },
    };
  }

  function mount({countyHost, cityHost, getCounty, getCity, getState, onChange}) {
    let cities = [];
    let locations = new WeakMap();
    const county = combobox(countyHost, 'County', 'counties', () => {
      restrictCities();
      onChange();
    });
    const city = combobox(cityHost, 'City', 'cities', onChange);

    function location(record) {
      const countyName = clean(getCounty(record));
      const cityName = clean(getCity(record));
      const stateName = clean(getState(record));
      const stateKey = normalize(stateName);
      const countyTerm = normalize(countyName);
      const cityTerm = normalize(cityName);
      const countyKey = countyTerm ? `${stateKey}:${countyTerm}` : '';
      const cityKey = cityTerm ? `${stateKey}:${countyTerm}:${cityTerm}` : '';
      return {countyName, cityName, stateName, countyTerm, cityTerm, countyKey, cityKey};
    }

    function restrictCities() {
      city.setOptions(county.selected ? cities.filter(option => option.countyKey === county.selected.key) : cities);
    }

    function choices(places) {
      const counts = new Map();
      for (const place of places.values()) counts.set(place.term, (counts.get(place.term) ?? 0) + 1);
      return [...places.values()].map(place => ({
        ...place,
        display: counts.get(place.term) > 1 && place.context ? `${place.label} (${place.context})` : place.label,
      })).sort((first, second) => first.label.localeCompare(second.label) || first.context.localeCompare(second.context));
    }

    return {
      setRecords(records) {
        const countyPlaces = new Map();
        const cityPlaces = new Map();
        locations = new WeakMap();
        for (const record of records) {
          const place = location(record);
          locations.set(record, place);
          if (place.countyKey && !countyPlaces.has(place.countyKey)) countyPlaces.set(place.countyKey, {
            key: place.countyKey, term: place.countyTerm, label: place.countyName, context: place.stateName,
          });
          if (place.cityKey && !cityPlaces.has(place.cityKey)) cityPlaces.set(place.cityKey, {
            key: place.cityKey, term: place.cityTerm, label: place.cityName, countyKey: place.countyKey,
            context: [place.countyName || 'County unknown', place.stateName].filter(Boolean).join(' · '),
          });
        }
        county.setOptions(choices(countyPlaces));
        cities = choices(cityPlaces);
        restrictCities();
      },
      clear() {
        county.reset();
        city.reset();
        restrictCities();
      },
      matches(record) {
        if (!county.selected && !city.selected) return true;
        const place = locations.get(record) ?? location(record);
        return (!county.selected || place.countyKey === county.selected.key) &&
          (!city.selected || place.cityKey === city.selected.key);
      },
    };
  }

  window.PermitGeography = {mount};
})();
