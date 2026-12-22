const filters = [...document.querySelectorAll('[data-filter]')];
const rows = [...document.querySelectorAll('details')];
const search = document.querySelector('input[type=search]');
const labels = {ok: 'Без замечаний', review: 'Проверить', empty: 'Нет замены'};
let active = 'all';

function updateRow(row) {
  const selected = row.querySelector('input:checked');
  const final = row.querySelector('textarea').value.trim();
  const edited = final !== selected.dataset.text;
  const status = !final ? 'empty' : edited ? 'review' : selected.dataset.state;
  row.dataset.modified = edited || selected.value !== '0';
  row.dataset.status = status;
  row.querySelector('.state').textContent = labels[status];
  row.querySelector('.preview').textContent = final || 'Нужна ручная обработка';
  row.dataset.search = (row.querySelector('article').textContent + ' ' + final).toLowerCase();
}

function refresh() {
  const term = search.value.toLowerCase().trim();
  const counts = {all: 0, ok: 0, review: 0, empty: 0, edited: 0};
  let visible = 0;
  for (const row of rows) {
    const matches = row.dataset.search.includes(term);
    const changed = row.dataset.modified === 'true';
    if (matches) {
      counts.all++;
      counts[row.dataset.status]++;
      if (changed) counts.edited++;
    }
    const included = active === 'all' || active === row.dataset.status || (active === 'edited' && changed);
    row.hidden = !matches || (!included && !row.open);
    if (!row.hidden) visible++;
  }
  for (const button of filters) {
    button.setAttribute('aria-pressed', button.dataset.filter === active);
    button.querySelector('b').textContent = counts[button.dataset.filter];
  }
  document.querySelector('#count').textContent = 'Показано ' + visible + ' из ' + rows.length;
  document.querySelector('#none').hidden = visible > 0;
}

function filterBy(key) {
  active = key;
  for (const row of rows) row.open = false;
  refresh();
  window.scrollTo(0, 0);
}

for (const row of rows) {
  const field = row.querySelector('textarea');
  const drafts = new Map();
  let selected = row.querySelector('input:checked');
  updateRow(row);
  row.addEventListener('change', event => {
    if (event.target.type !== 'radio') return;
    drafts.set(selected.value, field.value);
    selected = event.target;
    field.value = drafts.get(selected.value) ?? selected.dataset.text;
    updateRow(row);
    refresh();
  });
  field.addEventListener('input', () => {
    updateRow(row);
    refresh();
  });
  row.querySelector('.close').onclick = () => { row.open = false; };
  row.addEventListener('toggle', () => {
    if (!row.open) refresh();
  });
}
for (const button of filters) button.onclick = () => filterBy(button.dataset.filter);
search.oninput = () => filterBy(active);
document.querySelector('#none button').onclick = () => {
  search.value = '';
  filterBy('all');
};
refresh();
