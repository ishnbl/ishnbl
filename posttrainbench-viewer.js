// The source disclosures are usable before this script runs.
for (const panel of document.querySelectorAll('.post-body [data-finding]')) {
  const cases = [...panel.querySelectorAll(':scope > details')];
  if (!cases.length) continue;

  if (cases.length > 1) {
    const label = document.createElement('label');
    const select = document.createElement('select');
    label.className = 'viewer-label';
    label.textContent = 'Trajectory';
    select.id = 'case-' + panel.dataset.finding;
    label.htmlFor = select.id;

    cases.forEach((item, index) => {
      select.add(new Option(item.querySelector('summary').textContent, index));
    });
    select.addEventListener('change', () => {
      cases.forEach((item, index) => { item.hidden = index !== select.selectedIndex; });
    });
    cases[0].before(label, select);
  }

  cases.forEach((item, index) => {
    const summary = item.querySelector('summary');
    if (cases.length === 1) {
      const heading = document.createElement('h4');
      heading.className = 'viewer-case-title';
      heading.textContent = summary.textContent;
      summary.after(heading);
    }

    const excerpts = [...item.querySelectorAll('figure')];
    if (excerpts.length > 1) addExcerptControls(excerpts);

    item.open = true;
    summary.hidden = true;
    item.hidden = index !== 0;
    item.classList.add('viewer-case');
  });
}

function addExcerptControls(excerpts) {
  const controls = document.createElement('div');
  const status = document.createElement('span');
  const previous = document.createElement('button');
  const next = document.createElement('button');
  let active = 0;

  controls.className = 'viewer-controls';
  status.setAttribute('aria-live', 'polite');
  previous.type = next.type = 'button';
  previous.textContent = '← Previous';
  next.textContent = 'Next →';
  controls.append(status, previous, next);
  excerpts[0].before(controls);

  function render() {
    excerpts.forEach((excerpt, index) => { excerpt.hidden = index !== active; });
    previous.disabled = active === 0;
    next.disabled = active === excerpts.length - 1;
    status.textContent = 'Excerpt ' + (active + 1) + ' of ' + excerpts.length;
  }

  previous.addEventListener('click', () => { active -= 1; render(); });
  next.addEventListener('click', () => { active += 1; render(); });
  render();
}
