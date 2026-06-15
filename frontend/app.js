const app = document.querySelector('#app');
const modalLayer = document.querySelector('#modal-layer');
const state = { auth: null, csrfToken: '', bootstrap: null, dashboard: null, adminData: null, reportData: null, reportFilters: null, reportTab: 'summary', route: 'dashboard', calendarDate: null, calendarMonth: null, calendarView: 'month', orderDraft: null, currentOrder: null, salesOrders: [], purchaseInventory: [], purchaseImport: null, scannerStream: null, scanContext: null, scannerMonitor: null };

const api = async (path, options = {}) => {
  const method = options.method || 'GET';
  const headers = { 'Content-Type': 'application/json', ...(options.headers || {}) };
  if (method !== 'GET' && state.csrfToken) headers['X-CSRF-Token'] = state.csrfToken;
  const response = await fetch(`/api${path}`, {
    ...options,
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
  });
  const payload = await response.json();
  if (!response.ok) {
    const error = new Error(payload.error || 'Wystąpił błąd');
    error.code = payload.code || '';
    error.details = payload.details || {};
    error.status = response.status;
    if (response.status === 401 && path !== '/auth/login') showLogin();
    throw error;
  }
  return payload;
};

const scanDocumentBlob = async blob => {
  const response = await fetch('/api/scan/document', { method: 'POST', headers: { 'Content-Type': blob.type || 'image/jpeg', 'X-CSRF-Token': state.csrfToken }, body: blob });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || 'Nie udało się rozpoznać dokumentu');
  return payload;
};

const uploadOrderPhoto = async (orderId, file) => {
  const response = await fetch(`/api/orders/${orderId}/photos`, {
    method: 'POST',
    headers: { 'Content-Type': file.type || 'image/jpeg', 'X-File-Name': encodeURIComponent(file.name || 'zdjecie'), 'X-CSRF-Token': state.csrfToken },
    body: file,
  });
  const payload = await response.json();
  if (!response.ok) {
    const error = new Error(payload.error || 'Nie udało się dodać zdjęcia');
    error.status = response.status;
    throw error;
  }
  return payload;
};

const money = (value, currency = 'PLN') => new Intl.NumberFormat('pl-PL', {
  style: 'currency', currency, maximumFractionDigits: 2,
}).format(Number(value || 0));

const dayTime = value => value ? new Date(value).toLocaleTimeString('pl-PL', { hour: '2-digit', minute: '2-digit' }) : '—';
const shortDate = value => value ? new Date(`${value}`.slice(0, 10) + 'T12:00').toLocaleDateString('pl-PL', { day: '2-digit', month: 'short' }) : '—';
const isoDate = value => `${value.getFullYear()}-${String(value.getMonth()+1).padStart(2,'0')}-${String(value.getDate()).padStart(2,'0')}`;
const localDateTime = value => `${isoDate(value)}T${String(value.getHours()).padStart(2,'0')}:${String(value.getMinutes()).padStart(2,'0')}`;
const initials = name => name.split(/\s+/).slice(0, 2).map(x => x[0]).join('').toUpperCase();
const escapeHtml = value => String(value ?? '').replace(/[&<>'"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[c]));

function showLogin(message = '') {
  state.auth = null;
  state.csrfToken = '';
  document.querySelector('.app-shell').hidden = true;
  document.querySelector('#login-screen').hidden = false;
  const error = document.querySelector('#login-error');
  error.textContent = message;
  error.hidden = !message;
  setTimeout(() => document.querySelector('#login-form input')?.focus(), 20);
}

function showApp() {
  document.querySelector('#login-screen').hidden = true;
  document.querySelector('.app-shell').hidden = false;
  document.querySelector('#profile-name').textContent = state.auth.display_name;
  document.querySelector('#profile-initials').textContent = initials(state.auth.display_name);
  const roleLabels = {admin:'Administrator',advisor:'Doradca serwisowy',worker:'Pracownik warsztatu'};
  document.querySelector('#profile-role').textContent = roleLabels[state.auth.role] || 'Użytkownik';
  const menu = userMenuSet();
  document.querySelectorAll('.nav [data-route]').forEach(element => { element.hidden = !menu.has(element.dataset.route); });
  document.querySelector('#brand-link').href = '#' + (menu.has('dashboard') ? 'dashboard' : firstAllowedRoute());
  document.querySelector('#global-add').hidden = state.auth.role === 'worker' || !menu.has('orders');
  document.querySelector('#quick-scan').hidden = state.auth.role === 'worker' || !menu.has('clients');
  document.querySelector('#notifications').hidden = state.auth.role !== 'admin';
}

const MENU_ORDER = ['dashboard','orders','calendar','clients','inventory','tires','sales','purchases','messages','reports','admin'];
const MENU_MODULES = [['dashboard','Pulpit'],['orders','Zlecenia'],['calendar','Terminarz'],['clients','Klienci i pojazdy'],['inventory','Magazyn'],['tires','Przechowalnia opon'],['sales','Sprzedaż'],['purchases','Zakupy'],['messages','Wiadomości'],['reports','Raporty']];
const ROLE_MENU_PRESET = { advisor:['orders','calendar','clients','inventory'], worker:['orders','calendar','clients','inventory'], admin: MENU_MODULES.map(([key])=>key) };
function menuAccessFieldset(selectedRole, allowed) {
  const set = new Set(allowed);
  return `<fieldset class="menu-access" data-menu-access ${selectedRole === 'admin' ? 'hidden' : ''}>
    <legend>Dostęp do menu</legend>
    <p class="menu-access-hint">Zaznacz, które sekcje programu widzi i obsługuje ten pracownik. Administrator zawsze ma pełny dostęp.</p>
    <div class="menu-access-grid">${MENU_MODULES.map(([key,label]) => `<label class="check-row"><input type="checkbox" name="menu" value="${key}" ${set.has(key) ? 'checked' : ''}> ${label}</label>`).join('')}</div>
  </fieldset>`;
}

// Efektywny zestaw modułów. Administrator ZAWSZE ma pełny dostęp, a gdy serwer
// nie zwróci pola „menu" (np. starsza wersja), używamy bezpiecznego presetu roli —
// dzięki temu nikt, a zwłaszcza administrator, nie zostaje bez dostępu.
function userMenuSet() {
  if (state.auth?.role === 'admin') return new Set(MENU_ORDER);
  if (Array.isArray(state.auth?.menu)) return new Set(state.auth.menu);
  return new Set(ROLE_MENU_PRESET[state.auth?.role] || ['orders','calendar','clients','inventory']);
}

function firstAllowedRoute() {
  const menu = userMenuSet();
  return MENU_ORDER.find(route => menu.has(route)) || 'orders';
}

function routeAllowed(route) {
  return userMenuSet().has(route);
}

// Zlecenie gotowe do odbioru lub zakończone może edytować tylko administrator.
const ORDER_LOCKED_STATUSES = ['Gotowe do odbioru', 'Zakończone'];
function orderLockedForUser(status) {
  return state.auth?.role !== 'admin' && ORDER_LOCKED_STATUSES.includes(status);
}

function orderHistorySection(order) {
  const history = order.history || [];
  if (!history.length) return '';
  return `<section class="order-section"><div class="section-title"><span>5</span><div><h3>Historia zlecenia</h3><p>Kto i kiedy zmieniał to zlecenie.</p></div></div>
    <div class="order-history">${history.slice().reverse().map(h => `<div class="order-history-item"><span class="mono">${auditWhen(h.at)}</span><div><strong>${escapeHtml(AUDIT_ACTION_LABELS[h.action] || h.action)}</strong><small>${escapeHtml(h.username || '—')}${h.summary ? ` · ${escapeHtml(h.summary)}` : ''}</small></div></div>`).join('')}</div>
  </section>`;
}

async function restoreSession() {
  const response = await fetch('/api/auth/me');
  if (!response.ok) return false;
  const payload = await response.json();
  state.auth = payload.user;
  state.csrfToken = payload.csrf_token;
  showApp();
  return true;
}

const statusTone = status => ({
  'W realizacji': 'orange', 'W serwisie': 'orange', 'Oczekuje na części': 'yellow', 'Diagnostyka': 'violet',
  'Gotowe do odbioru': 'green', 'Zakończone': 'green', 'Opłacona': 'green', 'Dostarczono': 'green', 'Zaksięgowana': 'green',
  'Potwierdzona': 'blue', 'Do zapłaty': 'blue', 'Nowe': 'blue', 'Przygotowane': 'blue', 'W magazynie': 'violet',
  'Po terminie': 'red', 'Anulowane': 'red',
})[status] || '';

const statusBadge = value => `<span class="status ${statusTone(value)}">${escapeHtml(value)}</span>`;
const pageHead = (eyebrow, title, subtitle, actions = '') => `
  <header class="page-head">
    <div><p class="eyebrow">${eyebrow}</p><h1>${title}</h1><p>${subtitle}</p></div>
    <div class="page-actions">${actions}</div>
  </header>`;

function toast(message) {
  const element = document.createElement('div');
  element.className = 'toast';
  element.innerHTML = `<span>✓</span><strong>${escapeHtml(message)}</strong>`;
  document.querySelector('#toasts').append(element);
  setTimeout(() => element.remove(), 3200);
}

function showFormWarning(form, error) {
  if (!form) return toast(error.message);
  form.querySelector('.form-warning')?.remove();
  const warning = document.createElement('div');
  warning.className = 'form-warning';
  const title = error.code === 'VIN_OWNER_CONFLICT' ? 'Ten VIN jest już w bazie' : 'Nie można dodać duplikatu';
  // Imię/nazwa firmy mogą się powtarzać — pozwalamy dodać mimo ostrzeżenia.
  // NIP, rejestracja i VIN muszą być unikalne, więc dla nich nie pokazujemy obejścia.
  const overridable = error.code === 'DUPLICATE_CLIENT_NAME' || error.code === 'DUPLICATE_COMPANY';
  warning.innerHTML = `<strong>${escapeHtml(title)}</strong><span>${escapeHtml(error.message)}</span>${overridable ? '<button type="button" class="secondary-button compact" data-allow-duplicate>Dodaj mimo to</button>' : ''}`;
  form.prepend(warning);
  warning.scrollIntoView({block:'nearest',behavior:'smooth'});
}

function openModal({ title, eyebrow = 'Nowy wpis', content, className = '' }) {
  const fragment = document.querySelector('#modal-template').content.cloneNode(true);
  fragment.querySelector('.modal-title').textContent = title;
  fragment.querySelector('.modal-eyebrow').textContent = eyebrow;
  fragment.querySelector('.modal-body').innerHTML = content;
  fragment.querySelector('.modal').classList.add(...className.split(' ').filter(Boolean));
  modalLayer.replaceChildren(fragment);
  modalLayer.hidden = false;
  document.body.style.overflow = 'hidden';
  setTimeout(() => modalLayer.querySelector('input, select, textarea, button')?.focus(), 20);
}

function closeModal() {
  stopDocumentScanner();
  if (state.scannerStream) state.scannerStream.getTracks().forEach(track => track.stop());
  state.scannerStream = null;
  modalLayer.hidden = true;
  modalLayer.replaceChildren();
  document.body.style.overflow = '';
}

function stopDocumentScanner() {
  if (state.scannerMonitor?.timer) clearTimeout(state.scannerMonitor.timer);
  if (state.scannerMonitor) state.scannerMonitor.token += 1;
  state.scannerMonitor = null;
}

function setLoading() {
  app.innerHTML = '<div class="page-loader"><span></span><p>Wczytujemy dane…</p></div>';
}

function clientOptions(selected = '') {
  return state.bootstrap.clients.map(c => `<option value="${c.id}" ${String(c.id) === String(selected) ? 'selected' : ''}>${escapeHtml(c.name)}</option>`).join('');
}

function vehicleOptions(clientId = '') {
  return state.bootstrap.vehicles.filter(v => !clientId || String(v.client_id) === String(clientId)).map(v =>
    `<option value="${v.id}">${escapeHtml(v.registration)} · ${escapeHtml(v.make)} ${escapeHtml(v.model)}</option>`).join('');
}

function employeeOptions(selected = '') {
  return state.bootstrap.employees.map(e => `<option value="${e.id}" ${String(e.id) === String(selected) ? 'selected' : ''}>${escapeHtml(e.name)} · ${escapeHtml(e.role)}</option>`).join('');
}

async function loadBootstrap() {
  state.bootstrap = await api('/bootstrap');
  state.calendarDate = state.bootstrap.today;
}

async function refreshOrderCount() {
  const data = await api('/order-count');
  const badge = document.querySelector('#nav-orders');
  badge.textContent = data.unfinished;
  badge.title = `${data.unfinished} niezakończonych zleceń`;
  badge.setAttribute('aria-label', badge.title);
}

async function renderDashboard() {
  const data = await api('/dashboard');
  state.dashboard = data;
  document.querySelector('#nav-orders').textContent = data.kpis.active;
  document.querySelector('#nav-stock').style.display = data.kpis.low_stock ? 'block' : 'none';
  app.innerHTML = `
    ${pageHead(`Dzień dobry, ${escapeHtml(state.auth.display_name.split(/\s+/)[0])}`, 'Pulpit warsztatu', new Date().toLocaleDateString('pl-PL', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }), `
      <button class="secondary-button" data-action="appointment">□ Zaplanuj wizytę</button>
      <button class="primary-button" data-action="order">＋ Nowe zlecenie</button>`)}
    <div class="kpi-grid">
      ${kpi('Aktywne zlecenia', data.kpis.active, '▤', 'orange', 'W toku')}
      ${kpi('Gotowe do odbioru', data.kpis.ready, '✓', 'green', 'Wymagają kontaktu')}
      ${kpi('Sprzedaż dzisiaj', money(data.kpis.revenue), '↗', 'blue', 'Brutto z dokumentów')}
      ${kpi('Należności po terminie', money(data.kpis.overdue), '!', 'red', 'Do kontaktu')}
      ${kpi('Niski stan magazynu', data.kpis.low_stock, '◇', 'yellow', 'Pozycje do zamówienia')}
    </div>
    <div class="dashboard-grid">
      <section class="panel">
        <header class="panel-header"><div><h2>Dzisiejszy terminarz</h2><p>${data.appointments.length} ${data.appointments.length === 1 ? 'zdarzenie' : 'zdarzeń'} na dziś</p></div><button class="ghost-button" data-route-link="calendar">Pełny terminarz →</button></header>
        <div class="panel-body">${timeline(data.appointments)}</div>
      </section>
      <section class="panel">
        <header class="panel-header"><div><h2>Szybkie działania</h2><p>Najczęstsze operacje w jednym miejscu</p></div></header>
        <div class="panel-body quick-actions">
          ${quickAction('order', '＋', 'Nowe zlecenie', 'Przyjmij auto')}
          ${quickAction('client', '◎', 'Dodaj klienta', 'Z pojazdem')}
          ${quickAction('appointment', '□', 'Zaplanuj wizytę', 'W terminarzu')}
          ${quickAction('message', '✉', 'Wyślij SMS', 'Do klienta')}
          ${quickAction('scan', '⌗', 'Skanuj dowód', 'Kamera lub zdjęcie')}
          ${quickAction('stock', '◇', 'Przyjmij towar', 'Ruch magazynowy')}
        </div>
      </section>
      <section class="panel span-2">
        <header class="panel-header"><div><h2>Ostatnie zlecenia</h2><p>Najważniejsze sprawy wymagające uwagi</p></div><button class="ghost-button" data-route-link="orders">Wszystkie zlecenia →</button></header>
        <div class="table-wrap">${ordersTable(data.orders, false)}</div>
      </section>
    </div>`;
}

const kpi = (label, value, icon, tone, note) => `<article class="kpi-card"><div class="kpi-top"><span>${label}</span><i class="kpi-icon ${tone}">${icon}</i></div><strong class="kpi-value mono">${value}</strong><div class="kpi-note">${note}</div></article>`;
const quickAction = (action, icon, title, note) => `<button class="quick-action" data-action="${action}"><span>${icon}</span><strong>${title}</strong><small>${note}</small></button>`;

function timeline(items) {
  if (!items.length) return '<div class="empty-state"><strong>Spokojny dzień</strong>Brak wizyt w terminarzu.</div>';
  return `<div class="timeline">${items.map(x => `
    <article class="timeline-item ${x.order_id ? 'clickable-row' : ''}" ${x.order_id ? `data-order-id="${x.order_id}" title="Otwórz zlecenie"` : ''} style="--item-color:${x.employee_color || '#4778e8'}">
      <span class="timeline-time mono">${dayTime(x.starts_at)}</span>
      <div><strong>${escapeHtml(x.title)}</strong><small>${escapeHtml(x.registration)} · ${escapeHtml(x.client_name)} · ${escapeHtml(x.employee_name || 'Nieprzypisane')}</small></div>
      ${statusBadge(x.status)}
    </article>`).join('')}</div>`;
}

function ordersTable(items, editable = true) {
  if (!items.length) return '<div class="empty-state"><strong>Brak zleceń</strong>Zmień filtry lub utwórz nowe zlecenie.</div>';
  const showAmounts = state.auth?.role !== 'worker';
  return `<table><thead><tr><th>Zlecenie</th><th>Klient i pojazd</th><th>Termin</th><th>Mechanik</th><th>Status</th>${showAmounts ? '<th>Wartość netto</th>' : ''}${editable ? '<th></th>' : ''}</tr></thead><tbody>${items.map(x => `
    <tr data-order-id="${x.id}" class="clickable-row" title="Otwórz zlecenie">
      <td><span class="cell-title mono">${escapeHtml(x.number)}</span><span class="cell-subtitle">${escapeHtml(x.title)} · <span class="priority ${x.priority.toLowerCase()}">${escapeHtml(x.priority)}</span></span></td>
      <td><span class="cell-title">${escapeHtml(x.client_name)}</span><span class="cell-subtitle">${escapeHtml(x.registration)} · ${escapeHtml(x.make)} ${escapeHtml(x.model)}</span></td>
      <td class="mono">${x.due_at ? `${shortDate(x.due_at)} · ${dayTime(x.due_at)}` : 'Bez terminu'}</td>
      <td><span class="employee"><i class="employee-dot" style="background:${x.employee_color || '#c9ced6'}"></i>${escapeHtml(x.employee_name || 'Nieprzypisane')}</span></td>
      <td>${statusBadge(x.status)}</td>${showAmounts ? `<td class="amount mono">${money(x.net_total)}</td>` : ''}
      ${editable ? `<td><div class="row-actions">${orderLockedForUser(x.status) ? '' : `<button class="small-button" data-order-status="${x.id}" title="Zmień status">•••</button>`}</div></td>` : ''}
    </tr>`).join('')}</tbody></table>`;
}

async function renderOrders() {
  const worker = state.auth?.role === 'worker';
  const limit = state.ordersLimit || 100;
  const archived = state.ordersArchived ? '&archived=1' : '';
  const orders = await api(`/orders?limit=${limit}${archived}`);
  const archiveToggle = worker ? '' : `<button class="secondary-button ${state.ordersArchived ? 'active' : ''}" data-toggle-archived-orders>${state.ordersArchived ? 'Aktywne' : 'Archiwum'}</button>`;
  const actions = worker ? '' : `${archiveToggle}<button class="primary-button" data-action="order">＋ Nowe zlecenie</button>`;
  const filters = worker ? ['Wszystkie','Nowe','Diagnostyka','W realizacji','Oczekuje na części'] : ['Wszystkie','Nowe','Diagnostyka','W realizacji','Oczekuje na części','Gotowe do odbioru','Zakończone'];
  app.innerHTML = `
    ${pageHead('Obsługa serwisu', worker ? 'Moje aktywne zlecenia' : (state.ordersArchived ? 'Zlecenia — archiwum' : 'Zlecenia warsztatowe'), worker ? 'Tylko pojazdy przypisane do Ciebie i pozostające w pracy.' : (state.ordersArchived ? 'Zlecenia zarchiwizowane. Otwórz, aby przywrócić.' : 'Pełna kontrola prac, kosztów, części i odpowiedzialności zespołu.'), actions)}
    <section class="panel">
      <div class="toolbar"><div class="toolbar-group"><label class="search-input"><span>⌕</span><input id="orders-search" placeholder="Numer, klient, rejestracja…"></label></div><div class="summary-strip"><span>Aktywne <strong>${orders.filter(x => !['Zakończone','Anulowane'].includes(x.status)).length}</strong></span>${worker ? `<span>Przypisane do mnie</span>` : `<span>Wartość <strong>${money(orders.reduce((sum,x) => sum + x.net_total, 0))}</strong></span>`}</div></div>
      ${state.ordersArchived ? '' : `<div class="toolbar"><div class="toolbar-group filters" id="order-filters">${filters.map((x,i) => `<button class="filter-button ${i === 0 ? 'active' : ''}" data-order-filter="${i ? x : ''}">${x}</button>`).join('')}</div></div>`}
      <div class="table-wrap" id="orders-table">${ordersTable(orders)}</div>${loadMoreButton('orders', orders.length, limit)}
    </section>`;
}

async function renderClients() {
  const worker = state.auth?.role === 'worker';
  const limit = state.clientsLimit || 100;
  const archived = state.clientsArchived ? '&archived=1' : '';
  const clients = await api(`/clients?limit=${limit}${archived}`);
  const archiveToggle = worker ? '' : `<button class="secondary-button ${state.clientsArchived ? 'active' : ''}" data-toggle-archived-clients>${state.clientsArchived ? 'Aktywni' : 'Archiwum'}</button>`;
  app.innerHTML = `
    ${pageHead('CRM', worker ? 'Klienci aktywnych zleceń' : (state.clientsArchived ? 'Klienci — archiwum' : 'Klienci i pojazdy'), worker ? 'Kontakty powiązane z aktualnie przypisanymi pojazdami.' : (state.clientsArchived ? 'Klienci zarchiwizowani. Otwórz, aby przywrócić.' : 'Historia kontaktów, napraw, pojazdów i rozliczeń w jednej kartotece.'), worker ? '' : `${archiveToggle}<button class="secondary-button" data-action="scan">⌗ Skanuj dowód</button><button class="primary-button" data-action="client">＋ Dodaj klienta</button>`)}
    <section class="panel"><div class="toolbar"><label class="search-input"><span>⌕</span><input id="client-search" placeholder="Szukaj klienta, telefonu, firmy…"></label><div class="summary-strip"><span>Klienci <strong>${clients.length}</strong></span><span>Pojazdy <strong>${clients.reduce((s,x)=>s+x.vehicle_count,0)}</strong></span></div></div>
    <div class="client-grid" id="client-grid">${clients.map(clientCard).join('')}</div>${loadMoreButton('clients', clients.length, limit)}</section>`;
}

const clientCard = c => `<article class="client-card" data-client-id="${c.id}" data-search="${escapeHtml(`${c.name} ${c.phone} ${c.company}`.toLowerCase())}">
  <div class="client-card-head"><div style="display:flex;align-items:center;gap:10px"><span class="client-avatar">${initials(c.name)}</span><div><h3>${escapeHtml(c.name)}</h3><p>${escapeHtml(c.company || c.email || 'Klient indywidualny')}</p></div></div><span>›</span></div>
  <div class="client-stats"><span>Pojazdy<strong>${c.vehicle_count}</strong></span><span>Zlecenia<strong>${c.order_count}</strong></span>${state.auth?.role === 'worker' ? '' : `<span>Obrót zakończony<strong>${money(c.lifetime_value)}</strong></span>`}</div></article>`;

function plannerEmployees(items) {
  const employees = [...state.bootstrap.employees];
  if (state.auth?.role !== 'worker' && (!employees.length || items.some(item => !item.employee_id))) employees.push({id:'',name:'Nieprzypisane',role:'Do przydzielenia',color:'#98a2b3'});
  return employees;
}

function plannerEvent(item, compact = false) {
  return `<article class="planner-event ${item.order_id ? 'clickable-row' : ''}" ${item.order_id ? `data-order-id="${item.order_id}" title="Otwórz zlecenie"` : ''} style="--item-color:${item.employee_color || '#98a2b3'}">
    <span class="mono">${dayTime(item.starts_at)}</span><strong>${escapeHtml(item.title)}</strong>${compact ? '' : `<small>${escapeHtml(item.registration)} · ${escapeHtml(item.client_name)}</small>`}
  </article>`;
}

function dayPlanner(items, day) {
  const employees = plannerEmployees(items);
  return `<div class="day-planner" style="--planner-columns:${Math.max(employees.length,1)}">${employees.map(employee => {
    const assigned = items.filter(item => String(item.employee_id || '') === String(employee.id || ''));
    return `<section class="employee-lane"><header><i style="background:${employee.color || '#98a2b3'}"></i><div><strong>${escapeHtml(employee.name)}</strong><small>${escapeHtml(employee.role || '')} · ${assigned.length} zdarzeń</small></div></header><div class="employee-lane-events">${assigned.length ? assigned.map(item => plannerEvent(item)).join('') : '<p>Brak zaplanowanych prac</p>'}</div>${state.auth?.role === 'worker' ? '' : `<button class="lane-plan-button" data-plan-date="${day}" data-plan-employee="${employee.id || ''}">＋ Zaplanuj</button>`}</section>`;
  }).join('')}</div>`;
}

function weekPlanner(items, start) {
  const days = Array.from({length:7},(_,index)=>{const value=new Date(start);value.setDate(start.getDate()+index);return value;});
  const employees = plannerEmployees(items);
  return `<div class="week-planner-wrap"><div class="week-planner" style="--planner-rows:${Math.max(employees.length,1)}">
    <div class="week-planner-corner">Pracownik</div>${days.map(day => { const iso=isoDate(day); const count=items.filter(item=>String(item.starts_at||'').slice(0,10)===iso).length; return `<button class="week-day-head" data-calendar-open-day="${iso}"><span>${day.toLocaleDateString('pl-PL',{weekday:'short'})}</span><strong>${day.getDate()}</strong><small>${count} zd.</small></button>`}).join('')}
    ${employees.map(employee => `<div class="week-employee"><i style="background:${employee.color || '#98a2b3'}"></i><strong>${escapeHtml(employee.name)}</strong><small>${escapeHtml(employee.role || '')}</small></div>${days.map(day => { const iso=isoDate(day); const assigned=items.filter(item=>String(item.employee_id||'')===String(employee.id||'')&&String(item.starts_at||'').slice(0,10)===iso); return `<div class="week-cell">${assigned.map(item=>plannerEvent(item,true)).join('')}${state.auth?.role==='worker'?'':`<button data-plan-date="${iso}" data-plan-employee="${employee.id||''}" aria-label="Zaplanuj dla ${escapeHtml(employee.name)} ${iso}">＋</button>`}</div>`}).join('')}`).join('')}
  </div></div>`;
}

async function renderCalendar() {
  const day = state.calendarDate || state.bootstrap.today;
  const base = new Date(`${day}T12:00`);
  const view = state.calendarView || 'month';
  let content = '';
  let periodLabel = '';
  if (view === 'month') {
    const monthBase = state.calendarMonth ? new Date(`${state.calendarMonth}-01T12:00`) : new Date(base.getFullYear(), base.getMonth(), 1, 12);
    state.calendarMonth = `${monthBase.getFullYear()}-${String(monthBase.getMonth()+1).padStart(2,'0')}`;
    const monthStart = new Date(monthBase.getFullYear(), monthBase.getMonth(), 1, 12);
    const gridStart = new Date(monthStart); gridStart.setDate(1 - ((monthStart.getDay()+6)%7));
    const gridEnd = new Date(gridStart); gridEnd.setDate(gridStart.getDate()+41);
    const [items, monthItems] = await Promise.all([api(`/appointments?date=${day}`),api(`/appointments?date_from=${isoDate(gridStart)}&date_to=${isoDate(gridEnd)}`)]);
    const eventCounts = monthItems.reduce((counts,item) => { const key=String(item.starts_at||'').slice(0,10); counts[key]=(counts[key]||0)+1; return counts; },{});
    const days = Array.from({length:42},(_,i)=>{const d=new Date(gridStart);d.setDate(gridStart.getDate()+i);return d;});
    periodLabel = monthBase.toLocaleDateString('pl-PL',{month:'long',year:'numeric'});
    content = `<section class="panel month-calendar"><div class="month-weekdays">${['Pon','Wt','Śr','Czw','Pt','Sob','Niedz'].map(x=>`<span>${x}</span>`).join('')}</div><div class="month-grid">${days.map(d => { const iso=isoDate(d); const count=eventCounts[iso]||0; const outside=d.getMonth()!==monthBase.getMonth(); return `<button class="month-day ${iso===day?'active':''} ${outside?'outside':''}" data-day="${iso}" aria-label="${d.toLocaleDateString('pl-PL',{day:'numeric',month:'long'})}${count?`, ${count} zdarzeń`:''}"><span>${d.getDate()}</span>${count?`<b>${count}</b>`:'<i></i>'}</button>`}).join('')}</div></section><section class="panel"><header class="panel-header"><div><h2>${base.toLocaleDateString('pl-PL',{weekday:'long',day:'numeric',month:'long'})}</h2><p>${items.length} zdarzeń · wizyty, zakończenia i wydania pojazdów</p></div></header><div class="panel-body">${timeline(items)}</div></section>`;
  } else if (view === 'week') {
    const monday = new Date(base); monday.setDate(base.getDate()-((base.getDay()+6)%7));
    const sunday = new Date(monday); sunday.setDate(monday.getDate()+6);
    const items = await api(`/appointments?date_from=${isoDate(monday)}&date_to=${isoDate(sunday)}`);
    periodLabel = `${monday.toLocaleDateString('pl-PL',{day:'numeric',month:'short'})} – ${sunday.toLocaleDateString('pl-PL',{day:'numeric',month:'short',year:'numeric'})}`;
    content = `<section class="panel planner-panel">${weekPlanner(items,monday)}</section>`;
  } else {
    const items = await api(`/appointments?date=${day}`);
    periodLabel = base.toLocaleDateString('pl-PL',{weekday:'long',day:'numeric',month:'long',year:'numeric'});
    content = `<section class="panel planner-panel">${dayPlanner(items,day)}</section>`;
  }
  app.innerHTML = `
    ${pageHead('Planowanie', state.auth?.role === 'worker' ? 'Mój terminarz' : 'Planer zespołu', state.auth?.role === 'worker' ? 'Wizyty i zadania przypisane do Ciebie.' : 'Przydzielaj prace i kontroluj obciążenie pracowników.', state.auth?.role === 'worker' ? '' : '<button class="primary-button" data-action="appointment">＋ Nowa wizyta</button>')}
    <section class="calendar-toolbar"><div class="calendar-view-switch">${[['day','Dzień'],['week','Tydzień'],['month','Miesiąc']].map(([key,label])=>`<button class="${view===key?'active':''}" data-calendar-view="${key}">${label}</button>`).join('')}</div><div class="calendar-period-nav"><button class="icon-button" data-calendar-shift="-1" aria-label="Poprzedni okres">‹</button><strong>${periodLabel}</strong><button class="icon-button" data-calendar-shift="1" aria-label="Następny okres">›</button></div><button class="secondary-button" id="calendar-today">Dzisiaj</button></section>
    ${content}`;
}

async function renderInventory() {
  const limit = state.inventoryLimit || 100;
  const items = await api(`/inventory?limit=${limit}`);
  state.inventoryItems = items;
  const low = items.filter(x => x.available <= x.min_quantity);
  const worker = state.auth?.role === 'worker';
  app.innerHTML = `
    ${pageHead('Gospodarka magazynowa', 'Magazyn części', worker ? 'Dostępność części i ich lokalizacja.' : 'Stany, marże i adresy magazynowe bez dodatkowego programu.', worker ? '' : `<button class="secondary-button">⌗ Skanuj kod</button><button class="primary-button" data-action="stock">＋ Przyjmij towar</button>`)}
    <div class="kpi-grid">${kpi('Pozycje magazynowe', items.length, '◇','blue','Magazyn główny')}${kpi('Wymagają zamówienia', low.length, '!','red','Stan ≤ minimum')}${worker ? '' : `${kpi('Wartość zakupu', money(items.reduce((s,x)=>s+x.quantity*x.purchase_price,0)), '↘','orange','Bieżący stan')}${kpi('Wartość sprzedaży', money(items.reduce((s,x)=>s+x.quantity*x.sale_price,0)), '↗','green','Potencjalna')}`}</div>
    <section class="panel"><div class="toolbar"><label class="search-input"><span>⌕</span><input id="stock-search" placeholder="Nazwa, SKU, kod kreskowy…"></label><div class="toolbar-group filters"><button class="filter-button active" data-stock-filter="all">Wszystkie</button><button class="filter-button" data-stock-filter="low">Niski stan (${low.length})</button></div></div>
    <div class="table-wrap" id="stock-table">${inventoryTable(items)}</div>${loadMoreButton('inventory', items.length, limit)}</section>`;
}

function loadMoreButton(view, count, limit) {
  return count >= limit ? `<div class="load-more"><button class="secondary-button" data-load-more="${view}">Pokaż więcej</button></div>` : '';
}

function inventoryTable(items) {
  const worker = state.auth?.role === 'worker';
  return `<table><thead><tr><th>Towar</th><th>Lokalizacja</th><th>Dostępność</th>${worker ? '' : '<th>Zakup</th><th>Sprzedaż</th><th>Marża</th><th></th>'}</tr></thead><tbody>${items.map(x => {
    const low = x.available <= x.min_quantity; const pct = Math.min(100, (x.available / Math.max(x.min_quantity*2,1))*100);
    return `<tr data-stock-row data-low="${low}" data-search="${escapeHtml(`${x.name} ${x.sku} ${x.barcode}`.toLowerCase())}"><td><span class="cell-title">${escapeHtml(x.name)}</span><span class="cell-subtitle mono">${escapeHtml(x.sku)} · ${escapeHtml(x.category)}</span></td><td><span class="cell-title">${escapeHtml(x.warehouse)}</span><span class="cell-subtitle">Regał ${escapeHtml(x.location)}</span></td><td><div class="stock-level ${low?'low':''}"><span class="mono"><strong>${x.available}</strong> dostępne</span><div><i style="width:${pct}%"></i></div></div></td>${worker ? '' : `<td>${money(x.purchase_price)}</td><td><strong>${money(x.sale_price)}</strong></td><td>${x.markup}%</td><td><div class="row-actions"><button class="small-button" data-issue-stock="${x.id}" title="Wydaj na zlecenie" ${x.available > 0 ? '' : 'disabled'}>→ Zlecenie</button><button class="small-button" data-stock-delta="-1" data-stock-id="${x.id}">−</button><button class="small-button" data-stock-delta="1" data-stock-id="${x.id}">＋</button></div></td>`}</tr>`;
  }).join('')}</tbody></table>`;
}

function issueStockForm(item, orders) {
  const active = orders.filter(order => !['Zakończone', 'Anulowane'].includes(order.status));
  if (!active.length) return null;
  return `<form id="issue-stock-form" class="stack-form" data-sku="${escapeHtml(item.sku)}" data-name="${escapeHtml(item.name)}">
    <div class="detail-hero"><div><h3>${escapeHtml(item.name)}</h3><p class="mono">${escapeHtml(item.sku)} · dostępne ${item.available}</p></div></div>
    <label>Zlecenie *<select name="order_id" required>${active.map(order => `<option value="${order.id}">${escapeHtml(`${order.number} · ${order.registration} · ${order.client_name} · ${order.status}`)}</option>`).join('')}</select></label>
    <div class="form-grid"><label>Ilość (szt.) *<input name="quantity" type="number" min="1" step="1" max="${Math.floor(item.available)}" value="1" required></label><label>Cena sprzedaży netto *<input name="unit_price" type="number" min="0" step="0.01" value="${Number(item.sale_price || 0)}" required></label></div>
    <div class="form-footer"><button type="button" class="secondary-button" data-close-modal>Anuluj</button><button class="primary-button">Wydaj na zlecenie</button></div>
  </form>`;
}

async function openIssueStockModal(stockId) {
  const item = (state.inventoryItems || []).find(x => String(x.id) === String(stockId));
  if (!item) return;
  if (!(item.available > 0)) return toast('Brak dostępnej ilości na magazynie');
  const orders = await api('/orders');
  const form = issueStockForm(item, orders);
  if (!form) return toast('Brak aktywnych zleceń. Najpierw utwórz lub otwórz zlecenie.');
  openModal({ title: 'Wydaj część na zlecenie', eyebrow: 'Magazyn → zlecenie', content: form });
}

function inventoryForm() {
  return `<form id="inventory-form" class="stack-form">
    <div class="form-grid"><label>Kod / SKU<input name="sku" required></label><label>Nazwa części<input name="name" required></label></div>
    <div class="form-grid"><label>Kategoria<input name="category" placeholder="Filtry, hamulce, oleje..." required></label><label>Kod kreskowy<input name="barcode"></label></div>
    <div class="form-grid"><label>Magazyn<input name="warehouse" value="Główny" required></label><label>Lokalizacja<input name="location" placeholder="A-01-03"></label></div>
    <div class="form-grid"><label>Ilość<input name="quantity" type="number" min="0" step="0.01" value="1" required></label><label>Stan minimalny<input name="min_quantity" type="number" min="0" step="0.01" value="0"></label></div>
    <div class="form-grid"><label>Cena zakupu netto<input name="purchase_price" type="number" min="0" step="0.01" value="0"></label><label>Cena sprzedaży netto<input name="sale_price" type="number" min="0" step="0.01" value="0"></label></div>
    <div class="form-footer"><button type="button" class="secondary-button" data-close-modal>Anuluj</button><button class="primary-button">Dodaj do magazynu</button></div>
  </form>`;
}

async function renderAdmin() {
  if (state.auth?.role !== 'admin') {
    location.hash = 'dashboard';
    return;
  }
  const [users, employees, notificationSettings, audit] = await Promise.all([api('/admin/users'), api('/admin/employees'), api('/admin/notification-settings'), api('/admin/audit?limit=100').catch(() => [])]);
  state.adminData = { users, employees, notificationSettings };
  app.innerHTML = `
    ${pageHead('Bezpieczeństwo i zespół', 'Administracja', 'Konta dostępu są oddzielone od kart pracowników.', `<button class="secondary-button" data-action="employee">＋ Pracownik</button><button class="primary-button" data-action="user">＋ Konto użytkownika</button>`)}
    <div class="admin-grid">
      ${notificationSettingsForm(notificationSettings)}
      <section class="panel"><header class="panel-header"><div><h2>Użytkownicy systemu</h2><p>${users.length} kont · administrator, doradca i pracownik</p></div></header><div class="table-wrap"><table><thead><tr><th>Użytkownik</th><th>Login</th><th>Poziom dostępu</th><th>Status</th><th></th></tr></thead><tbody>${users.map(user => `<tr><td><span class="cell-title">${escapeHtml(user.display_name)}</span><span class="cell-subtitle">${escapeHtml(user.employee_name || 'Bez powiązania z pracownikiem')}</span></td><td class="mono">${escapeHtml(user.username)}</td><td><span class="role-badge ${user.role}">${({admin:'Administrator',advisor:'Doradca',worker:'Pracownik'})[user.role] || user.role}</span></td><td>${user.active ? statusBadge('Aktywne') : statusBadge('Zablokowane')}</td><td><button class="small-button" data-edit-user="${user.id}">Edytuj</button></td></tr>`).join('')}</tbody></table></div></section>
      <section class="panel"><header class="panel-header"><div><h2>Pracownicy</h2><p>Karty zespołu, przydzielanie prac i zasady wynagrodzeń</p></div></header><div class="table-wrap"><table><thead><tr><th>Pracownik</th><th>Stanowisko</th><th>Stawka / premia</th><th>Zlecenia</th><th></th></tr></thead><tbody>${employees.map(employee => `<tr><td><span class="employee-dot" style="background:${employee.color}"></span><strong>${escapeHtml(employee.name)}</strong></td><td>${escapeHtml(employee.role)}</td><td>${money(employee.hourly_rate)} / j.<span class="cell-subtitle">${employee.labor_commission}% od prac</span></td><td>${employee.order_count}</td><td><button class="small-button" data-edit-employee="${employee.id}">Edytuj</button></td></tr>`).join('')}</tbody></table></div></section>
      ${auditPanel(audit)}
    </div>`;
}

const AUDIT_ACTION_LABELS = {
  'order.create':'Utworzenie zlecenia','order.update':'Zmiana zlecenia',
  'client.create':'Nowy klient','invoice.create':'Dokument sprzedaży',
  'purchase.create':'Zakup','purchase.import':'Import XML zakupu',
  'inventory.create':'Nowa pozycja magazynu','inventory.adjust':'Korekta magazynu',
  'user.create':'Nowe konto','user.update':'Zmiana konta',
  'employee.create':'Nowy pracownik','employee.update':'Zmiana pracownika',
  'client.archive':'Archiwizacja klienta','client.restore':'Przywrócenie klienta',
  'vehicle.archive':'Archiwizacja pojazdu','vehicle.restore':'Przywrócenie pojazdu',
};
const auditWhen = value => value ? new Date(`${value}`.replace(' ','T')).toLocaleString('pl-PL',{day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit'}) : '—';

function auditPanel(entries) {
  return `<section class="panel span-2"><header class="panel-header"><div><h2>Dziennik zdarzeń</h2><p>Ostatnie zmiany w systemie: kto, kiedy i co zmienił</p></div></header>
    <div class="table-wrap">${entries.length ? `<table><thead><tr><th>Kiedy</th><th>Użytkownik</th><th>Zdarzenie</th><th>Szczegóły</th></tr></thead><tbody>${entries.map(item => `<tr><td class="mono">${auditWhen(item.at)}</td><td>${escapeHtml(item.username || '—')}</td><td><span class="cell-title">${escapeHtml(AUDIT_ACTION_LABELS[item.action] || item.action)}</span>${item.entity_id ? `<span class="cell-subtitle mono">#${item.entity_id}</span>` : ''}</td><td>${escapeHtml(item.summary || '')}</td></tr>`).join('')}</tbody></table>` : '<div class="empty-state"><strong>Brak zdarzeń</strong>Dziennik jest pusty.</div>'}</div></section>`;
}

function notificationSettingsForm(settings) {
  const recent = settings.recent_deliveries || [];
  return `<section class="panel notification-settings"><header class="panel-header"><div><h2>Hermes · powiadomienia Telegram</h2><p>Kontrola terminów i zleceń bez zmian · sprawdzanie co 5 minut</p></div>${settings.enabled ? statusBadge('Aktywne') : statusBadge('Wyłączone')}</header>
    <form id="notification-settings-form" class="panel-body stack-form">
      <label class="notification-toggle"><input type="checkbox" name="enabled" ${settings.enabled ? 'checked' : ''}><span><strong>Włącz automatyczne powiadomienia</strong><small>Hermes wysyła jedną zbiorczą wiadomość i pilnuje, aby nie powtarzać jej zbyt często.</small></span></label>
      <div class="form-grid">
        <label class="field full"><span>Cel Telegram</span><input name="telegram_target" value="${escapeHtml(settings.telegram_target)}" placeholder="telegram albo telegram:-1001234567890" required><small>Prywatny czat: telegram. Grupa: telegram:-100…</small></label>
        <label><span>Termin zbliża się za</span><input type="number" name="due_soon_hours" min="0.25" max="168" step="0.25" value="${settings.due_soon_hours}" required><small>godz.</small></label>
        <label><span>Diagnostyka bez zmian</span><input type="number" name="diagnostic_stale_hours" min="0.25" max="720" step="0.25" value="${settings.diagnostic_stale_hours}" required><small>godz.</small></label>
        <label><span>Oczekiwanie na części</span><input type="number" name="parts_stale_hours" min="0.25" max="2160" step="0.25" value="${settings.parts_stale_hours}" required><small>godz.</small></label>
        <label><span>Inny status bez zmian</span><input type="number" name="general_stale_hours" min="0.25" max="720" step="0.25" value="${settings.general_stale_hours}" required><small>godz.</small></label>
        <label><span>Gotowe · kontakt z klientem</span><input type="number" name="ready_pickup_hours" min="0.25" max="720" step="0.25" value="${settings.ready_pickup_hours}" required><small>godz.</small></label>
        <label><span>Nie powtarzaj przez</span><input type="number" name="cooldown_hours" min="0.25" max="720" step="0.25" value="${settings.cooldown_hours}" required><small>godz.</small></label>
        <label><span>Cisza od</span><input type="time" name="quiet_start" value="${escapeHtml(settings.quiet_start)}" required></label>
        <label><span>Cisza do</span><input type="time" name="quiet_end" value="${escapeHtml(settings.quiet_end)}" required></label>
      </div>
      <div class="form-actions"><span>${recent.length ? `Ostatnia wysyłka: ${escapeHtml(recent[0].sent_at)} · ${escapeHtml(recent[0].number)}` : 'Brak wysłanych powiadomień.'}</span><button class="primary-button" type="submit">Zapisz ustawienia</button></div>
    </form>
  </section>`;
}

function userForm(user = {}) {
  const editing = Boolean(user.id);
  const employees = state.adminData?.employees || state.bootstrap.employees;
  const selectedRole = user.role || 'advisor';
  const usesPin = selectedRole !== 'admin';
  return `<form id="${editing ? 'user-edit-form' : 'user-form'}" data-id="${user.id || ''}" class="stack-form">
    <div class="form-grid"><label>Imię i nazwisko<input name="display_name" value="${escapeHtml(user.display_name || '')}" required></label>${editing ? `<label>Login<input value="${escapeHtml(user.username)}" disabled></label>` : '<label>Login<input name="username" minlength="3" maxlength="40" pattern="[a-zA-Z0-9._-]+" required></label>'}</div>
    <div class="form-grid"><label>Poziom dostępu<select name="role" data-user-role><option value="advisor" ${selectedRole === 'advisor' ? 'selected' : ''}>Doradca · PIN</option><option value="worker" ${selectedRole === 'worker' ? 'selected' : ''}>Pracownik · PIN</option><option value="admin" ${selectedRole === 'admin' ? 'selected' : ''}>Administrator</option></select></label><label>Powiązany pracownik<select name="employee_id" data-user-employee ${selectedRole === 'worker' ? 'required' : ''}><option value="">Brak powiązania</option>${employees.map(employee => `<option value="${employee.id}" ${String(user.employee_id) === String(employee.id) ? 'selected' : ''}>${escapeHtml(employee.name)} · ${escapeHtml(employee.role)}</option>`).join('')}</select></label></div>
    <label>${editing ? 'Nowe hasło / PIN (pozostaw puste bez zmiany)' : 'Hasło / PIN'}<input name="password" data-user-credential type="password" autocomplete="new-password" ${usesPin ? 'inputmode="numeric" pattern="[0-9]{4}" minlength="4" maxlength="4"' : 'minlength="10"'} ${editing ? '' : 'required'}><small data-credential-help>${usesPin ? 'Dokładnie 4 cyfry.' : 'Minimum 10 znaków, co najmniej jedna litera i jedna cyfra.'}</small></label>
    ${editing ? `<label class="check-row"><input name="active" type="checkbox" ${user.active ? 'checked' : ''}> Konto aktywne</label>` : ''}
    ${menuAccessFieldset(selectedRole, editing ? (user.menu || ROLE_MENU_PRESET[selectedRole] || []) : (ROLE_MENU_PRESET[selectedRole] || []))}
    <div class="form-footer"><button type="button" class="secondary-button" data-close-modal>Anuluj</button><button class="primary-button">${editing ? 'Zapisz zmiany' : 'Utwórz konto'}</button></div>
  </form>`;
}

function employeeForm(employee = {}) {
  return `<form id="${employee.id ? 'employee-edit-form' : 'employee-form'}" data-id="${employee.id || ''}" class="stack-form">
    <label>Imię i nazwisko<input name="name" value="${escapeHtml(employee.name || '')}" required></label>
    <div class="form-grid"><label>Stanowisko<input name="role" value="${escapeHtml(employee.role || '')}" placeholder="Mechanik, doradca serwisowy..." required></label><label>Kolor w terminarzu<input name="color" type="color" value="${escapeHtml(employee.color || '#2563eb')}"></label></div>
    <div class="form-grid"><label>Stawka za jednostkę / r-g<input name="hourly_rate" type="number" min="0" step="0.01" value="${Number(employee.hourly_rate || 0)}"><small>Kwota doliczana za każdą jednostkę pracy.</small></label><label>Premia od wartości prac (%)<input name="labor_commission" type="number" min="0" max="100" step="0.01" value="${Number(employee.labor_commission || 0)}"><small>Opcjonalny procent od sprzedaży usług.</small></label></div>
    <div class="form-footer"><button type="button" class="secondary-button" data-close-modal>Anuluj</button><button class="primary-button">${employee.id ? 'Zapisz zmiany' : 'Dodaj pracownika'}</button></div>
  </form>`;
}

async function renderTires() {
  const items = await api('/tires');
  app.innerHTML = `
    ${pageHead('Sezonowa logistyka', 'Przechowalnia opon', 'Każdy komplet przypisany do klienta, pojazdu i konkretnego miejsca.', `<button class="secondary-button">Drukuj etykiety</button><button class="primary-button">＋ Przyjmij opony</button>`)}
    <section class="panel"><div class="toolbar"><label class="search-input"><span>⌕</span><input id="tire-search" placeholder="Klient, rejestracja, lokalizacja…"></label><div class="summary-strip"><span>Komplety <strong>${items.length}</strong></span><span>Do kontroli <strong>${items.filter(x=>Math.min(x.tread_front,x.tread_rear)<4).length}</strong></span></div></div>
    <div class="tire-grid" id="tire-grid">${items.map(tireCard).join('')}</div></section>`;
}

const tireCard = x => `<article class="tire-card" data-search="${escapeHtml(`${x.client_name} ${x.registration} ${x.location}`.toLowerCase())}"><div class="tire-visual"><span class="tire-icon">${x.season==='Zimowe'?'❄':'☼'}</span>${statusBadge(x.status)}</div><h3>${escapeHtml(x.brand)} · ${escapeHtml(x.size)}</h3><p>${escapeHtml(x.season)} · ${escapeHtml(x.registration)} · ${escapeHtml(x.make)} ${escapeHtml(x.model)}</p><div class="tread"><div><span>Bieżnik przód</span><strong class="${x.tread_front<4?'warn':''}">${x.tread_front} mm</strong></div><div><span>Bieżnik tył</span><strong class="${x.tread_rear<4?'warn':''}">${x.tread_rear} mm</strong></div></div><div class="location-tag"><span>${escapeHtml(x.client_name)}</span><strong>⌖ ${escapeHtml(x.location)}</strong></div></article>`;

async function renderSales() {
  const [items, orders] = await Promise.all([api('/invoices'), api('/orders')]);
  state.salesOrders = orders;
  app.innerHTML = `
    ${pageHead('Finanse', 'Dokumenty sprzedaży', 'Faktury, paragony, płatności i należności w jednym rejestrze.', `<button class="primary-button" data-action="invoice">＋ Wystaw dokument</button>`)}
    <div class="kpi-grid">${kpi('Sprzedaż brutto',money(items.reduce((s,x)=>s+x.gross,0)),'↗','green','Widoczne dokumenty')}${kpi('Opłacone',money(items.filter(x=>x.status==='Opłacona').reduce((s,x)=>s+x.gross,0)),'✓','blue','Rozliczone')}${kpi('Do zapłaty',money(items.filter(x=>x.status==='Do zapłaty').reduce((s,x)=>s+x.gross,0)),'◷','yellow','W terminie')}${kpi('Po terminie',money(items.filter(x=>x.status==='Po terminie').reduce((s,x)=>s+x.gross,0)),'!','red','Wymaga kontaktu')}${kpi('Dokumenty',items.length,'▧','orange','FV i paragony')}</div>
    <section class="panel"><div class="table-wrap">${financeTable(items)}</div></section>`;
}

function financeTable(items) { return `<table><thead><tr><th>Dokument</th><th>Kontrahent</th><th>Wystawiono</th><th>Termin</th><th>Status</th><th>Netto</th><th>Brutto</th><th></th></tr></thead><tbody>${items.map(x=>`<tr><td><span class="cell-title mono">${escapeHtml(x.number)}</span><span class="cell-subtitle">${escapeHtml(x.kind)} · ${escapeHtml(x.currency)}${x.order_number ? ` · ${escapeHtml(x.order_number)}` : ''}</span></td><td>${escapeHtml(x.client_name)}</td><td>${shortDate(x.issued_at)}</td><td>${shortDate(x.due_at)}</td><td>${statusBadge(x.status)}</td><td>${money(x.net,x.currency)}</td><td class="amount">${money(x.gross,x.currency)}</td><td><button class="small-button" data-print-invoice="${x.id}">Drukuj</button></td></tr>`).join('')}</tbody></table>`; }

async function renderPurchases() {
  const [items, inventory] = await Promise.all([api('/purchases'), api('/inventory')]);
  state.purchaseInventory = inventory;
  app.innerHTML = `${pageHead('Zaopatrzenie', 'Rachunki zakupowe', 'Każdy zapisany zakup tworzy przyjęcie magazynowe.', `<label class="secondary-button file-button">⇧ Importuj XML HART<input id="hart-purchase-file" type="file" accept=".xml,text/xml,application/xml"></label><button class="primary-button" data-action="purchase">＋ Dodaj zakup</button>`)}<section class="panel"><div class="table-wrap"><table><thead><tr><th>Dokument</th><th>Dostawca</th><th>Data</th><th>Status</th><th>Pozycje</th><th>Netto</th><th>Brutto</th><th></th></tr></thead><tbody>${items.map(x=>`<tr><td class="cell-title mono">${escapeHtml(x.number)}</td><td>${escapeHtml(x.supplier)}</td><td>${shortDate(x.issued_at)}</td><td>${statusBadge(x.status)}</td><td>${Number(x.item_quantity).toLocaleString('pl-PL')}</td><td class="amount">${money(x.net,x.currency)}</td><td class="amount">${money(x.gross,x.currency)}</td><td><div class="row-actions"><button class="small-button" data-view-purchase="${x.id}">Otwórz</button><button class="small-button" data-export-purchase="${x.id}">XML</button></div></td></tr>`).join('')}</tbody></table></div></section>`;
}

function invoiceForm() {
  const today = new Date().toISOString().slice(0,10);
  const due = new Date(); due.setDate(due.getDate()+7);
  return `<form id="invoice-form" class="stack-form">
    <div class="form-grid"><label>Typ dokumentu<select name="kind"><option>FV</option><option>Paragon</option><option>Pro forma</option></select></label><label>Numer dokumentu<input name="number" placeholder="Zostaw puste, aby nadać automatycznie"></label></div>
    <label>Zlecenie<select name="order_id" id="invoice-order"><option value="">Bez powiązania ze zleceniem</option>${state.salesOrders.map(order=>`<option value="${order.id}" data-client="${order.client_id}" data-net="${order.net_total}">${escapeHtml(order.number)} · ${escapeHtml(order.client_name)} · ${escapeHtml(order.registration)}</option>`).join('')}</select></label>
    <label>Klient<select name="client_id" id="invoice-client" required>${clientOptions()}</select></label>
    <div class="form-grid"><label>Data wystawienia<input name="issued_at" type="date" value="${today}" required></label><label>Termin płatności<input name="due_at" type="date" value="${due.toISOString().slice(0,10)}" required></label></div>
    <div class="form-grid three"><label>Netto<input name="net" id="invoice-net" type="number" min="0" step="0.01" value="0" required></label><label>VAT %<input name="vat" type="number" min="0" max="100" step="0.01" value="23" required></label><label>Status<select name="status"><option>Do zapłaty</option><option>Opłacona</option><option>Po terminie</option></select></label></div>
    <div class="form-footer"><button type="button" class="secondary-button" data-close-modal>Anuluj</button><button class="primary-button">Wystaw dokument</button></div>
  </form>`;
}

function purchaseItemRow(item = {}) {
  return `<div class="purchase-item-row" data-purchase-item>
    <input class="purchase-sku" value="${escapeHtml(item.sku || '')}" placeholder="SKU" required>
    <input class="purchase-name" value="${escapeHtml(item.name || '')}" placeholder="Nazwa części" required>
    <input class="purchase-category" value="${escapeHtml(item.category || 'Inne')}" placeholder="Kategoria" required>
    <input class="purchase-qty" type="number" min="0.01" step="0.01" value="${item.quantity || 1}" placeholder="Ilość" title="Ilość" required>
    <input class="purchase-price" type="number" min="0" step="0.01" value="${item.unit_price || 0}" placeholder="Zakup netto" title="Cena zakupu netto" required>
    <input class="purchase-sale" type="number" min="0" step="0.01" value="${item.sale_price || 0}" placeholder="Sprzedaż netto" title="Cena sprzedaży netto">
    <strong class="purchase-total mono">${money((item.quantity || 1)*(item.unit_price || 0))}</strong>
    <button type="button" class="small-button" data-remove-purchase-item>×</button>
  </div>`;
}

function purchaseForm() {
  const today = new Date().toISOString().slice(0,10);
  return `<form id="purchase-form" class="stack-form">
    <div class="form-grid"><label>Numer faktury / dokumentu<input name="number" required></label><label>Dostawca<input name="supplier" required></label></div>
    <div class="form-grid"><label>NIP dostawcy<input name="supplier_nip"></label><label>Status<select name="status"><option>Zaksięgowana</option><option>Do zapłaty</option><option>Opłacona</option></select></label></div>
    <div class="form-grid three"><label>Data dokumentu<input name="issued_at" type="date" value="${today}" required></label><label>Termin płatności<input name="due_at" type="date" value="${today}" required></label><label>VAT %<input name="vat" type="number" min="0" max="100" step="0.01" value="23" required></label></div>
    <div class="purchase-items-head"><div><strong>Pozycje i przyjęcie magazynowe</strong><small>Zakup natychmiast zwiększy stan według SKU.</small></div><button type="button" class="secondary-button" data-add-purchase-item>＋ Pozycja</button></div>
    <div class="purchase-item-labels"><span>SKU</span><span>Nazwa</span><span>Kategoria</span><span>Ilość</span><span>Zakup netto</span><span>Sprzedaż netto</span><span>Razem</span><span></span></div>
    <div id="purchase-items">${purchaseItemRow()}</div>
    <label>Uwagi<textarea name="notes"></textarea></label>
    <div class="order-live-total" id="purchase-live-total"></div>
    <div class="form-footer"><button type="button" class="secondary-button" data-close-modal>Anuluj</button><button class="primary-button">Zapisz zakup i przyjmij towar</button></div>
  </form>`;
}

function recalculatePurchase() {
  let net = 0;
  modalLayer.querySelectorAll('[data-purchase-item]').forEach(row => {
    const total = Number(row.querySelector('.purchase-qty').value || 0) * Number(row.querySelector('.purchase-price').value || 0);
    row.querySelector('.purchase-total').textContent = money(total);
    net += total;
  });
  const vat = Number(modalLayer.querySelector('#purchase-form [name="vat"]')?.value || 0);
  const target = modalLayer.querySelector('#purchase-live-total');
  if (target) target.innerHTML = `<span>Netto: <strong>${money(net)}</strong></span><span>Brutto: <strong>${money(net*(1+vat/100))}</strong></span>`;
}

function hartOrderOptions(orders) {
  return `<option value="">Pozostaw na magazynie</option>${orders.map(order=>`<option value="${order.id}">${escapeHtml(`${order.number} · ${order.registration} · ${order.client_name} · ${order.status}`)}</option>`).join('')}`;
}

function hartAllocationRow(orders) {
  return `<div class="hart-allocation-row" data-import-allocation><select class="hart-order">${hartOrderOptions(orders)}</select><input class="hart-qty" type="number" min="0" step="1" value="0" aria-label="Ilość do zlecenia"><button type="button" class="small-button" data-remove-hart-allocation title="Usuń przydział">×</button></div>`;
}

function hartImportForm(data) {
  return `<form id="hart-import-form" class="stack-form">
    <div class="hart-import-summary"><div><span>Dostawca</span><strong>${escapeHtml(data.supplier)}</strong><small>NIP ${escapeHtml(data.supplier_nip || 'brak')}</small></div><div><span>Dokument</span><strong>${escapeHtml(data.number)}</strong><small>${escapeHtml(data.issued_at)} · płatność ${escapeHtml(data.due_at)}</small></div><div><span>Wartość</span><strong>${money(data.net,data.currency)}</strong><small>Brutto ${money(data.gross,data.currency)}</small></div></div>
    <div class="hart-import-note">Każda pozycja najpierw trafia do ewidencji zakupu. Przydzielona ilość zostanie od razu dodana do wybranego zlecenia, a pozostała część zostanie na magazynie.</div>
    <div class="hart-import-items">${data.items.map(item=>`<article class="hart-import-item" data-import-item data-position="${item.position}" data-quantity="${item.quantity}">
      <header><div><span class="mono">${escapeHtml(item.sku)}</span><strong>${escapeHtml(item.name)}</strong><small>${escapeHtml(item.manufacturer_sku ? `Indeks ${item.manufacturer_sku}` : '')}${item.barcode ? ` · EAN ${escapeHtml(item.barcode)}` : ''}${item.source_wz ? ` · WZ ${escapeHtml(item.source_wz)}` : ''}</small></div><div><strong>${item.quantity} × ${money(item.unit_price)}</strong><small>Zakup ${money(item.quantity*item.unit_price)}</small></div></header>
      ${item.stock_item ? `<div class="hart-price-row"><label>Cena sprzedaży netto<input class="hart-sale-price" type="number" min="0" step="0.01" value="${item.sale_price.toFixed(2)}"></label><div class="hart-remaining">Na magazyn po podziale: <strong data-import-remaining>${item.quantity}</strong></div></div><div class="hart-allocations">${hartAllocationRow(data.orders)}</div><button type="button" class="secondary-button compact" data-add-hart-allocation>＋ Przydziel także do innego zlecenia</button>` : '<div class="hart-non-stock">Pozycja kosztowa — nie zostanie dodana do magazynu.</div>'}
    </article>`).join('')}</div>
    <div class="form-footer"><button type="button" class="secondary-button" data-close-modal>Anuluj</button><button class="primary-button" id="confirm-hart-import">Importuj i rozdziel części</button></div>
  </form>`;
}

function recalculateHartImport() {
  let valid = true;
  modalLayer.querySelectorAll('[data-import-item]').forEach(item => {
    const total = Number(item.dataset.quantity || 0);
    const allocated = [...item.querySelectorAll('[data-import-allocation]')].reduce((sum,row)=>sum + (row.querySelector('.hart-order').value ? Number(row.querySelector('.hart-qty').value || 0) : 0),0);
    const remaining = total - allocated;
    const target = item.querySelector('[data-import-remaining]');
    if (target) { target.textContent = Math.max(0,remaining).toLocaleString('pl-PL'); target.closest('.hart-remaining').classList.toggle('invalid',remaining < -1e-9); }
    if (remaining < -1e-9) valid = false;
  });
  const button = modalLayer.querySelector('#confirm-hart-import');
  if (button) button.disabled = !valid;
}

async function importHartFile(file) {
  try {
    if (!file || !file.name.toLowerCase().endsWith('.xml')) throw new Error('Wybierz plik XML firmy HART');
    const xml = await file.text();
    const preview = await api('/purchases/import/preview',{method:'POST',body:{xml,filename:file.name}});
    state.purchaseImport = {...preview,xml,filename:file.name};
    openModal({title:'Import zakupów HART',eyebrow:'Podgląd i podział na zlecenia',className:'purchase-modal hart-import-modal',content:hartImportForm(state.purchaseImport)});
    recalculateHartImport();
  } catch (error) {
    toast(error.message);
  }
}

const xmlEscape = value => String(value ?? '').replace(/[<>&'\"]/g, char => ({'<':'&lt;','>':'&gt;','&':'&amp;',"'":'&apos;','\"':'&quot;'}[char]));

// Otwiera okno wydruku i wywołuje drukowanie z okna głównego.
// Druk uruchamiamy z rodzica (a nie skryptem inline w nowym oknie),
// ponieważ polityka CSP `script-src 'self'` blokuje skrypty inline w about:blank.
function openPrintWindow(html) {
  const popup = window.open('', '_blank', 'width=920,height=1000');
  if (!popup) { toast('Przeglądarka zablokowała okno wydruku'); return null; }
  popup.opener = null;
  popup.document.write(html);
  popup.document.close();
  const triggerPrint = () => { try { popup.focus(); popup.print(); } catch (error) { /* okno mogło zostać zamknięte */ } };
  if (popup.document.readyState === 'complete') setTimeout(triggerPrint, 350);
  else popup.addEventListener('load', () => setTimeout(triggerPrint, 350));
  return popup;
}

function openPrintDocument(title, body) {
  openPrintWindow(`<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>${escapeHtml(title)}</title><style>body{font:14px Arial,sans-serif;color:#172033;margin:36px}h1{font-size:24px;margin:0 0 6px}.muted{color:#667085}.meta{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:24px 0}.box{border:1px solid #d8dee9;border-radius:8px;padding:14px}table{width:100%;border-collapse:collapse;margin-top:20px}th,td{padding:9px;border-bottom:1px solid #d8dee9;text-align:left}th{background:#f5f7fa}.right{text-align:right}.total{font-size:18px;font-weight:700;margin-top:20px;text-align:right}@media print{body{margin:15mm}}</style></head><body>${body}</body></html>`);
}

async function printInvoice(id) {
  const item = await api(`/invoices/${id}`);
  openPrintDocument(item.number, `<p class="muted">Dokument sprzedaży · ${escapeHtml(item.kind)}</p><h1>${escapeHtml(item.number)}</h1>
    <div class="meta"><div class="box"><strong>Sprzedawca</strong><p>Auto Centrum Nova</p></div><div class="box"><strong>Nabywca</strong><p>${escapeHtml(item.client_company || item.client_name)}<br>${item.client_nip ? `NIP ${escapeHtml(item.client_nip)}<br>` : ''}${escapeHtml(item.client_email || item.client_phone || '')}</p></div></div>
    <table><tr><th>Data wystawienia</th><td>${escapeHtml(item.issued_at)}</td><th>Termin płatności</th><td>${escapeHtml(item.due_at)}</td></tr>${item.order_number ? `<tr><th>Zlecenie</th><td colspan="3">${escapeHtml(item.order_number)} · ${escapeHtml(item.order_title || '')}</td></tr>` : ''}</table>
    <table><thead><tr><th>Opis</th><th class="right">Netto</th><th class="right">VAT</th><th class="right">Brutto</th></tr></thead><tbody><tr><td>${escapeHtml(item.order_title || 'Usługi i części warsztatowe')}</td><td class="right">${money(item.net,item.currency)}</td><td class="right">${item.vat}%</td><td class="right">${money(item.gross,item.currency)}</td></tr></tbody></table>
    <div class="total">Do zapłaty: ${money(item.gross,item.currency)}</div>`);
}

async function showPurchase(id) {
  const item = await api(`/purchases/${id}`);
  openModal({title:item.number,eyebrow:'Dokument zakupu',content:`<div class="detail-hero"><div><h3>${escapeHtml(item.supplier)}</h3><p>${escapeHtml(item.issued_at)}${item.supplier_nip ? ` · NIP ${escapeHtml(item.supplier_nip)}` : ''} · ${escapeHtml(item.status)}</p></div></div>
    <div class="table-wrap"><table><thead><tr><th>SKU</th><th>Nazwa</th><th>Ilość</th><th>Cena netto</th><th>Razem</th></tr></thead><tbody>${item.items.map(row=>`<tr><td class="mono">${escapeHtml(row.sku)}</td><td>${escapeHtml(row.name)}</td><td>${row.quantity}</td><td>${money(row.unit_price,item.currency)}</td><td class="amount">${money(row.quantity*row.unit_price,item.currency)}</td></tr>`).join('')}</tbody></table></div>
    <div class="order-live-total"><span>Netto: <strong>${money(item.net,item.currency)}</strong></span><span>Brutto: <strong>${money(item.gross,item.currency)}</strong></span></div>
    <div class="form-footer"><button class="secondary-button" data-export-purchase="${item.id}">Pobierz XML</button><button class="primary-button" data-print-purchase="${item.id}">Drukuj</button></div>`});
}

async function printPurchase(id) {
  const item = await api(`/purchases/${id}`);
  const rowsHtml = item.items.map(row=>`<tr><td>${escapeHtml(row.sku)}</td><td>${escapeHtml(row.name)}</td><td class="right">${row.quantity}</td><td class="right">${money(row.unit_price,item.currency)}</td><td class="right">${money(row.quantity*row.unit_price,item.currency)}</td></tr>`).join('');
  openPrintDocument(item.number, `<p class="muted">Dokument zakupu i przyjęcia magazynowego</p><h1>${escapeHtml(item.number)}</h1><div class="meta"><div class="box"><strong>Dostawca</strong><p>${escapeHtml(item.supplier)}${item.supplier_nip ? `<br>NIP ${escapeHtml(item.supplier_nip)}` : ''}</p></div><div class="box"><strong>Daty</strong><p>Dokument: ${escapeHtml(item.issued_at)}<br>Termin: ${escapeHtml(item.due_at || '—')}</p></div></div><table><thead><tr><th>SKU</th><th>Nazwa</th><th class="right">Ilość</th><th class="right">Cena</th><th class="right">Razem</th></tr></thead><tbody>${rowsHtml}</tbody></table><div class="total">Brutto: ${money(item.gross,item.currency)}</div>`);
}

async function exportPurchaseXml(id) {
  const item = await api(`/purchases/${id}`);
  const xml = `<?xml version="1.0" encoding="UTF-8"?>\n<purchase><number>${xmlEscape(item.number)}</number><supplier nip="${xmlEscape(item.supplier_nip)}">${xmlEscape(item.supplier)}</supplier><issuedAt>${xmlEscape(item.issued_at)}</issuedAt><dueAt>${xmlEscape(item.due_at)}</dueAt><currency>${xmlEscape(item.currency)}</currency><vat>${item.vat}</vat><net>${item.net}</net><gross>${item.gross}</gross><items>${item.items.map(row=>`<item><sku>${xmlEscape(row.sku)}</sku><name>${xmlEscape(row.name)}</name><category>${xmlEscape(row.category)}</category><quantity>${row.quantity}</quantity><unitPrice>${row.unit_price}</unitPrice></item>`).join('')}</items></purchase>`;
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([xml], {type:'application/xml'}));
  link.download = `${item.number.replace(/[^a-z0-9_-]+/gi,'_')}.xml`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  toast('Plik XML został przygotowany');
}

async function renderMessages() {
  const items = await api('/messages');
  app.innerHTML = `${pageHead('Komunikacja', 'Centrum wiadomości', 'Przypomnienia, statusy napraw i akcje serwisowe.', `<button class="secondary-button">Szablony</button><button class="primary-button" data-action="message">＋ Nowa wiadomość</button>`)}<section class="panel"><div class="table-wrap"><table><thead><tr><th>Odbiorca</th><th>Wiadomość</th><th>Typ</th><th>Wysłano</th><th>Status</th></tr></thead><tbody>${items.map(x=>`<tr><td><span class="cell-title">${escapeHtml(x.client_name)}</span><span class="cell-subtitle">${escapeHtml(x.phone)}</span></td><td style="max-width:420px">${escapeHtml(x.body)}</td><td>${escapeHtml(x.kind)}</td><td class="mono">${new Date(x.sent_at).toLocaleString('pl-PL',{day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit'})}</td><td>${statusBadge(x.status)}</td></tr>`).join('')}</tbody></table></div></section>`;
}

async function renderReports() {
  if (state.auth?.role !== 'admin') { location.hash = 'dashboard'; return; }
  if (!state.reportFilters) {
    const now = new Date();
    state.reportFilters = { from: `${now.getFullYear()}-${String(now.getMonth()+1).padStart(2,'0')}-01`, to: now.toISOString().slice(0,10), employee_id: '' };
  }
  const params = new URLSearchParams(state.reportFilters);
  const data = await api(`/admin/reports?${params}`);
  state.reportData = data;
  app.innerHTML = `${pageHead('Analityka administratora', 'Raporty warsztatu', 'Przychody, koszty części i wypracowana wartość zespołu w wybranym okresie.', `<button class="secondary-button report-export-button" data-report-export>⇩ Eksport CSV</button><button class="primary-button" data-report-print>Drukuj raport</button>`)}
    <section class="panel report-controls"><form id="report-filter-form">
      <label>Od<input type="date" name="from" value="${escapeHtml(data.period.from)}" required></label>
      <label>Do<input type="date" name="to" value="${escapeHtml(data.period.to)}" required></label>
      <label>Pracownik<select name="employee_id"><option value="">Wszyscy pracownicy</option>${state.bootstrap.employees.map(employee => `<option value="${employee.id}" ${String(data.period.employee_id || '') === String(employee.id) ? 'selected' : ''}>${escapeHtml(employee.name)} · ${escapeHtml(employee.role)}</option>`).join('')}</select></label>
      <button class="primary-button">Pokaż raport</button>
    </form></section>
    <div class="kpi-grid report-kpis">
      ${kpi('Przychód razem',money(data.summary.total_revenue),'↗','green',`${data.summary.order_count} zleceń`)}
      ${kpi('Prace',money(data.summary.labor_revenue),'▤','blue',`${data.summary.labor_units} jednostek / r-g`)}
      ${kpi('Sprzedaż części',money(data.summary.parts_revenue),'◇','orange','Cena sprzedaży netto')}
      ${kpi('Zakup części',money(data.summary.parts_cost),'↘','yellow','Koszt zakupu netto')}
      ${kpi('Wynagrodzenia',money(data.summary.employee_earnings),'◎','red','Według stawek pracowników')}
      ${kpi('Marża po kosztach',money(data.summary.gross_margin),'✓','violet',`Części: ${money(data.summary.parts_margin)}`)}
    </div>
    <div class="report-tabs" role="tablist">
      ${[['summary','Podsumowanie'],['orders','Zlecenia'],['employees','Pracownicy'],['parts','Części'],['services','Prace']].map(([key,label]) => `<button class="filter-button ${state.reportTab===key?'active':''}" data-report-tab="${key}">${label}</button>`).join('')}
    </div>
    <div id="report-content">${reportContent(data,state.reportTab)}</div>`;
}

function reportEmpty(message) { return `<div class="empty-state"><strong>Brak danych</strong>${escapeHtml(message)}</div>`; }

function reportContent(data, tab) {
  if (tab === 'summary') return `<div class="report-summary-grid">
    <section class="panel"><header class="panel-header"><div><h2>Wypracowana wartość pracowników</h2><p>Wartość prac i części w przypisanych zleceniach</p></div></header>${employeeReportTable(data.employees)}</section>
    <section class="panel"><header class="panel-header"><div><h2>Rentowność części</h2><p>Zakup, sprzedaż i marża według SKU</p></div></header>${partsReportTable(data.parts.slice(0,8))}</section>
  </div>`;
  if (tab === 'orders') return `<section class="panel"><header class="panel-header"><div><h2>Wszystkie zlecenia</h2><p>${data.period.from} – ${data.period.to}</p></div></header>${ordersReportTable(data.orders)}</section>`;
  if (tab === 'employees') return `<section class="panel"><header class="panel-header"><div><h2>Raport pracowników</h2><p>Wypracowana wartość prac i części z przypisanych zleceń</p></div></header>${employeeReportTable(data.employees)}</section>`;
  if (tab === 'parts') return `<section class="panel"><header class="panel-header"><div><h2>Raport części</h2><p>Ilość, cena zakupu, sprzedaż i uzyskana marża</p></div></header>${partsReportTable(data.parts)}</section>`;
  return `<section class="panel"><header class="panel-header"><div><h2>Raport wykonanych prac</h2><p>Jednostki pracy, średnia stawka i przychód</p></div></header>${servicesReportTable(data.services)}</section>`;
}

function ordersReportTable(items) {
  if (!items.length) return reportEmpty('W wybranym okresie nie ma zleceń.');
  return `<div class="table-wrap"><table><thead><tr><th>Data / zlecenie</th><th>Klient i pojazd</th><th>Pracownik</th><th>Prace</th><th>Zakup części</th><th>Sprzedaż części</th><th>Razem</th></tr></thead><tbody>${items.map(x=>`<tr><td><span class="cell-title mono">${escapeHtml(x.number)}</span><span class="cell-subtitle">${escapeHtml(x.created_date)} · ${escapeHtml(x.status)}</span></td><td><span class="cell-title">${escapeHtml(x.client_name)}</span><span class="cell-subtitle">${escapeHtml(x.registration)} · ${escapeHtml(x.title)}</span></td><td>${escapeHtml(x.employee_name)}</td><td>${money(x.labor_revenue)}<span class="cell-subtitle">${x.labor_units} j./r-g</span></td><td>${money(x.parts_cost)}</td><td>${money(x.parts_revenue)}</td><td class="amount">${money(x.total_revenue)}</td></tr>`).join('')}</tbody></table></div>`;
}

function employeeReportTable(items) {
  if (!items.length) return reportEmpty('Brak zleceń przypisanych do pracowników.');
  return `<div class="table-wrap"><table><thead><tr><th>Pracownik</th><th>Zlecenia</th><th>Jednostki / r-g</th><th>Wartość prac</th><th>Wynagrodzenie</th><th>Razem wypracowane</th></tr></thead><tbody>${items.map(x=>`<tr><td><span class="cell-title">${escapeHtml(x.employee_name)}</span><span class="cell-subtitle">${escapeHtml(x.employee_role)} · ${money(x.hourly_rate)}/j. + ${x.labor_commission}%</span></td><td>${x.order_count}</td><td><strong>${x.labor_units}</strong></td><td>${money(x.labor_revenue)}</td><td><strong>${money(x.estimated_earnings)}</strong></td><td class="amount">${money(x.total_revenue)}</td></tr>`).join('')}</tbody></table></div>`;
}

function partsReportTable(items) {
  if (!items.length) return reportEmpty('W wybranym okresie nie sprzedano części.');
  return `<div class="table-wrap"><table><thead><tr><th>Część</th><th>Ilość</th><th>Zlecenia</th><th>Zakup</th><th>Sprzedaż</th><th>Marża</th></tr></thead><tbody>${items.map(x=>`<tr><td><span class="cell-title">${escapeHtml(x.name)}</span><span class="cell-subtitle mono">${escapeHtml(x.sku)}</span></td><td>${x.quantity}</td><td>${x.order_count}</td><td>${money(x.purchase_total)}</td><td>${money(x.sales_total)}</td><td class="amount ${x.margin<0?'negative':''}">${money(x.margin)}</td></tr>`).join('')}</tbody></table></div>`;
}

function servicesReportTable(items) {
  if (!items.length) return reportEmpty('W wybranym okresie nie zapisano wykonanych prac.');
  return `<div class="table-wrap"><table><thead><tr><th>Praca</th><th>Zlecenia</th><th>Jednostki / r-g</th><th>Średnia stawka</th><th>Przychód</th></tr></thead><tbody>${items.map(x=>`<tr><td class="cell-title">${escapeHtml(x.name)}</td><td>${x.order_count}</td><td>${x.labor_units}</td><td>${money(x.average_rate)}</td><td class="amount">${money(x.revenue)}</td></tr>`).join('')}</tbody></table></div>`;
}

function reportCsvRows(data, tab) {
  if (tab === 'orders') return [['Data','Zlecenie','Status','Klient','Rejestracja','Pracownik','Jednostki/r-g','Prace netto','Zakup części','Sprzedaż części','Razem netto'], ...data.orders.map(x=>[x.created_date,x.number,x.status,x.client_name,x.registration,x.employee_name,x.labor_units,x.labor_revenue,x.parts_cost,x.parts_revenue,x.total_revenue])];
  if (tab === 'employees' || tab === 'summary') return [['Pracownik','Stanowisko','Zlecenia','Jednostki/r-g','Prace netto','Części netto','Stawka/j.','Premia %','Wynagrodzenie szac.','Razem wypracowane'], ...data.employees.map(x=>[x.employee_name,x.employee_role,x.order_count,x.labor_units,x.labor_revenue,x.parts_revenue,x.hourly_rate,x.labor_commission,x.estimated_earnings,x.total_revenue])];
  if (tab === 'parts') return [['SKU','Część','Ilość','Zlecenia','Zakup netto','Sprzedaż netto','Marża'], ...data.parts.map(x=>[x.sku,x.name,x.quantity,x.order_count,x.purchase_total,x.sales_total,x.margin])];
  return [['Praca','Zlecenia','Jednostki/r-g','Średnia stawka','Przychód netto'], ...data.services.map(x=>[x.name,x.order_count,x.labor_units,x.average_rate,x.revenue])];
}

function exportReportCsv() {
  const rows = reportCsvRows(state.reportData,state.reportTab);
  const csv = '\ufeff' + rows.map(row => row.map(value => `"${String(value ?? '').replaceAll('"','""')}"`).join(';')).join('\n');
  const url = URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));
  const link = document.createElement('a');
  link.href = url;
  link.download = `raport-${state.reportTab}-${state.reportData.period.from}-${state.reportData.period.to}.csv`;
  link.click();
  URL.revokeObjectURL(url);
}

const reportPrintFields = [
  ['summary', 'Podsumowanie finansowe', 'Przychód, prace, części, koszty, wynagrodzenia i marża'],
  ['orders', 'Zlecenia', 'Numery, klienci, pojazdy, statusy i wartości zleceń'],
  ['employees', 'Pracownicy', 'Wypracowana wartość, jednostki pracy i wynagrodzenia'],
  ['parts', 'Części', 'Ilości, zakup, sprzedaż i marża według SKU'],
  ['services', 'Prace', 'Jednostki, średnia stawka i przychód z prac'],
];

function reportPrintForm() {
  return `<form id="report-print-form" class="stack-form report-print-form">
    <p class="form-note">Wydruk zachowa wybrany okres i filtr pracownika. Zaznacz informacje, które mają znaleźć się w dokumencie.</p>
    <div class="report-print-options">
      ${reportPrintFields.map(([key,label,note]) => `<label class="report-print-option"><input type="checkbox" name="section" value="${key}" checked><span><strong>${label}</strong><small>${note}</small></span></label>`).join('')}
    </div>
    <div class="report-print-details">
      <strong>Kolumny finansowe</strong>
      <label class="check-row"><input type="checkbox" name="show_costs" checked> Koszt zakupu części</label>
      <label class="check-row"><input type="checkbox" name="show_revenue" checked> Sprzedaż i przychód</label>
      <label class="check-row"><input type="checkbox" name="show_margin" checked> Marża</label>
      <label class="check-row"><input type="checkbox" name="show_earnings" checked> Wynagrodzenia pracowników</label>
    </div>
    <div class="form-footer"><button type="button" class="secondary-button" data-close-modal>Anuluj</button><button class="primary-button">Otwórz formę drukowania</button></div>
  </form>`;
}

const printCell = value => `<td>${value}</td>`;
const printTable = (headers, rows, emptyText) => rows.length ? `<table><thead><tr>${headers.map(x=>`<th>${x}</th>`).join('')}</tr></thead><tbody>${rows.map(row=>`<tr>${row.map(printCell).join('')}</tr>`).join('')}</tbody></table>` : `<p class="empty">${emptyText}</p>`;

function buildReportPrintHtml(options) {
  const data = state.reportData;
  const selected = new Set(options.sections);
  const employee = data.period.employee_id ? state.bootstrap.employees.find(item => String(item.id) === String(data.period.employee_id)) : null;
  const showCosts = options.show_costs;
  const showRevenue = options.show_revenue;
  const showMargin = options.show_margin;
  const showEarnings = options.show_earnings;
  const sections = [];

  if (selected.has('summary')) {
    const metrics = [
      ['Liczba zleceń', data.summary.order_count],
      ['Jednostki / r-g', data.summary.labor_units],
      ...(showRevenue ? [['Przychód razem', money(data.summary.total_revenue)], ['Wartość prac', money(data.summary.labor_revenue)], ['Sprzedaż części', money(data.summary.parts_revenue)]] : []),
      ...(showCosts ? [['Zakup części', money(data.summary.parts_cost)]] : []),
      ...(showEarnings ? [['Wynagrodzenia', money(data.summary.employee_earnings)]] : []),
      ...(showMargin ? [['Marża części', money(data.summary.parts_margin)], ['Marża po kosztach', money(data.summary.gross_margin)]] : []),
    ];
    sections.push(`<section><h2>Podsumowanie</h2><div class="metrics">${metrics.map(([label,value])=>`<div><span>${label}</span><strong>${value}</strong></div>`).join('')}</div></section>`);
  }

  if (selected.has('orders')) {
    const headers = ['Data / zlecenie','Klient i pojazd','Pracownik','Status','Jednostki'];
    if (showRevenue) headers.push('Prace','Sprzedaż części','Razem');
    if (showCosts) headers.push('Zakup części');
    const rows = data.orders.map(item => {
      const row = [`${escapeHtml(item.created_date)}<br><strong>${escapeHtml(item.number)}</strong>`, `${escapeHtml(item.client_name)}<br>${escapeHtml(item.registration)} · ${escapeHtml(item.title)}`, escapeHtml(item.employee_name), escapeHtml(item.status), item.labor_units];
      if (showRevenue) row.push(money(item.labor_revenue),money(item.parts_revenue),`<strong>${money(item.total_revenue)}</strong>`);
      if (showCosts) row.push(money(item.parts_cost));
      return row;
    });
    sections.push(`<section><h2>Zlecenia</h2>${printTable(headers,rows,'Brak zleceń w wybranym okresie.')}</section>`);
  }

  if (selected.has('employees')) {
    const headers = ['Pracownik','Stanowisko','Zlecenia','Jednostki / r-g'];
    if (showRevenue) headers.push('Prace','Części','Razem');
    if (showEarnings) headers.push('Wynagrodzenie');
    const rows = data.employees.map(item => {
      const row = [`<strong>${escapeHtml(item.employee_name)}</strong>`,escapeHtml(item.employee_role),item.order_count,item.labor_units];
      if (showRevenue) row.push(money(item.labor_revenue),money(item.parts_revenue),money(item.total_revenue));
      if (showEarnings) row.push(`<strong>${money(item.estimated_earnings)}</strong>`);
      return row;
    });
    sections.push(`<section><h2>Pracownicy</h2>${printTable(headers,rows,'Brak danych pracowników.')}</section>`);
  }

  if (selected.has('parts')) {
    const headers = ['Część / SKU','Ilość','Zlecenia'];
    if (showCosts) headers.push('Zakup');
    if (showRevenue) headers.push('Sprzedaż');
    if (showMargin) headers.push('Marża');
    const rows = data.parts.map(item => {
      const row = [`<strong>${escapeHtml(item.name)}</strong><br>${escapeHtml(item.sku)}`,item.quantity,item.order_count];
      if (showCosts) row.push(money(item.purchase_total));
      if (showRevenue) row.push(money(item.sales_total));
      if (showMargin) row.push(`<strong>${money(item.margin)}</strong>`);
      return row;
    });
    sections.push(`<section><h2>Części</h2>${printTable(headers,rows,'Brak części w wybranym okresie.')}</section>`);
  }

  if (selected.has('services')) {
    const headers = ['Praca','Zlecenia','Jednostki / r-g'];
    if (showRevenue) headers.push('Średnia stawka','Przychód');
    const rows = data.services.map(item => {
      const row = [`<strong>${escapeHtml(item.name)}</strong>`,item.order_count,item.labor_units];
      if (showRevenue) row.push(money(item.average_rate),money(item.revenue));
      return row;
    });
    sections.push(`<section><h2>Prace</h2>${printTable(headers,rows,'Brak prac w wybranym okresie.')}</section>`);
  }

  return `<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>Raport warsztatu ${escapeHtml(data.period.from)} - ${escapeHtml(data.period.to)}</title><style>
    @page{size:A4 landscape;margin:10mm}*{box-sizing:border-box}body{font:9px Arial;color:#171d28;margin:0}.head{display:flex;justify-content:space-between;gap:24px;border-bottom:3px solid #ed6b3f;padding-bottom:10px;margin-bottom:14px}.brand{font-size:18px;font-weight:900;color:#ed6b3f}.head h1{font-size:20px;margin:4px 0}.meta{text-align:right;line-height:1.55}.meta strong{display:block;font-size:11px}section{margin:0 0 18px;break-inside:auto}h2{font-size:13px;margin:0 0 7px;padding-bottom:4px;border-bottom:1px solid #ed6b3f}.metrics{display:grid;grid-template-columns:repeat(4,1fr);gap:6px}.metrics div{border:1px solid #d9dde4;padding:7px}.metrics span{display:block;color:#697181;font-size:8px;text-transform:uppercase}.metrics strong{display:block;font-size:13px;margin-top:3px}table{width:100%;border-collapse:collapse;page-break-inside:auto}thead{display:table-header-group}tr{page-break-inside:avoid}th,td{border:1px solid #d9dde4;padding:5px 6px;text-align:left;vertical-align:top}th{background:#f3f5f7;font-size:8px;text-transform:uppercase}.empty{border:1px solid #d9dde4;padding:10px;color:#697181}.footer{margin-top:12px;padding-top:6px;border-top:1px solid #d9dde4;color:#697181;text-align:right}@media print{body{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
  </style></head><body><header class="head"><div><div class="brand">NOVA workshop OS</div><h1>Raport warsztatu</h1><div>Analityka administratora</div></div><div class="meta"><strong>${escapeHtml(data.period.from)} – ${escapeHtml(data.period.to)}</strong><span>Pracownik: ${escapeHtml(employee ? `${employee.name} · ${employee.role}` : 'Wszyscy pracownicy')}</span><br><span>Wygenerowano: ${new Date().toLocaleString('pl-PL')}</span></div></header>${sections.join('')}<div class="footer">Nova Workshop CRM · raport administracyjny</div></body></html>`;
}

function printSelectedReport(form) {
  const sections = [...form.querySelectorAll('input[name="section"]:checked')].map(input => input.value);
  if (!sections.length) return toast('Wybierz co najmniej jedną sekcję raportu');
  const options = {
    sections,
    show_costs: form.elements.show_costs.checked,
    show_revenue: form.elements.show_revenue.checked,
    show_margin: form.elements.show_margin.checked,
    show_earnings: form.elements.show_earnings.checked,
  };
  openPrintWindow(buildReportPrintHtml(options));
  closeModal();
}

const renderers = { dashboard: renderDashboard, orders: renderOrders, calendar: renderCalendar, clients: renderClients, inventory: renderInventory, tires: renderTires, sales: renderSales, purchases: renderPurchases, messages: renderMessages, reports: renderReports, admin: renderAdmin };

async function navigate(route = location.hash.slice(1) || 'dashboard') {
  let [baseRoute, detailId] = route.split('/');
  if (!routeAllowed(baseRoute) || !renderers[baseRoute]) { baseRoute = firstAllowedRoute(); detailId = ''; }
  const activeRoute = renderers[baseRoute] ? baseRoute : 'orders';
  state.route = activeRoute;
  document.querySelectorAll('[data-route]').forEach(x => x.classList.toggle('active', x.dataset.route === activeRoute));
  document.querySelector('#sidebar').classList.remove('open');
  setLoading();
  if (!routeAllowed(activeRoute)) {
    app.innerHTML = '<div class="empty-state"><strong>Brak przydzielonych modułów</strong>Skontaktuj się z administratorem, aby nadać dostęp.</div>';
    return;
  }
  try {
    await renderers[activeRoute]();
    if (activeRoute === 'orders' && detailId) await showOrder(detailId);
    if (routeAllowed('orders')) await refreshOrderCount();
  } catch (error) { app.innerHTML = `<div class="empty-state"><strong>Nie udało się wczytać widoku</strong>${escapeHtml(error.message)}</div>`; }
}

function orderForm(draft = {}, selectedClient = '') {
  const firstClient = selectedClient || draft.client_id || state.bootstrap.clients[0]?.id;
  const firstVehicle = draft.vehicle_id || state.bootstrap.vehicles.find(v => String(v.client_id) === String(firstClient))?.id;
  const local = new Date(); local.setMinutes(local.getMinutes()-local.getTimezoneOffset());
  return `<form class="form-grid" id="order-form">
    <div class="field full"><label>Klient *</label><div class="inline-field order-client-actions"><select name="client_id" id="order-client" required>${clientOptions(firstClient)}</select><button type="button" class="secondary-button" data-add-vehicle-from-order>＋ Dodaj samochód</button><button type="button" class="secondary-button" data-scan-from-order>⌗ Skanuj dowód</button><button type="button" class="secondary-button" data-add-client-from-order>＋ Dodaj klienta</button></div></div>
    <div class="field"><label>Pojazd *</label><select name="vehicle_id" id="order-vehicle" required>${vehicleOptions(firstClient).replace(`value="${firstVehicle}"`, `value="${firstVehicle}" selected`)}</select></div>
    <div class="field"><label>Przebieg przy przyjęciu</label><input type="number" name="intake_mileage" min="0" value="${escapeHtml(draft.intake_mileage || '')}" placeholder="km"></div>
    <div class="field full"><label>Zakres prac *</label><input name="title" value="${escapeHtml(draft.title || '')}" required placeholder="np. Przegląd okresowy z wymianą oleju"></div>
    <div class="field full"><label>Życzenie / opis klienta</label><textarea name="description" placeholder="Objawy i oczekiwania klienta…">${escapeHtml(draft.description || '')}</textarea></div>
    <div class="field"><label>Odpowiedzialny pracownik</label><select name="employee_id"><option value="">Nieprzypisany</option>${employeeOptions(draft.employee_id)}</select></div>
    <div class="field"><label>Priorytet</label><select name="priority"><option ${draft.priority==='Normalny'?'selected':''}>Normalny</option><option ${draft.priority==='Wysoki'?'selected':''}>Wysoki</option><option ${draft.priority==='Pilny'?'selected':''}>Pilny</option></select></div>
    <div class="field full"><label>Planowane zakończenie</label><input type="datetime-local" name="due_at" value="${escapeHtml(draft.due_at || local.toISOString().slice(0,16))}"></div>
    <div class="form-actions"><button type="button" class="secondary-button" data-close-modal>Anuluj</button><button class="primary-button">Utwórz zlecenie</button></div>
  </form>`;
}

function clientForm(fromOrder = false, draft = {}) {
  const required = fromOrder ? 'required' : '';
  const value = name => escapeHtml(draft[name] || '');
  return `<form class="form-grid" id="${fromOrder ? 'client-form-order' : 'client-form'}">
    <div class="field"><label>Imię i nazwisko / firma *</label><input name="name" required value="${value('name')}"></div>
    <div class="field"><label>Telefon</label><input name="phone" type="tel" value="${value('phone')}" placeholder="+48 000 000 000"></div>
    <div class="field"><label>E-mail</label><input name="email" type="email" value="${value('email')}"></div>
    <div class="field"><label>NIP</label><input name="nip" value="${value('nip')}"></div>
    <div class="field full"><label>Nazwa firmy</label><input name="company" value="${value('company')}"></div>
    <div class="field"><label>Numer rejestracyjny ${fromOrder ? '*' : ''}</label><input name="registration" ${required} value="${value('registration')}" style="text-transform:uppercase"></div>
    <div class="field"><label>Marka ${fromOrder ? '*' : ''}</label><input name="make" ${required} value="${value('make')}"></div>
    <div class="field"><label>Model ${fromOrder ? '*' : ''}</label><input name="model" ${required} value="${value('model')}"></div>
    <div class="field"><label>Rok produkcji</label><input name="year" type="number" min="1950" max="2030" value="${value('year')}"></div>
    <div class="field"><label>Pojemność silnika (cm³)</label><input name="engine_capacity" type="number" min="0" value="${value('engine_capacity')}"></div>
    <div class="field"><label>Przebieg</label><input name="mileage" type="number" min="0" value="${value('mileage')}"></div>
    <div class="field full"><label>VIN</label><input name="vin" maxlength="17" value="${value('vin')}" style="text-transform:uppercase"></div>
    <div class="form-actions">${fromOrder ? '<button type="button" class="secondary-button" data-scan-new-client>⌗ Skanuj dowód</button>' : ''}<button type="button" class="secondary-button" ${fromOrder ? 'data-back-to-order' : 'data-close-modal'}>Anuluj</button><button class="primary-button">Dodaj klienta</button></div>
  </form>`;
}

function vehicleForm(clientId, fromOrder = false) {
  return `<form class="form-grid" id="vehicle-form" data-from-order="${fromOrder ? '1' : '0'}">
    <input type="hidden" name="client_id" value="${escapeHtml(clientId)}">
    <div class="field"><label>Numer rejestracyjny *</label><input name="registration" required style="text-transform:uppercase"></div>
    <div class="field"><label>VIN</label><input name="vin" maxlength="17" style="text-transform:uppercase"></div>
    <div class="field"><label>Marka *</label><input name="make" required></div><div class="field"><label>Model *</label><input name="model" required></div>
    <div class="field"><label>Pojemność silnika (cm³)</label><input name="engine_capacity" type="number" min="0"></div><div class="field"><label>Rok produkcji</label><input name="year" type="number" min="1950" max="2030"></div>
    <div class="field"><label>Przebieg</label><input name="mileage" type="number" min="0"></div><div class="field"><label>Uwagi</label><input name="notes"></div>
    <div class="form-actions"><button type="button" class="secondary-button" data-close-modal>Anuluj</button><button class="primary-button">Dodaj samochód</button></div>
  </form>`;
}

function appointmentForm(options = {}) {
  const firstClient = state.bootstrap.clients[0]?.id; const now = new Date(); now.setHours(now.getHours()+1,0,0,0);
  const start = options.date ? new Date(`${options.date}T08:00`) : now; const end=new Date(start);end.setHours(end.getHours()+1);
  return `<form class="form-grid" id="appointment-form"><div class="field"><label>Klient *</label><select name="client_id" id="appointment-client">${clientOptions(firstClient)}</select></div><div class="field"><label>Pojazd *</label><select name="vehicle_id" id="appointment-vehicle">${vehicleOptions(firstClient)}</select></div><div class="field full"><label>Powód wizyty *</label><input name="title" required placeholder="np. Wymiana opon"></div><div class="field"><label>Od *</label><input type="datetime-local" name="starts_at" required value="${localDateTime(start)}"></div><div class="field"><label>Do *</label><input type="datetime-local" name="ends_at" required value="${localDateTime(end)}"></div><div class="field full"><label>Pracownik</label><select name="employee_id"><option value="">Nieprzypisany</option>${employeeOptions(options.employeeId)}</select></div><div class="field full"><label>Notatka</label><textarea name="notes"></textarea></div><div class="form-actions"><button type="button" class="secondary-button" data-close-modal>Anuluj</button><button class="primary-button">Zaplanuj wizytę</button></div></form>`;
}

function messageForm() { const c=state.bootstrap.clients[0]; return `<form class="form-grid" id="message-form"><div class="field"><label>Klient *</label><select name="client_id" id="message-client">${clientOptions(c?.id)}</select></div><div class="field"><label>Telefon *</label><input name="phone" id="message-phone" value="${escapeHtml(c?.phone||'')}" required></div><div class="field full"><label>Szablon</label><select id="message-template"><option value="">Własna wiadomość</option><option value="Przypominamy o zaplanowanej wizycie w Auto Centrum Nova. W razie zmian prosimy o kontakt.">Przypomnienie o wizycie</option><option value="Dzień dobry, Państwa pojazd jest gotowy do odbioru. Zapraszamy do Auto Centrum Nova.">Auto gotowe do odbioru</option><option value="Zapraszamy na sezonową wymianę opon. Zarezerwuj dogodny termin w Auto Centrum Nova.">Akcja sezonowa</option></select></div><div class="field full"><label>Treść wiadomości *</label><textarea name="body" id="message-body" maxlength="480" required></textarea><small><span id="sms-count">0</span>/480 znaków</small></div><div class="form-actions"><button type="button" class="secondary-button" data-close-modal>Anuluj</button><button class="primary-button">Wyślij SMS</button></div></form>`; }

async function showClient(id) {
  const c = await api(`/clients/${id}`);
  const actions = state.auth?.role === 'worker' ? '' : `<div class="detail-actions"><button class="secondary-button" data-add-vehicle-client="${c.id}">＋ Dodaj samochód</button><button class="secondary-button" data-scan-client="${c.id}">⌗ Skanuj dowód</button><button class="secondary-button" data-archive-client="${c.id}" data-archived="${c.archived ? 1 : 0}">${c.archived ? 'Przywróć' : 'Archiwizuj'}</button></div>`;
  openModal({eyebrow:'Karta klienta',title:c.name,content:`<div class="detail-hero"><span class="client-avatar">${initials(c.name)}</span><div><h3>${escapeHtml(c.name)}</h3><p>${escapeHtml(c.phone)} · ${escapeHtml(c.email || 'brak e-maila')} ${c.nip ? `· NIP ${escapeHtml(c.nip)}` : ''}</p></div></div>${actions}<p class="eyebrow" style="margin-top:18px">Pojazdy</p><div class="vehicle-list">${c.vehicles.map(v=>`<div class="vehicle-row"><div><strong>${escapeHtml(v.registration)} · ${escapeHtml(v.make)} ${escapeHtml(v.model)}</strong><small>${v.year||''} · ${Number(v.mileage).toLocaleString('pl-PL')} km${v.engine_capacity ? ` · ${v.engine_capacity} cm³` : ''}</small></div><button class="small-button">›</button></div>`).join('')}</div><p class="eyebrow" style="margin-top:18px">Aktywne zlecenia</p>${ordersTable(c.orders,false)}`});
}

const optionList = (values, selected) => values.map(value => `<option ${value === selected ? 'selected' : ''}>${escapeHtml(value)}</option>`).join('');

function orderItemRow(item = { kind: 'service', name: '', sku: '', quantity: 1, unit_price: 0, notes: '' }) {
  return `<div class="order-item-row" data-order-item data-purchase-item-id="${item.purchase_item_id || ''}">
    <select class="item-kind" aria-label="Typ pozycji"><option value="service" ${item.kind === 'service' ? 'selected' : ''}>Praca</option><option value="part" ${item.kind === 'part' ? 'selected' : ''}>Część</option></select>
    <input class="item-name" value="${escapeHtml(item.name)}" placeholder="Nazwa pracy lub części">
    <input class="item-sku" value="${escapeHtml(item.sku || '')}" placeholder="SKU / nr katalogowy">
    <input class="item-qty" type="number" min="${item.kind === 'part' ? '1' : '0.01'}" step="${item.kind === 'part' ? '1' : '0.01'}" value="${item.kind === 'part' ? Math.max(1, Math.round(Number(item.quantity) || 1)) : item.quantity}">
    <input class="item-price" type="number" min="0" step="0.01" value="${item.unit_price}">
    <strong class="item-total mono">${money(Number(item.quantity) * Number(item.unit_price))}</strong>
    <button type="button" class="small-button" data-remove-item title="Usuń pozycję">×</button>
  </div>`;
}

// Części pobierane z magazynu liczymy w sztukach całkowitych; prace (r-g) mogą być ułamkowe.
function applyItemKindConstraints(row) {
  if (!row) return;
  const qty = row.querySelector('.item-qty');
  if (!qty) return;
  if (row.querySelector('.item-kind').value === 'part') {
    qty.step = '1'; qty.min = '1';
    qty.value = String(Math.max(1, Math.round(Number(qty.value) || 1)));
  } else {
    qty.step = '0.01'; qty.min = '0.01';
  }
}

function recalculateOrderItems() {
  let labor = 0, parts = 0;
  modalLayer.querySelectorAll('[data-order-item]').forEach(row => {
    const value = Number(row.querySelector('.item-qty').value || 0) * Number(row.querySelector('.item-price').value || 0);
    row.querySelector('.item-total').textContent = money(value);
    if (row.querySelector('.item-kind').value === 'part') parts += value; else labor += value;
  });
  const total = modalLayer.querySelector('#order-live-total');
  if (total) total.innerHTML = `<span>Prace: <strong>${money(labor)}</strong></span><span>Części: <strong>${money(parts)}</strong></span><span>Razem netto: <strong>${money(labor + parts)}</strong></span>`;
}

function orderPhotosPanel(order) {
  const photos = order.photos || [];
  const limit = order.photo_limit || 10;
  const remaining = Math.max(0, limit - photos.length);
  const removalDate = order.closed_at ? new Date(order.closed_at) : null;
  if (removalDate) removalDate.setDate(removalDate.getDate()+30);
  const retention = removalDate
    ? `Automatyczne usunięcie: ${removalDate.toLocaleDateString('pl-PL')}.`
    : 'Zdjęcia są przechowywane do 30 dni po zamknięciu zlecenia.';
  return `<div id="order-photos-panel">
    <div class="photo-actions">
      <div><strong>${photos.length}/${limit} zdjęć</strong><small>${retention}</small></div>
      <div>
        <label class="secondary-button file-button ${remaining ? '' : 'disabled'}">Aparat<input type="file" accept="image/*" capture="environment" data-order-photo-camera="${order.id}" ${remaining ? '' : 'disabled'}></label>
        <label class="secondary-button file-button ${remaining ? '' : 'disabled'}">Wybierz zdjęcia<input type="file" accept="image/*,.heic,.heif" multiple data-order-photo-files="${order.id}" ${remaining ? '' : 'disabled'}></label>
      </div>
    </div>
    <div class="order-photo-gallery">${photos.length ? photos.map((photo,index)=>`<figure class="order-photo-card">
      <a href="${photo.url}" target="_blank" rel="noopener"><img src="${photo.url}" alt="Zdjęcie pojazdu ${index+1}" loading="lazy"></a>
      <figcaption><span>Zdjęcie ${index+1}<small>${new Date(photo.created_at).toLocaleString('pl-PL')}</small></span><button type="button" class="small-button" data-delete-order-photo="${photo.id}" data-order-id="${order.id}" title="Usuń zdjęcie">×</button></figcaption>
    </figure>`).join('') : '<div class="photo-empty">Dodaj zdjęcia przodu, boków, tyłu oraz widocznych uszkodzeń pojazdu.</div>'}</div>
  </div>`;
}

async function refreshOrderPhotos(orderId) {
  const order = await api(`/orders/${orderId}`);
  state.currentOrder = order;
  const panel = modalLayer.querySelector('#order-photos-panel');
  if (panel) panel.outerHTML = orderPhotosPanel(order);
}

async function addOrderPhotos(orderId, files) {
  const currentCount = state.currentOrder?.photos?.length || 0;
  const selected = [...files];
  if (!selected.length) return;
  if (currentCount + selected.length > 10) return toast(`Można dodać jeszcze ${Math.max(0,10-currentCount)} zdjęć`);
  const status = modalLayer.querySelector('#photo-upload-status');
  try {
    for (let index=0; index<selected.length; index++) {
      if (status) status.textContent = `Wysyłanie zdjęcia ${index+1}/${selected.length}…`;
      await uploadOrderPhoto(orderId, selected[index]);
    }
    await refreshOrderPhotos(orderId);
    toast(`Dodano ${selected.length} ${selected.length === 1 ? 'zdjęcie' : 'zdjęcia'}`);
  } catch (error) {
    toast(error.message);
    await refreshOrderPhotos(orderId);
  }
}

async function showOrder(id) {
  const order = await api(`/orders/${id}`);
  state.currentOrder = order;
  if (state.auth?.role === 'worker') {
    openModal({eyebrow:order.number,title:`${order.registration} · ${order.title}`,className:'order-modal',content:`
      <form id="worker-order-form" data-id="${order.id}">
        <div class="order-toolbar"><div>${statusBadge(order.status)} <span class="order-client-line">${escapeHtml(order.client_name)} · ${escapeHtml(order.client_phone)}</span></div></div>
        <section class="order-section"><div class="section-title"><span>1</span><div><h3>Przypisane zlecenie</h3><p>${escapeHtml(order.make)} ${escapeHtml(order.model)} · ${escapeHtml(order.registration)}</p></div></div>
          <div class="form-grid"><div class="field full"><label>Zakres prac</label><input value="${escapeHtml(order.title)}" disabled></div><div class="field"><label>Status</label><select name="status">${optionList(['Nowe','Diagnostyka','W realizacji','Oczekuje na części','Gotowe do odbioru'],order.status)}</select></div><div class="field"><label>Termin</label><input value="${escapeHtml(order.due_at ? new Date(order.due_at).toLocaleString('pl-PL') : 'Bez terminu')}" disabled></div><div class="field full"><label>Opis / życzenie klienta</label><textarea disabled>${escapeHtml(order.customer_request || order.description || '')}</textarea></div></div>
        </section>
        <section class="order-section"><div class="section-title"><span>2</span><div><h3>Prace i części</h3><p>Zakres bez danych finansowych.</p></div></div><div class="worker-item-list">${order.items.length ? order.items.map(item=>`<div><span>${item.kind==='part'?'Część':'Praca'}</span><strong>${escapeHtml(item.name)}</strong><em>${item.quantity}${item.sku ? ` · ${escapeHtml(item.sku)}` : ''}</em></div>`).join('') : '<div class="photo-empty">Brak pozycji w zleceniu.</div>'}</div></section>
        <section class="order-section"><div class="section-title"><span>3</span><div><h3>Zdjęcia pojazdu</h3><p>Dokumentacja przypisana do tego zlecenia.</p></div></div>${orderPhotosPanel(order)}<div class="photo-upload-status" id="photo-upload-status" aria-live="polite"></div></section>
        <div class="sticky-form-actions"><span>Po oznaczeniu jako gotowe zlecenie zniknie z Twojej listy.</span><div><button type="button" class="secondary-button" data-close-modal>Zamknij</button><button class="primary-button">Zapisz status</button></div></div>
      </form>`});
    return;
  }
  const employees = state.bootstrap.employees.map(e => `<option value="${e.id}" ${String(e.id) === String(order.employee_id) ? 'selected' : ''}>${escapeHtml(e.name)}</option>`).join('');
  const completedStatusLocked = orderLockedForUser(order.status);
  openModal({ eyebrow: order.number, title: `${order.registration} · ${order.title}`, className: 'order-modal', content: `
    <form id="order-detail-form" data-id="${order.id}">
      <div class="order-toolbar"><div>${statusBadge(order.status)} ${order.archived ? statusBadge('Zarchiwizowane') : ''} <span class="order-client-line">${escapeHtml(order.client_name)} · ${escapeHtml(order.client_phone)}</span></div><div><button type="button" class="secondary-button" data-print-form="intake">Drukuj przyjęcie</button><button type="button" class="secondary-button" data-print-form="release">Drukuj wydanie</button><button type="button" class="secondary-button" data-print-form="checkup">Karta przeglądu</button><button type="button" class="secondary-button" data-archive-order="${order.id}" data-archived="${order.archived ? 1 : 0}">${order.archived ? 'Przywróć' : 'Archiwizuj'}</button></div></div>
      <section class="order-section"><div class="section-title"><span>1</span><div><h3>Dane zlecenia i przyjęcia</h3><p>Podstawowe ustalenia z klientem i stan pojazdu.</p></div></div>
        <div class="form-grid">
          <div class="field full"><label>Zakres zlecenia *</label><input name="title" value="${escapeHtml(order.title)}" required></div>
          <div class="field"><label>Status</label><select name="status" ${completedStatusLocked ? 'disabled' : ''}>${optionList(['Nowe','Diagnostyka','W realizacji','Oczekuje na części','Gotowe do odbioru','Zakończone','Anulowane'], order.status)}</select>${completedStatusLocked ? '<small>Tylko administrator może zmieniać zlecenie gotowe do odbioru lub zakończone.</small>' : ''}</div>
          <div class="field"><label>Priorytet</label><select name="priority">${optionList(['Normalny','Wysoki','Pilny'], order.priority)}</select></div>
          <div class="field"><label>Pracownik</label><select name="employee_id"><option value="">Nieprzypisany</option>${employees}</select></div>
          <div class="field"><label>Planowane zakończenie</label><input name="due_at" type="datetime-local" value="${escapeHtml((order.due_at || '').slice(0,16))}"></div>
          <div class="field"><label>Przebieg przy przyjęciu</label><input name="intake_mileage" type="number" min="0" value="${order.intake_mileage || order.vehicle_mileage || 0}"></div>
          <div class="field"><label>Poziom paliwa</label><select name="fuel_level">${optionList(['Rezerwa','1/4','1/2','3/4','Pełny'], order.fuel_level || '1/2')}</select></div>
          <div class="field"><label>Liczba kluczyków</label><input name="keys_count" type="number" min="0" value="${order.keys_count ?? 1}"></div>
          <div class="field"><label>Pozostawione dokumenty</label><input name="documents" value="${escapeHtml(order.documents || '')}" placeholder="np. dowód rejestracyjny"></div>
          <div class="field full"><label>Życzenie klienta / opis usterki</label><textarea name="customer_request">${escapeHtml(order.customer_request || order.description || '')}</textarea></div>
          <div class="field full"><label>Stan pojazdu przy przyjęciu</label><textarea name="vehicle_condition" placeholder="Zarysowania, uszkodzenia, wyposażenie pozostawione w aucie…">${escapeHtml(order.vehicle_condition || '')}</textarea></div>
        </div>
      </section>
      <section class="order-section"><div class="section-title"><span>2</span><div><h3>Zdjęcia przyjęcia pojazdu</h3><p>Do 10 zdjęć powiązanych ze zleceniem i pojazdem.</p></div></div>
        ${orderPhotosPanel(order)}<div class="photo-upload-status" id="photo-upload-status" aria-live="polite"></div>
      </section>
      <section class="order-section"><div class="section-title"><span>3</span><div><h3>Prace i części</h3><p>Pozycje tworzą bieżącą wartość zlecenia.</p></div></div>
        <div class="order-items-head"><span>Typ</span><span>Nazwa</span><span>SKU</span><span>Ilość</span><span>Cena netto</span><span>Wartość</span><span></span></div>
        <div id="order-items">${order.items.map(orderItemRow).join('')}</div>
        <div class="order-items-actions"><div><button type="button" class="secondary-button" data-add-item="service">＋ Dodaj pracę</button><button type="button" class="secondary-button" data-add-item="part">＋ Dodaj część</button></div><div class="order-live-total" id="order-live-total"></div></div>
      </section>
      <section class="order-section"><div class="section-title"><span>4</span><div><h3>Zgody klienta i wydanie</h3><p>Zgody są drukowane na protokole przyjęcia.</p></div></div>
        <div class="consent-list">
          <label><input type="checkbox" name="consent_work" ${order.consent_work ? 'checked' : ''}> Zgoda na wykonanie uzgodnionych prac.</label>
          <label><input type="checkbox" name="consent_test_drive" ${order.consent_test_drive ? 'checked' : ''}> Zgoda na jazdę próbną pojazdem.</label>
          <label><input type="checkbox" name="consent_price_change" ${order.consent_price_change ? 'checked' : ''}> Zgoda na zmianę ceny do 500 zł bez dodatkowego powiadomienia.</label>
          <label><input type="checkbox" name="consent_pickup" ${order.consent_pickup ? 'checked' : ''}> Zobowiązanie do odbioru pojazdu w ciągu 24 godzin od powiadomienia.</label>
        </div>
        <div class="form-grid release-fields"><div class="field"><label>Data wydania</label><input name="released_at" type="datetime-local" value="${escapeHtml((order.released_at || '').slice(0,16))}"></div><div class="field"><label>Uwagi przy wydaniu</label><input name="release_notes" value="${escapeHtml(order.release_notes || '')}"></div></div>
      </section>
      ${orderHistorySection(order)}
      <div class="sticky-form-actions"><span>${completedStatusLocked ? 'Zlecenie gotowe do odbioru lub zakończone — edycja tylko dla administratora.' : 'Zmiany zostaną zapisane w historii zlecenia.'}</span><div><button type="button" class="secondary-button" data-close-modal>Zamknij</button>${completedStatusLocked ? '' : '<button class="primary-button">Zapisz zmiany</button>'}</div></div>
    </form>` });
  recalculateOrderItems();
  if (completedStatusLocked) {
    modalLayer.querySelectorAll('#order-detail-form input, #order-detail-form select, #order-detail-form textarea, #order-detail-form [data-add-item], #order-detail-form [data-remove-item]').forEach(element => { element.disabled = true; });
  }
}

function printableOrderForm(order, type) {
  const isIntake = type === 'intake';
  const items = order.items.map((item, index) => `<tr><td>${index + 1}</td><td>${escapeHtml(item.kind === 'part' ? 'Część' : 'Praca')}</td><td>${escapeHtml(item.name)}</td><td>${escapeHtml(item.sku || '')}</td><td>${item.quantity}</td><td>${money(item.quantity * item.unit_price)}</td></tr>`).join('');
  const consent = text => `<div class="check">□ ${text}</div>`;
  return `<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>${isIntake ? 'Protokół przyjęcia' : 'Protokół wydania'} ${escapeHtml(order.number)}</title><style>@page{size:A4;margin:14mm}*{box-sizing:border-box}body{font:12px Arial;color:#171d28;margin:0}h1{font-size:22px;margin:0}h2{font-size:13px;margin:22px 0 8px;border-bottom:2px solid #ed6b3f;padding-bottom:5px}.head{display:flex;justify-content:space-between;align-items:start}.brand{font-size:18px;font-weight:800;color:#ed6b3f}.meta{text-align:right;line-height:1.5}.grid{display:grid;grid-template-columns:1fr 1fr;gap:6px 22px}.box{border:1px solid #bbb;min-height:62px;padding:8px;white-space:pre-wrap}.line{border-bottom:1px dotted #777;height:24px}.check{margin:7px 0;line-height:1.4}table{width:100%;border-collapse:collapse}th,td{border:1px solid #bbb;padding:6px;text-align:left}th{background:#f2f3f5}.signatures{display:grid;grid-template-columns:1fr 1fr;gap:60px;margin-top:55px;text-align:center}.signature{border-top:1px solid #333;padding-top:6px}.note{font-size:10px;color:#555;line-height:1.45}.total{text-align:right;font-size:14px;font-weight:bold;margin-top:8px}@media print{button{display:none}}</style></head><body>
  <div class="head"><div><div class="brand">NOVA WORKSHOP</div><h1>${isIntake ? 'Protokół przyjęcia pojazdu' : 'Protokół wydania pojazdu'}</h1></div><div class="meta"><strong>${escapeHtml(order.number)}</strong><br>Data: ${new Date().toLocaleString('pl-PL')}</div></div>
  <h2>Klient i pojazd</h2><div class="grid"><div><strong>Klient:</strong> ${escapeHtml(order.client_name)}<br><strong>Telefon:</strong> ${escapeHtml(order.client_phone)}<br><strong>E-mail:</strong> ${escapeHtml(order.client_email || '—')}</div><div><strong>Pojazd:</strong> ${escapeHtml(order.make)} ${escapeHtml(order.model)} (${order.year || '—'})<br><strong>Rejestracja:</strong> ${escapeHtml(order.registration)}<br><strong>VIN:</strong> ${escapeHtml(order.vin || '—')}</div></div>
  ${isIntake ? `<h2>Dane przyjęcia</h2><div class="grid"><div><strong>Przebieg:</strong> ${order.intake_mileage || order.vehicle_mileage || '________'} km</div><div><strong>Paliwo:</strong> ${escapeHtml(order.fuel_level || '________')}</div><div><strong>Kluczyki:</strong> ${order.keys_count ?? '____'}</div><div><strong>Dokumenty:</strong> ${escapeHtml(order.documents || '________________')}</div></div><h2>Życzenie klienta / zgłaszane usterki</h2><div class="box">${escapeHtml(order.customer_request || '')}<div class="line"></div><div class="line"></div></div><h2>Stan pojazdu i wyposażenie</h2><div class="box">${escapeHtml(order.vehicle_condition || '')}<div class="line"></div><div class="line"></div></div><h2>Oświadczenia i zgody klienta</h2>${consent('Wyrażam zgodę na wykonanie uzgodnionych prac serwisowych.')}${consent('Wyrażam zgodę na wykonanie jazdy próbnej pojazdem przez pracownika serwisu.')}${consent('Akceptuję zmianę uzgodnionej ceny do kwoty 500 zł brutto bez dodatkowego powiadomienia.')}${consent('Zobowiązuję się odebrać pojazd w ciągu 24 godzin od otrzymania informacji o gotowości pojazdu.')}` : `<h2>Wykonane prace i części</h2><table><thead><tr><th>Lp.</th><th>Typ</th><th>Pozycja</th><th>Nr kat.</th><th>Ilość</th><th>Wartość netto</th></tr></thead><tbody>${items || '<tr><td colspan="6">Brak pozycji</td></tr>'}</tbody></table><div class="total">Razem netto: ${money(order.net_total)}</div><h2>Potwierdzenie wydania</h2><div class="box">Uwagi przy wydaniu: ${escapeHtml(order.release_notes || '')}<div class="line"></div><div class="line"></div></div>${consent('Potwierdzam odbiór pojazdu, kluczyków i pozostawionych dokumentów.')}${consent('Zapoznałem/am się z zakresem wykonanych prac i zaleceniami serwisu.')}${consent('Nie zgłaszam zastrzeżeń do stanu pojazdu w chwili odbioru.')}`}
  <p class="note">Dokument sporządzono w dwóch jednobrzmiących egzemplarzach, po jednym dla klienta i serwisu.</p><div class="signatures"><div class="signature">Data i podpis klienta</div><div class="signature">Podpis pracownika serwisu</div></div></body></html>`;
}

const checkupSections = [
  ['Ogumienie i koła', [
    'Przód lewe – bieżnik ____ mm, ciśnienie ____ bar',
    'Przód prawe – bieżnik ____ mm, ciśnienie ____ bar',
    'Tył lewe – bieżnik ____ mm, ciśnienie ____ bar',
    'Tył prawe – bieżnik ____ mm, ciśnienie ____ bar',
    'Koło zapasowe / dojazdowe',
    'Stan felg i śrub/nakrętek',
  ]],
  ['Hamulce', [
    'Klocki hamulcowe – przód',
    'Klocki hamulcowe – tył',
    'Tarcze / szczęki – przód',
    'Tarcze / szczęki – tył',
    'Poziom i stan płynu hamulcowego',
    'Hamulec postojowy',
  ]],
  ['Płyny eksploatacyjne', [
    'Olej silnikowy – poziom i stan',
    'Płyn chłodniczy',
    'Płyn do spryskiwaczy',
    'Płyn wspomagania kierownicy',
    'Olej w skrzyni biegów (jeśli dotyczy)',
  ]],
  ['Zawieszenie i układ kierowniczy', [
    'Amortyzatory – przód',
    'Amortyzatory – tył',
    'Tuleje, drążki kierownicze, łożyska',
    'Geometria / zbieżność kół',
    'Łożyska kół',
  ]],
  ['Oświetlenie i elektryka', [
    'Światła mijania',
    'Światła drogowe',
    'Kierunkowskazy i światła awaryjne',
    'Światła stop i tylne',
    'Oświetlenie tablicy rejestracyjnej',
    'Akumulator – stan i napięcie',
  ]],
  ['Pasy, filtry, wycieraczki', [
    'Pasek klinowy / wieloklinowy',
    'Pasek / łańcuch rozrządu (jeśli widoczny)',
    'Filtr powietrza',
    'Filtr kabinowy',
    'Filtr paliwa',
    'Filtr oleju',
    'Wycieraczki przód i tył',
  ]],
  ['Układ wydechowy i podwozie', [
    'Tłumik i katalizator',
    'Szczelność układu wydechowego',
    'Stan podwozia / korozja',
    'Wycieki płynów',
  ]],
  ['Diagnostyka komputerowa (OBD)', [
    'Odczyt kodów błędów',
    'Kontrola czujników i sterowników',
  ]],
];

const checkupRow = label => `<tr><td>${escapeHtml(label)}</td><td class="chk">□</td><td class="chk">□</td><td class="chk">□</td><td class="notes"></td></tr>`;

function printableCheckupForm(order) {
  const sections = checkupSections.map(([title, items]) => `<h2>${escapeHtml(title)}</h2><table><thead><tr><th>Element</th><th>OK</th><th>Uwaga</th><th>Wymiana</th><th>Uwagi</th></tr></thead><tbody>${items.map(checkupRow).join('')}</tbody></table>`).join('');
  return `<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>Karta przeglądu ${escapeHtml(order.number)}</title><style>@page{size:A4;margin:12mm}*{box-sizing:border-box}body{font:11px Arial;color:#171d28;margin:0}h1{font-size:20px;margin:0}h2{font-size:12px;margin:14px 0 4px;border-bottom:2px solid #ed6b3f;padding-bottom:4px}.head{display:flex;justify-content:space-between;align-items:start}.brand{font-size:16px;font-weight:800;color:#ed6b3f}.meta{text-align:right;line-height:1.5}.grid{display:grid;grid-template-columns:1fr 1fr;gap:4px 22px;margin-bottom:6px}.box{border:1px solid #bbb;min-height:48px;padding:6px;white-space:pre-wrap}.notes-box{min-height:140px}.line{border-bottom:1px dotted #777;height:22px}table{width:100%;border-collapse:collapse;margin-bottom:2px}th,td{border:1px solid #bbb;padding:4px 6px;text-align:left}th{background:#f2f3f5}td.chk{text-align:center;width:48px}td.notes{width:220px;height:24px}.signatures{display:grid;grid-template-columns:1fr 1fr;gap:60px;margin-top:30px;text-align:center}.signature{border-top:1px solid #333;padding-top:6px}.note{font-size:9px;color:#555;line-height:1.4}@media print{button{display:none}}</style></head><body>
  <div class="head"><div><div class="brand">NOVA WORKSHOP</div><h1>Karta przeglądu technicznego pojazdu</h1></div><div class="meta"><strong>${escapeHtml(order.number)}</strong><br>Data: ${new Date().toLocaleString('pl-PL')}</div></div>
  <h2>Klient i pojazd</h2><div class="grid"><div><strong>Klient:</strong> ${escapeHtml(order.client_name)}<br><strong>Telefon:</strong> ${escapeHtml(order.client_phone)}</div><div><strong>Pojazd:</strong> ${escapeHtml(order.make)} ${escapeHtml(order.model)} (${order.year || '—'})<br><strong>Rejestracja:</strong> ${escapeHtml(order.registration)}<br><strong>VIN:</strong> ${escapeHtml(order.vin || '—')}</div></div>
  <h2>Dane przeglądu</h2><div class="grid"><div><strong>Przebieg:</strong> ${order.intake_mileage || order.vehicle_mileage || '________'} km</div><div><strong>Mechanik:</strong> ______________________</div></div>
  ${sections}
  <h2>Uwagi i zalecenia</h2><div class="box notes-box">${'<div class="line"></div>'.repeat(6)}</div>
  <p class="note">Legenda: OK – sprawne, Uwaga – do obserwacji / zalecana wymiana w przyszłości, Wymiana – wymagana wymiana lub naprawa.</p>
  <div class="signatures"><div class="signature">Data i podpis mechanika</div><div class="signature">Podpis kontroli jakości</div></div></body></html>`;
}

function printOrderForm(type) {
  if (!state.currentOrder) return;
  if (type === 'checkup') return openPrintWindow(printableCheckupForm(state.currentOrder));
  openPrintWindow(printableOrderForm(state.currentOrder, type));
}

async function openDocumentScanner(context = {}) {
  stopDocumentScanner();
  if (state.scannerStream) state.scannerStream.getTracks().forEach(track => track.stop());
  state.scannerStream = null;
  state.scanContext = context;
  openModal({ eyebrow: 'Lokalne OCR · dane nie opuszczają urządzenia', title: 'Skanuj dowód rejestracyjny', className: 'scanner-modal', content: `
    <div class="scanner-content">
      <div class="camera-stage"><video id="document-camera" autoplay muted playsinline></video><div class="document-guide">
        <span class="scan-zone" data-scan-zone="registration">A · Rejestracja</span>
        <span class="scan-zone" data-scan-zone="year">B · Data</span>
        <span class="scan-zone" data-scan-zone="make">D.1 · Marka</span>
        <span class="scan-zone" data-scan-zone="model">D.3 · Model</span>
        <span class="scan-zone" data-scan-zone="vin">E · VIN</span>
      </div><div class="scanner-line"></div></div>
      <div class="scanner-status" id="scanner-status"><span class="scan-pulse"></span><div><strong>Uruchamiamy kamerę…</strong><small>Połóż dokument na płaskiej powierzchni i ustaw go w ramce.</small></div></div>
      <div class="scan-fields" id="scan-fields">${['A · Rejestracja','B · Rok','D.1 · Marka','D.3 · Model','E · VIN'].map(label => `<span>${label}<b>czekam</b></span>`).join('')}</div>
      <div class="scanner-actions"><button type="button" class="secondary-button" ${context.newClientFromOrder ? 'data-back-to-new-client' : 'data-close-modal'}>Anuluj</button><button type="button" class="secondary-button" id="enable-document-camera">Zezwól na kamerę</button><label class="secondary-button file-button">Wybierz zdjęcie<input id="document-file" type="file" accept="image/*,.heic,.heif" capture="environment"></label><button type="button" class="secondary-button" id="capture-document">Sprawdź teraz</button><button type="button" class="primary-button" id="finish-document-scan" disabled>Zakończ i uzupełnij ręcznie</button></div>
    </div>` });
  await requestDocumentCamera();
}

function cameraErrorMessage(error) {
  if (!window.isSecureContext) return 'Kamera wymaga bezpiecznego połączenia HTTPS albo lokalnego adresu 127.0.0.1.';
  if (!navigator.mediaDevices?.getUserMedia) return 'Ta przeglądarka nie udostępnia obsługi kamery.';
  if (error?.name === 'NotAllowedError') return 'Dostęp został zablokowany. Kliknij ikonę kamery przy adresie strony, wybierz „Zezwalaj”, a następnie ponów próbę.';
  if (error?.name === 'NotFoundError') return 'Nie znaleziono kamery podłączonej do urządzenia.';
  if (error?.name === 'NotReadableError') return 'Kamera jest zajęta przez inny program albo zablokowana w ustawieniach systemu.';
  return 'Sprawdź uprawnienia kamery w przeglądarce i ustawieniach systemu, a następnie ponów próbę.';
}

async function requestDocumentCamera() {
  const video = modalLayer.querySelector('#document-camera');
  const status = modalLayer.querySelector('#scanner-status');
  const stage = modalLayer.querySelector('.camera-stage');
  const permissionButton = modalLayer.querySelector('#enable-document-camera');
  if (!video || !status) return;
  stopDocumentScanner();
  if (state.scannerStream) state.scannerStream.getTracks().forEach(track => track.stop());
  state.scannerStream = null;
  stage?.classList.remove('camera-unavailable');
  status.innerHTML = '<span class="scan-pulse"></span><div><strong>Prosimy o dostęp do kamery…</strong><small>Potwierdź zezwolenie w oknie przeglądarki.</small></div>';
  if (permissionButton) { permissionButton.disabled = true; permissionButton.textContent = 'Oczekiwanie na zgodę…'; }
  try {
    if (!navigator.mediaDevices?.getUserMedia) throw new DOMException('Camera API unavailable', 'NotSupportedError');
    const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: 'environment' }, width: { ideal: 1920 }, height: { ideal: 1080 } }, audio: false });
    state.scannerStream = stream;
    video.srcObject = stream;
    await video.play();
    const track = stream.getVideoTracks()[0];
    const capabilities = track.getCapabilities?.() || {};
    if (capabilities.focusMode?.includes('continuous')) await track.applyConstraints({advanced:[{focusMode:'continuous'}]}).catch(()=>{});
    modalLayer.querySelector('#scanner-status').innerHTML = '<span class="scan-pulse ready"></span><div><strong>Kamera obserwuje dokument</strong><small>Rozpoznane pola są zapamiętywane. Możesz zakończyć skan i uzupełnić resztę ręcznie.</small></div>';
    if (permissionButton) { permissionButton.disabled = false; permissionButton.textContent = 'Uruchom kamerę ponownie'; }
    state.scannerMonitor = { history: [], locked: {}, bestData: null, previewUrl: '', busy: false, attempts: 0, qualitySkips: 0, token: Date.now(), timer: null };
    scheduleScannerCycle(700);
  } catch (error) {
    stage?.classList.add('camera-unavailable');
    status.innerHTML = `<span class="scan-pulse error"></span><div><strong>Nie udało się uruchomić kamery</strong><small>${escapeHtml(cameraErrorMessage(error))}</small></div>`;
    if (permissionButton) { permissionButton.disabled = false; permissionButton.textContent = 'Ponów dostęp do kamery'; }
  }
}

function scheduleScannerCycle(delay = 750) {
  if (!state.scannerMonitor) return;
  state.scannerMonitor.timer = setTimeout(() => scanCameraCycle(), delay);
}

function documentFrame() {
  const video = modalLayer.querySelector('#document-camera');
  if (!video || !video.videoWidth) return null;
  const canvas = document.createElement('canvas');
  const sx = video.videoWidth * .06, sy = video.videoHeight * .08;
  const sw = video.videoWidth * .88, sh = video.videoHeight * .84;
  canvas.width = Math.min(1500, Math.round(sw)); canvas.height = Math.round(canvas.width * sh / sw);
  canvas.getContext('2d').drawImage(video, sx, sy, sw, sh, 0, 0, canvas.width, canvas.height);
  return canvas;
}

function frameQuality(canvas) {
  const sample = document.createElement('canvas'); sample.width = 180; sample.height = Math.max(100, Math.round(180 * canvas.height / canvas.width));
  const ctx = sample.getContext('2d', {willReadFrequently:true}); ctx.drawImage(canvas,0,0,sample.width,sample.height);
  const pixels = ctx.getImageData(0,0,sample.width,sample.height).data;
  const gray = new Float32Array(sample.width * sample.height); let sum = 0;
  for (let i=0,p=0;i<pixels.length;i+=4,p++){gray[p]=pixels[i]*.299+pixels[i+1]*.587+pixels[i+2]*.114;sum+=gray[p];}
  const brightness = sum / gray.length; let variance = 0, edges = 0;
  for (let y=1;y<sample.height-1;y++) for(let x=1;x<sample.width-1;x++){const i=y*sample.width+x;const lap=Math.abs(4*gray[i]-gray[i-1]-gray[i+1]-gray[i-sample.width]-gray[i+sample.width]);edges+=lap;variance+=(gray[i]-brightness)**2;}
  const sharpness = edges / ((sample.width-2)*(sample.height-2)); const contrast = Math.sqrt(variance/gray.length);
  if (brightness < 48) return {ok:false,message:'Za ciemno. Dodaj światło i unikaj cienia.',brightness,sharpness,contrast};
  if (brightness > 232) return {ok:false,message:'Za jasno. Usuń odblask z dokumentu.',brightness,sharpness,contrast};
  if (contrast < 18) return {ok:false,message:'Dokument jest zbyt blady lub poza ramką.',brightness,sharpness,contrast};
  if (sharpness < 10) return {ok:false,message:'Obraz jest nieostry. Przytrzymaj telefon nieruchomo.',brightness,sharpness,contrast};
  return {ok:true,brightness,sharpness,contrast};
}

function normalizedScanValue(value='') { return String(value).toUpperCase().replace(/[^A-Z0-9]/g,''); }

function scanConsensus(history, locked = {}) {
  const required = ['registration','make','model','vin'];
  const result = {};
  for (const field of required) {
    if (locked[field]) { result[field] = {value:locked[field],count:2,locked:true}; continue; }
    const counts = new Map();
    history.forEach(scan => { const value=String(scan[field]||'').trim(); const key=normalizedScanValue(value); if(key) counts.set(key,{value,count:(counts.get(key)?.count||0)+1}); });
    const best = [...counts.values()].sort((a,b)=>b.count-a.count)[0];
    result[field] = best || {value:'',count:0};
  }
  if (locked.year) result.year = {value:locked.year,count:2,locked:true};
  else {
    const validYears = history.map(scan => Number.parseInt(scan.year,10)).filter(year => Number.isInteger(year) && year >= 1886 && year <= new Date().getFullYear()+1);
    const earliestYear = validYears.length ? Math.min(...validYears) : null;
    result.year = earliestYear ? {value:String(earliestYear),count:validYears.filter(year=>year===earliestYear).length} : {value:'',count:0};
  }
  result.ready = [...required,'year'].every(field => result[field].count >= 2) && normalizedScanValue(result.vin.value).length === 17;
  return result;
}

function scanResultData(monitor, latest, consensus) {
  const data = {...(monitor.bestData || {})};
  Object.entries(latest).forEach(([field,value]) => { if (value !== '' && value !== null && value !== undefined) data[field] = value; });
  ['registration','year','make','model','vin'].forEach(field => {
    if (consensus[field]?.value) data[field] = consensus[field].value;
  });
  data.raw_text = monitor.history.map((scan,index)=>`--- Odczyt ${index+1} ---\n${scan.raw_text || ''}`).join('\n');
  return data;
}

function renderScanProgress(consensus, attempts) {
  const values = [consensus.registration,consensus.year,consensus.make,consensus.model,consensus.vin];
  const fields = modalLayer.querySelectorAll('#scan-fields span');
  fields.forEach((field,index)=>{const item=values[index];field.classList.toggle('found',item.count>0);field.classList.toggle('stable',item.count>=2);field.querySelector('b').textContent=item.value ? `${item.value} · ${Math.min(item.count,2)}/2` : 'czekam';});
  const fieldNames = ['registration','year','make','model','vin'];
  fieldNames.forEach(name => {
    const zone = modalLayer.querySelector(`[data-scan-zone="${name}"]`);
    const item = consensus[name];
    if (!zone || !item) return;
    zone.classList.toggle('partial', item.count > 0 && item.count < 2);
    zone.classList.toggle('stable', item.count >= 2);
    zone.querySelector('b')?.remove();
    if (item.value) zone.insertAdjacentHTML('beforeend', `<b>${escapeHtml(item.value)}</b>`);
  });
  const finishButton = modalLayer.querySelector('#finish-document-scan');
  if (finishButton) finishButton.disabled = !values.some(item => item.value);
  const status = modalLayer.querySelector('#scanner-status');
  if (status) status.innerHTML = `<span class="scan-spinner"></span><div><strong>Odczyt ${attempts}: zapisano znalezione dane</strong><small>${consensus.ready ? 'Wszystkie pola są potwierdzone. Kończymy skanowanie…' : 'Zielone pola są już zablokowane. Możesz zakończyć teraz i uzupełnić czerwone pola ręcznie.'}</small></div>`;
}

async function scanCameraCycle(force = false) {
  const monitor = state.scannerMonitor;
  if (!monitor || monitor.busy || modalLayer.hidden) return;
  const canvas = documentFrame();
  if (!canvas) return scheduleScannerCycle();
  const quality = frameQuality(canvas);
  if (!quality.ok && !force) {
    monitor.qualitySkips = (monitor.qualitySkips || 0) + 1;
    const status=modalLayer.querySelector('#scanner-status'); if(status) status.innerHTML=`<span class="scan-pulse"></span><div><strong>Czekam na wyraźny dokument</strong><small>${quality.message}</small></div>`;
    if (monitor.qualitySkips % 4 !== 0) return scheduleScannerCycle(600);
    if(status) status.innerHTML='<span class="scan-spinner"></span><div><strong>Sprawdzamy dokument mimo słabszego kadru…</strong><small>Próbny odczyt pomoże ustalić położenie pól.</small></div>';
  }
  monitor.busy = true; const token = monitor.token;
  const blob = await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',.88));
  try {
    const data = await scanDocumentBlob(blob); if (!state.scannerMonitor || token !== state.scannerMonitor.token) return;
    monitor.attempts += 1; monitor.history.push(data); monitor.history = monitor.history.slice(-8);
    let consensus = scanConsensus(monitor.history, monitor.locked);
    ['registration','year','make','model','vin'].forEach(field => { if (!monitor.locked[field] && consensus[field]?.count >= 2) monitor.locked[field] = consensus[field].value; });
    consensus = scanConsensus(monitor.history, monitor.locked);
    monitor.bestData = scanResultData(monitor,data,consensus);
    monitor.previewUrl = canvas.toDataURL('image/jpeg',.78);
    renderScanProgress(consensus,monitor.attempts);
    if (consensus.ready) {
      const stable = monitor.bestData;
      const previewUrl = monitor.previewUrl;
      stopDocumentScanner(); if(state.scannerStream)state.scannerStream.getTracks().forEach(track=>track.stop());state.scannerStream=null;
      return showScanResult(stable,previewUrl);
    }
  } catch (error) {
    const status=modalLayer.querySelector('#scanner-status'); if(status)status.innerHTML=`<span class="scan-pulse error"></span><div><strong>Niepełny odczyt</strong><small>${escapeHtml(error.message)}. Kamera spróbuje ponownie.</small></div>`;
  } finally {
    if (state.scannerMonitor) { state.scannerMonitor.busy=false; scheduleScannerCycle(650); }
  }
}

async function captureDocumentFrame() {
  if (!state.scannerMonitor) return toast('Kamera nie jest jeszcze gotowa');
  await scanCameraCycle(true);
}

function finishDocumentScan() {
  const monitor = state.scannerMonitor;
  if (!monitor?.bestData) return toast('Skaner nie rozpoznał jeszcze żadnych danych');
  const data = monitor.bestData;
  const previewUrl = monitor.previewUrl;
  stopDocumentScanner();
  if (state.scannerStream) state.scannerStream.getTracks().forEach(track => track.stop());
  state.scannerStream = null;
  showScanResult(data, previewUrl);
}

async function processDocumentImage(blob, previewUrl = '') {
  if (!blob) return;
  stopDocumentScanner();
  if (state.scannerStream) state.scannerStream.getTracks().forEach(track => track.stop());
  state.scannerStream = null;
  const status = modalLayer.querySelector('#scanner-status');
  if (status) status.innerHTML = '<span class="scan-spinner"></span><div><strong>Rozpoznajemy dokument…</strong><small>Odczytujemy pola A, D, E oraz P.1 lokalnie na tym komputerze.</small></div>';
  try {
    const data = await scanDocumentBlob(blob);
    if (state.scannerStream) state.scannerStream.getTracks().forEach(track => track.stop());
    state.scannerStream = null;
    showScanResult(data, previewUrl || URL.createObjectURL(blob));
  } catch (error) {
    if (status) status.innerHTML = `<span class="scan-pulse error"></span><div><strong>Nie udało się odczytać dokumentu</strong><small>${escapeHtml(error.message)}. Popraw światło i spróbuj ponownie.</small></div>`;
  }
}

function showScanResult(data, previewUrl) {
  if (state.scanContext?.newClientFromOrder) {
    const draft = {
      ...(state.scanContext.clientDraft || {}),
      registration: data.registration || '', make: data.make || '', model: data.model || '',
      vin: data.vin || '', year: data.year || '', engine_capacity: data.engine_capacity || '',
    };
    state.scanContext = null;
    openModal({title:'Dodaj klienta i pojazd',eyebrow:'Dane pojazdu ze skanu',content:clientForm(true, draft)});
    toast('Dane pojazdu zostały uzupełnione ze skanu');
    return;
  }
  const selectedClient = state.scanContext?.clientId || state.orderDraft?.client_id || state.bootstrap.clients[0]?.id;
  modalLayer.querySelector('.scanner-content').innerHTML = `<form id="scan-result-form" class="scan-result-form">
    <div class="scan-preview"><img src="${previewUrl}" alt="Skan dowodu rejestracyjnego"><div><span class="status ${data.vin && data.registration ? 'green' : 'yellow'}">${data.vin && data.registration ? 'Dane rozpoznane' : 'Wymaga uzupełnienia'}</span><p>Sprawdź każdą wartość. OCR może pomylić podobne znaki, szczególnie 0/O i 1/I.</p></div></div>
    <div class="form-grid">
      <div class="field full"><label>Właściciel pojazdu *</label><select name="client_id" required>${clientOptions(selectedClient)}</select></div>
      <div class="field"><label>A · Numer rejestracyjny *</label><input name="registration" required value="${escapeHtml(data.registration)}" style="text-transform:uppercase"></div>
      <div class="field"><label>D.1 · Marka *</label><input name="make" required value="${escapeHtml(data.make)}"></div>
      <div class="field"><label>D.3 · Model *</label><input name="model" required value="${escapeHtml(data.model)}"></div>
      <div class="field full"><label>E · VIN *</label><input name="vin" required maxlength="17" value="${escapeHtml(data.vin)}" style="text-transform:uppercase"></div>
      <div class="field"><label>B · Rok pierwszej rejestracji</label><input name="year" type="number" min="1950" max="2030" value="${escapeHtml(data.year)}"></div>
      <div class="field"><label>Przebieg</label><input name="mileage" type="number" min="0"></div>
    </div>
    <details class="ocr-details"><summary>Pokaż tekst odczytany z dokumentu</summary><pre>${escapeHtml(data.raw_text)}</pre></details>
    <div class="scanner-actions"><button type="button" class="secondary-button" data-rescan-document>Powtórz skan</button><div><button class="secondary-button" name="intent" value="vehicle">Dodaj do klienta</button><button class="primary-button" name="intent" value="order">Dodaj i utwórz zlecenie</button></div></div>
  </form>`;
}

function showStatusMenu(id) {
  const options = state.auth?.role === 'worker' ? ['Nowe','Diagnostyka','W realizacji','Oczekuje na części','Gotowe do odbioru'] : ['Nowe','Diagnostyka','W realizacji','Oczekuje na części','Gotowe do odbioru','Zakończone','Anulowane'];
  openModal({eyebrow:'Aktualizacja zlecenia',title:'Zmień status',content:`<div style="display:grid;gap:8px">${options.map(x=>`<button class="secondary-button" style="justify-content:flex-start" data-set-status="${escapeHtml(x)}" data-id="${id}">${statusBadge(x)}<span>${escapeHtml(x)}</span></button>`).join('')}</div>`});
}

function openSearch() {
  openModal({ title: 'Szybkie wyszukiwanie', eyebrow: '⌘ K', className: 'search-modal', content: `<div class="search-box-large"><span>⌕</span><input id="global-search-input" autocomplete="off" placeholder="Wpisz minimum 2 znaki…"><kbd>ESC</kbd></div><div class="search-results" id="search-results"><div class="search-hint">Szukaj po nazwisku, telefonie, VIN, rejestracji lub numerze zlecenia.</div></div>` });
  modalLayer.querySelector('#global-search-input').focus();
}

async function submitForm(form, path) {
  const data = Object.fromEntries(new FormData(form));
  const result = await api(path, { method: 'POST', body: data });
  if (path === '/orders') state.orderDraft = null;
  closeModal(); toast(result.message); await loadBootstrap(); await navigate(state.route);
}

document.addEventListener('click', async event => {
  const close = event.target.closest('[data-close-modal]'); if (close) return closeModal();
  const allowDuplicate = event.target.closest('[data-allow-duplicate]');
  if (allowDuplicate) {
    const form = allowDuplicate.closest('form');
    if (form) {
      if (!form.querySelector('input[name="allow_duplicate"]')) {
        const hidden = document.createElement('input');
        hidden.type = 'hidden'; hidden.name = 'allow_duplicate'; hidden.value = '1';
        form.appendChild(hidden);
      }
      if (form.requestSubmit) form.requestSubmit();
      else form.dispatchEvent(new Event('submit', {cancelable:true, bubbles:true}));
    }
    return;
  }
  const backToOrder = event.target.closest('[data-back-to-order]'); if (backToOrder) return openModal({title:'Nowe zlecenie warsztatowe',content:orderForm(state.orderDraft || {})});
  const route = event.target.closest('[data-route-link]'); if (route) { location.hash = route.dataset.routeLink; return; }
  const action = event.target.closest('[data-action]')?.dataset.action;
  if (action === 'order') openModal({title:'Nowe zlecenie warsztatowe',content:orderForm()});
  if (action === 'client') openModal({title:'Nowy klient i pojazd',content:clientForm()});
  if (action === 'appointment') openModal({title:'Zaplanuj wizytę',content:appointmentForm()});
  if (action === 'message') openModal({title:'Nowa wiadomość SMS',content:messageForm()});
  if (action === 'scan') openDocumentScanner();
  if (action === 'stock') openModal({title:'Nowa pozycja magazynowa',eyebrow:'Przyjęcie towaru',content:inventoryForm()});
  if (action === 'invoice') openModal({title:'Wystaw dokument sprzedaży',eyebrow:'Sprzedaż',content:invoiceForm()});
  if (action === 'purchase') { openModal({title:'Dodaj dokument zakupu',eyebrow:'Zakup i przyjęcie magazynowe',className:'purchase-modal',content:purchaseForm()}); recalculatePurchase(); }
  if (action === 'user') openModal({title:'Nowe konto użytkownika',eyebrow:'Bezpieczeństwo',content:userForm()});
  if (action === 'employee') openModal({title:'Nowy pracownik',eyebrow:'Zespół',content:employeeForm()});
  if (action === 'logout') {
    try { await api('/auth/logout', {method:'POST',body:{}}); } catch (error) { /* Session may already be expired. */ }
    location.hash = '#dashboard';
    return showLogin();
  }
  const reportTab = event.target.closest('[data-report-tab]');
  if (reportTab && state.reportData) {
    state.reportTab = reportTab.dataset.reportTab;
    document.querySelectorAll('[data-report-tab]').forEach(button => button.classList.toggle('active',button === reportTab));
    document.querySelector('#report-content').innerHTML = reportContent(state.reportData,state.reportTab);
    return;
  }
  if (event.target.closest('[data-report-export]')) { exportReportCsv(); return; }
  if (event.target.closest('[data-report-print]')) { openModal({title:'Forma wydruku raportu',eyebrow:'Raport warsztatu',className:'report-print-modal',content:reportPrintForm()}); return; }
  const printInvoiceButton = event.target.closest('[data-print-invoice]'); if (printInvoiceButton) return printInvoice(printInvoiceButton.dataset.printInvoice);
  const viewPurchaseButton = event.target.closest('[data-view-purchase]'); if (viewPurchaseButton) return showPurchase(viewPurchaseButton.dataset.viewPurchase);
  const exportPurchaseButton = event.target.closest('[data-export-purchase]'); if (exportPurchaseButton) return exportPurchaseXml(exportPurchaseButton.dataset.exportPurchase);
  const printPurchaseButton = event.target.closest('[data-print-purchase]'); if (printPurchaseButton) return printPurchase(printPurchaseButton.dataset.printPurchase);
  if (event.target.closest('[data-add-purchase-item]')) { document.querySelector('#purchase-items').insertAdjacentHTML('beforeend',purchaseItemRow()); return recalculatePurchase(); }
  const removePurchaseItem = event.target.closest('[data-remove-purchase-item]'); if (removePurchaseItem) { removePurchaseItem.closest('[data-purchase-item]').remove(); return recalculatePurchase(); }
  const addHartAllocation = event.target.closest('[data-add-hart-allocation]');
  if (addHartAllocation) {
    addHartAllocation.closest('[data-import-item]').querySelector('.hart-allocations').insertAdjacentHTML('beforeend',hartAllocationRow(state.purchaseImport.orders));
    return recalculateHartImport();
  }
  const removeHartAllocation = event.target.closest('[data-remove-hart-allocation]');
  if (removeHartAllocation) { removeHartAllocation.closest('[data-import-allocation]').remove(); return recalculateHartImport(); }
  const editUser = event.target.closest('[data-edit-user]');
  if (editUser) {
    const user = state.adminData.users.find(item => String(item.id) === editUser.dataset.editUser);
    return openModal({title:'Edytuj konto',eyebrow:'Bezpieczeństwo',content:userForm(user)});
  }
  const editEmployee = event.target.closest('[data-edit-employee]');
  if (editEmployee) {
    const employee = state.adminData.employees.find(item => String(item.id) === editEmployee.dataset.editEmployee);
    return openModal({title:'Edytuj pracownika',eyebrow:'Zespół',content:employeeForm(employee)});
  }
  const addClientFromOrder = event.target.closest('[data-add-client-from-order]');
  if (addClientFromOrder) {
    state.orderDraft = Object.fromEntries(new FormData(document.querySelector('#order-form')));
    openModal({title:'Dodaj klienta i pojazd',eyebrow:'Bez opuszczania zlecenia',content:clientForm(true)});
    return;
  }
  const scanNewClient = event.target.closest('[data-scan-new-client]');
  if (scanNewClient) {
    const clientDraft = Object.fromEntries(new FormData(document.querySelector('#client-form-order')));
    openDocumentScanner({newClientFromOrder:true, clientDraft});
    return;
  }
  const backToNewClient = event.target.closest('[data-back-to-new-client]');
  if (backToNewClient) {
    const draft = state.scanContext?.clientDraft || {};
    state.scanContext = null;
    return openModal({title:'Dodaj klienta i pojazd',eyebrow:'Bez opuszczania zlecenia',content:clientForm(true, draft)});
  }
  const addVehicleFromOrder = event.target.closest('[data-add-vehicle-from-order]');
  if (addVehicleFromOrder) {
    state.orderDraft = Object.fromEntries(new FormData(document.querySelector('#order-form')));
    openModal({title:'Dodaj samochód',eyebrow:'Do wybranego klienta',content:vehicleForm(state.orderDraft.client_id, true)});
    return;
  }
  const scanFromOrder = event.target.closest('[data-scan-from-order]');
  if (scanFromOrder) {
    state.orderDraft = Object.fromEntries(new FormData(document.querySelector('#order-form')));
    openDocumentScanner({clientId: state.orderDraft.client_id, returnToOrder: true});
    return;
  }
  const scanClient = event.target.closest('[data-scan-client]'); if (scanClient) return openDocumentScanner({clientId: scanClient.dataset.scanClient});
  const addVehicleClient = event.target.closest('[data-add-vehicle-client]'); if (addVehicleClient) return openModal({title:'Dodaj samochód',eyebrow:'Karta pojazdu',content:vehicleForm(addVehicleClient.dataset.addVehicleClient)});
  if (event.target.closest('#enable-document-camera')) return requestDocumentCamera();
  if (event.target.closest('#capture-document')) return captureDocumentFrame();
  if (event.target.closest('#finish-document-scan')) return finishDocumentScan();
  if (event.target.closest('[data-rescan-document]')) return openDocumentScanner(state.scanContext || {});
  const client = event.target.closest('[data-client-id]'); if (client) showClient(client.dataset.clientId);
  const status = event.target.closest('[data-order-status]'); if (status) showStatusMenu(status.dataset.orderStatus);
  const setStatus = event.target.closest('[data-set-status]'); if (setStatus) { await api(`/orders/${setStatus.dataset.id}`, {method:'PATCH',body:{status:setStatus.dataset.setStatus}}); closeModal(); toast('Status zlecenia zaktualizowany'); navigate(state.route); }
  const archiveOrder = event.target.closest('[data-archive-order]');
  if (archiveOrder) {
    const makeArchived = archiveOrder.dataset.archived !== '1';
    if (makeArchived && !confirm('Zarchiwizować zlecenie? Zniknie z list, ale pozostanie w historii.')) return;
    try {
      await api(`/orders/${archiveOrder.dataset.archiveOrder}`, {method:'PATCH', body:{archived: makeArchived}});
      closeModal(); toast(makeArchived ? 'Zlecenie zarchiwizowane' : 'Zlecenie przywrócone'); await navigate(state.route);
    } catch (error) { toast(error.message); }
    return;
  }
  const archiveClient = event.target.closest('[data-archive-client]');
  if (archiveClient) {
    const makeArchived = archiveClient.dataset.archived !== '1';
    if (makeArchived && !confirm('Zarchiwizować klienta? Zniknie z list, ale pozostanie w historii.')) return;
    try {
      await api(`/clients/${archiveClient.dataset.archiveClient}`, {method:'PATCH', body:{archived: makeArchived}});
      closeModal(); toast(makeArchived ? 'Klient zarchiwizowany' : 'Klient przywrócony'); await renderClients();
    } catch (error) { toast(error.message); }
    return;
  }
  const loadMore = event.target.closest('[data-load-more]');
  if (loadMore) {
    const view = loadMore.dataset.loadMore;
    if (view === 'orders') { state.ordersLimit = (state.ordersLimit || 100) + 100; await renderOrders(); }
    else if (view === 'clients') { state.clientsLimit = (state.clientsLimit || 100) + 100; await renderClients(); }
    else if (view === 'inventory') { state.inventoryLimit = (state.inventoryLimit || 100) + 100; await renderInventory(); }
    return;
  }
  const toggleArchOrders = event.target.closest('[data-toggle-archived-orders]');
  if (toggleArchOrders) { state.ordersArchived = !state.ordersArchived; state.ordersLimit = 100; await renderOrders(); return; }
  const toggleArchClients = event.target.closest('[data-toggle-archived-clients]');
  if (toggleArchClients) { state.clientsArchived = !state.clientsArchived; state.clientsLimit = 100; await renderClients(); return; }
  const issueStock = event.target.closest('[data-issue-stock]'); if (issueStock) return openIssueStockModal(issueStock.dataset.issueStock);
  const stock = event.target.closest('[data-stock-delta]'); if (stock) { await api(`/inventory/${stock.dataset.stockId}`, {method:'PATCH',body:{delta:Number(stock.dataset.stockDelta)}}); toast('Stan magazynowy zaktualizowany'); renderInventory(); }
  const calendarView = event.target.closest('[data-calendar-view]');
  if (calendarView) { state.calendarView=calendarView.dataset.calendarView; return renderCalendar(); }
  const calendarShift = event.target.closest('[data-calendar-shift]');
  if (calendarShift) {
    const current = new Date(`${state.calendarDate || state.bootstrap.today}T12:00`);
    const amount = Number(calendarShift.dataset.calendarShift);
    if (state.calendarView === 'month') current.setMonth(current.getMonth()+amount,1);
    else current.setDate(current.getDate()+amount*(state.calendarView === 'week'?7:1));
    state.calendarDate = isoDate(current); state.calendarMonth=state.calendarDate.slice(0,7);
    return renderCalendar();
  }
  if (event.target.closest('#calendar-today')) { state.calendarDate=state.bootstrap.today; state.calendarMonth=state.bootstrap.today.slice(0,7); return renderCalendar(); }
  const day = event.target.closest('[data-day]'); if (day) { state.calendarDate=day.dataset.day; state.calendarMonth=day.dataset.day.slice(0,7); return renderCalendar(); }
  const openDay = event.target.closest('[data-calendar-open-day]'); if (openDay) { state.calendarDate=openDay.dataset.calendarOpenDay; state.calendarMonth=state.calendarDate.slice(0,7); state.calendarView='day'; return renderCalendar(); }
  const plan = event.target.closest('[data-plan-date]'); if (plan) return openModal({title:'Zaplanuj wizytę',eyebrow:'Planer pracownika',content:appointmentForm({date:plan.dataset.planDate,employeeId:plan.dataset.planEmployee})});
  const searchResult = event.target.closest('[data-search-route]'); if (searchResult) { closeModal(); location.hash=searchResult.dataset.searchRoute; }
  const addItem = event.target.closest('[data-add-item]');
  if (addItem) {
    document.querySelector('#order-items').insertAdjacentHTML('beforeend', orderItemRow({kind:addItem.dataset.addItem,name:'',sku:'',quantity:1,unit_price:0}));
    recalculateOrderItems();
  }
  const removeItem = event.target.closest('[data-remove-item]'); if (removeItem) { removeItem.closest('[data-order-item]').remove(); recalculateOrderItems(); }
  const deletePhoto = event.target.closest('[data-delete-order-photo]');
  if (deletePhoto) {
    const result = await api(`/orders/${deletePhoto.dataset.orderId}/photos/${deletePhoto.dataset.deleteOrderPhoto}`, {method:'DELETE'});
    await refreshOrderPhotos(deletePhoto.dataset.orderId);
    return toast(result.message);
  }
  const print = event.target.closest('[data-print-form]'); if (print) printOrderForm(print.dataset.printForm);
  const orderRow = event.target.closest('[data-order-id]');
  if (orderRow && !event.target.closest('button')) showOrder(orderRow.dataset.orderId);
});

document.addEventListener('change', async event => {
  if (event.target.id === 'hart-purchase-file') {
    const file = event.target.files[0];
    event.target.value = '';
    return importHartFile(file);
  }
  if (event.target.matches('[data-user-role]')) {
    const form = event.target.closest('form');
    const credential = form.querySelector('[data-user-credential]');
    const employee = form.querySelector('[data-user-employee]');
    const pinMode = event.target.value !== 'admin';
    credential.value = '';
    credential.minLength = pinMode ? 4 : 10;
    credential.maxLength = pinMode ? 4 : 128;
    credential.inputMode = pinMode ? 'numeric' : 'text';
    if (pinMode) credential.pattern = '[0-9]{4}'; else credential.removeAttribute('pattern');
    employee.required = event.target.value === 'worker';
    form.querySelector('[data-credential-help]').textContent = pinMode ? 'Dokładnie 4 cyfry.' : 'Minimum 10 znaków, co najmniej jedna litera i jedna cyfra.';
    const menuBox = form.querySelector('[data-menu-access]');
    if (menuBox) {
      menuBox.hidden = event.target.value === 'admin';
      const preset = new Set(ROLE_MENU_PRESET[event.target.value] || []);
      menuBox.querySelectorAll('input[name="menu"]').forEach(input => { input.checked = preset.has(input.value); });
    }
  }
  const photoInput = event.target.closest('[data-order-photo-camera],[data-order-photo-files]');
  if (photoInput) {
    const orderId = photoInput.dataset.orderPhotoCamera || photoInput.dataset.orderPhotoFiles;
    const files = [...photoInput.files];
    photoInput.value = '';
    return addOrderPhotos(orderId, files);
  }
  if (event.target.id === 'order-client') document.querySelector('#order-vehicle').innerHTML = vehicleOptions(event.target.value);
  if (event.target.id === 'appointment-client') document.querySelector('#appointment-vehicle').innerHTML = vehicleOptions(event.target.value);
  if (event.target.id === 'message-client') { const c=state.bootstrap.clients.find(x=>String(x.id)===event.target.value); document.querySelector('#message-phone').value=c?.phone||''; }
  if (event.target.id === 'message-template') { document.querySelector('#message-body').value=event.target.value; document.querySelector('#sms-count').textContent=event.target.value.length; }
  if (event.target.id === 'invoice-order') {
    const option = event.target.selectedOptions[0];
    if (option?.dataset.client) document.querySelector('#invoice-client').value = option.dataset.client;
    if (option?.dataset.net) document.querySelector('#invoice-net').value = Number(option.dataset.net).toFixed(2);
  }
  if (event.target.matches('.purchase-sku')) {
    const stock = state.purchaseInventory.find(item => item.sku.toUpperCase() === event.target.value.trim().toUpperCase());
    if (stock) {
      const row = event.target.closest('[data-purchase-item]');
      row.querySelector('.purchase-name').value = stock.name;
      row.querySelector('.purchase-category').value = stock.category;
      row.querySelector('.purchase-price').value = stock.purchase_price;
      row.querySelector('.purchase-sale').value = stock.sale_price;
    }
    recalculatePurchase();
  }
  if (event.target.id === 'document-file' && event.target.files[0]) processDocumentImage(event.target.files[0]);
  if (event.target.matches('.item-kind')) applyItemKindConstraints(event.target.closest('[data-order-item]'));
  if (event.target.closest('[data-order-item]')) recalculateOrderItems();
  if (event.target.closest('[data-purchase-item]') || event.target.closest('#purchase-form [name="vat"]')) recalculatePurchase();
  if (event.target.closest('[data-import-item]')) recalculateHartImport();
});

document.addEventListener('input', async event => {
  if (event.target.id === 'client-search') document.querySelectorAll('[data-client-id]').forEach(x=>x.hidden=!x.dataset.search.includes(event.target.value.toLowerCase()));
  if (event.target.id === 'tire-search') document.querySelectorAll('.tire-card').forEach(x=>x.hidden=!x.dataset.search.includes(event.target.value.toLowerCase()));
  if (event.target.id === 'stock-search') document.querySelectorAll('[data-stock-row]').forEach(x=>x.hidden=!x.dataset.search.includes(event.target.value.toLowerCase()));
  if (event.target.id === 'message-body') document.querySelector('#sms-count').textContent=event.target.value.length;
  if (event.target.closest('[data-order-item]')) recalculateOrderItems();
  if (event.target.closest('[data-import-item]')) recalculateHartImport();
  if (event.target.id === 'orders-search') { const items=await api(`/orders?q=${encodeURIComponent(event.target.value)}${state.ordersArchived?'&archived=1':''}`); document.querySelector('#orders-table').innerHTML=ordersTable(items); }
  if (event.target.id === 'global-search-input') {
    const result=document.querySelector('#search-results'); const q=event.target.value.trim();
    if(q.length<2){result.innerHTML='<div class="search-hint">Wpisz minimum 2 znaki.</div>';return;}
    const items=await api(`/search?q=${encodeURIComponent(q)}`);
    result.innerHTML=items.length?items.map(x=>`<button class="search-result" data-search-route="${x.route}"><span class="result-icon">${x.type[0]}</span><span><strong>${escapeHtml(x.title)}</strong><small>${escapeHtml(x.subtitle||'')}</small></span><em>${escapeHtml(x.type)}</em></button>`).join(''):'<div class="search-hint">Nic nie znaleziono.</div>';
  }
});

document.addEventListener('submit', async event => {
  event.preventDefault();
  try {
    if (event.target.id === 'login-form') {
      const result = await api('/auth/login', {method:'POST', body:Object.fromEntries(new FormData(event.target))});
      state.auth = result.user;
      state.csrfToken = result.csrf_token;
      event.target.reset();
      showApp();
      await loadBootstrap();
      if (!routeAllowed((location.hash.slice(1) || 'dashboard').split('/')[0])) location.hash = '#' + firstAllowedRoute();
      await navigate();
      return;
    }
    if (event.target.id === 'report-filter-form') {
      state.reportFilters = Object.fromEntries(new FormData(event.target));
      await renderReports();
      return;
    }
    if (event.target.id === 'report-print-form') {
      printSelectedReport(event.target);
      return;
    }
    if (event.target.id === 'worker-order-form') {
      const result = await api(`/orders/${event.target.dataset.id}`, {method:'PATCH',body:{status:event.target.elements.status.value}});
      closeModal(); toast(result.message); await navigate('orders');
      return;
    }
    if (event.target.id === 'order-form') await submitForm(event.target, '/orders');
    if (event.target.id === 'client-form') await submitForm(event.target, '/clients');
    if (event.target.id === 'appointment-form') await submitForm(event.target, '/appointments');
    if (event.target.id === 'message-form') await submitForm(event.target, '/messages');
    if (event.target.id === 'inventory-form') await submitForm(event.target, '/inventory');
    if (event.target.id === 'issue-stock-form') {
      const form = event.target;
      const orderId = form.elements.order_id.value;
      const quantity = Math.round(Number(form.elements.quantity.value || 0));
      const unitPrice = Number(form.elements.unit_price.value || 0);
      if (!orderId || quantity <= 0) return toast('Wybierz zlecenie i podaj ilość (pełne sztuki)');
      const order = await api(`/orders/${orderId}`);
      const items = (order.items || []).map(it => ({
        kind: it.kind, name: it.name, sku: it.sku, quantity: it.quantity,
        unit_price: it.unit_price, purchase_item_id: it.purchase_item_id || '', notes: it.notes || '',
      }));
      items.push({ kind: 'part', name: form.dataset.name, sku: form.dataset.sku, quantity, unit_price: unitPrice });
      await api(`/orders/${orderId}`, { method: 'PATCH', body: { items } });
      closeModal(); toast(`Wydano ${quantity} szt. na ${order.number}`); await renderInventory();
    }
    if (event.target.id === 'notification-settings-form') {
      const data = Object.fromEntries(new FormData(event.target));
      data.enabled = event.target.elements.enabled.checked;
      const result = await api('/admin/notification-settings', {method:'PATCH',body:data});
      toast(result.message); await renderAdmin();
    }
    if (event.target.id === 'user-form') {
      const data = Object.fromEntries(new FormData(event.target));
      data.menu = [...event.target.querySelectorAll('input[name="menu"]:checked')].map(input => input.value);
      const result = await api('/admin/users', {method:'POST', body:data});
      closeModal(); toast(result.message); await loadBootstrap(); await renderAdmin();
    }
    if (event.target.id === 'employee-form') await submitForm(event.target, '/admin/employees');
    if (event.target.id === 'invoice-form') await submitForm(event.target, '/invoices');
    if (event.target.id === 'purchase-form') {
      const data = Object.fromEntries(new FormData(event.target));
      data.items = [...event.target.querySelectorAll('[data-purchase-item]')].map(row => ({
        sku:row.querySelector('.purchase-sku').value,name:row.querySelector('.purchase-name').value,
        category:row.querySelector('.purchase-category').value,quantity:row.querySelector('.purchase-qty').value,
        unit_price:row.querySelector('.purchase-price').value,sale_price:row.querySelector('.purchase-sale').value,
      }));
      const result = await api('/purchases',{method:'POST',body:data});
      closeModal(); toast(result.message); await renderPurchases();
    }
    if (event.target.id === 'hart-import-form') {
      const decisions = [...event.target.querySelectorAll('[data-import-item]')].map(item => ({
        position:Number(item.dataset.position),
        sale_price:Number(item.querySelector('.hart-sale-price')?.value || 0),
        allocations:[...item.querySelectorAll('[data-import-allocation]')].map(row=>({
          order_id:row.querySelector('.hart-order').value,
          quantity:Math.round(Number(row.querySelector('.hart-qty').value || 0)),
        })).filter(x=>x.order_id && x.quantity>0),
      }));
      const result = await api('/purchases/import/commit',{method:'POST',body:{xml:state.purchaseImport.xml,decisions}});
      state.purchaseImport = null;
      closeModal(); toast(result.message); await loadBootstrap(); await renderPurchases();
    }
    if (event.target.id === 'user-edit-form') {
      const data = Object.fromEntries(new FormData(event.target));
      data.active = event.target.elements.active.checked;
      data.menu = [...event.target.querySelectorAll('input[name="menu"]:checked')].map(input => input.value);
      if (!data.password) delete data.password;
      const result = await api(`/admin/users/${event.target.dataset.id}`, {method:'PATCH',body:data});
      closeModal(); toast(result.message); await renderAdmin();
    }
    if (event.target.id === 'employee-edit-form') {
      const result = await api(`/admin/employees/${event.target.dataset.id}`, {method:'PATCH',body:Object.fromEntries(new FormData(event.target))});
      closeModal(); toast(result.message); await loadBootstrap(); await renderAdmin();
    }
    if (event.target.id === 'client-form-order') {
      const result = await api('/clients', {method:'POST',body:Object.fromEntries(new FormData(event.target))});
      await loadBootstrap();
      const draft = state.orderDraft || {};
      draft.client_id = String(result.id);
      draft.vehicle_id = String(result.vehicle_id || '');
      state.orderDraft = draft;
      toast('Klient dodany i wybrany w zleceniu');
      openModal({title:'Nowe zlecenie warsztatowe',content:orderForm(draft, result.id)});
    }
    if (event.target.id === 'order-detail-form') {
      const data = Object.fromEntries(new FormData(event.target));
      ['consent_work','consent_test_drive','consent_price_change','consent_pickup'].forEach(name => data[name] = event.target.elements[name].checked);
      data.items = [...event.target.querySelectorAll('[data-order-item]')].map(row => {
        const kind = row.querySelector('.item-kind').value;
        const rawQty = Number(row.querySelector('.item-qty').value || 0);
        return {
          kind,
          name: row.querySelector('.item-name').value,
          sku: row.querySelector('.item-sku').value,
          quantity: kind === 'part' ? Math.round(rawQty) : rawQty,
          unit_price: row.querySelector('.item-price').value,
          purchase_item_id: row.dataset.purchaseItemId || '',
        };
      });
      const result = await api(`/orders/${event.target.dataset.id}`, {method:'PATCH',body:data});
      closeModal(); toast(result.message); await navigate(state.route);
    }
    if (event.target.id === 'scan-result-form') {
      const data = Object.fromEntries(new FormData(event.target));
      delete data.intent;
      const intent = event.submitter?.value || 'vehicle';
      const vehicle = await api('/vehicles', {method:'POST',body:data});
      await loadBootstrap();
      toast(vehicle.message);
      if (intent === 'order') {
        const draft = state.orderDraft || {};
        draft.client_id = data.client_id; draft.vehicle_id = String(vehicle.id);
        state.orderDraft = draft;
        openModal({title:'Nowe zlecenie warsztatowe',content:orderForm(draft, data.client_id)});
      } else {
        closeModal();
        if (state.route === 'clients') await renderClients();
      }
    }
    if (event.target.id === 'vehicle-form') {
      const data = Object.fromEntries(new FormData(event.target));
      const result = await api('/vehicles', {method:'POST',body:data});
      await loadBootstrap(); toast(result.message);
      if (event.target.dataset.fromOrder === '1') {
        const draft = state.orderDraft || {}; draft.client_id=data.client_id; draft.vehicle_id=String(result.id); state.orderDraft=draft;
        openModal({title:'Nowe zlecenie warsztatowe',content:orderForm(draft,data.client_id)});
      } else {
        await showClient(data.client_id);
      }
    }
  } catch (error) {
    if (event.target.id === 'login-form') return showLogin(error.message);
    if (error.status === 409) showFormWarning(event.target, error);
    else toast(error.message);
  }
});

document.addEventListener('click', async event => {
  const filter=event.target.closest('[data-order-filter]'); if(filter){document.querySelectorAll('[data-order-filter]').forEach(x=>x.classList.remove('active'));filter.classList.add('active');const items=await api(`/orders?status=${encodeURIComponent(filter.dataset.orderFilter)}`);document.querySelector('#orders-table').innerHTML=ordersTable(items);}
  const stockFilter=event.target.closest('[data-stock-filter]'); if(stockFilter){document.querySelectorAll('[data-stock-filter]').forEach(x=>x.classList.remove('active'));stockFilter.classList.add('active');document.querySelectorAll('[data-stock-row]').forEach(x=>x.hidden=stockFilter.dataset.stockFilter==='low'&&x.dataset.low!=='true');}
});

document.querySelector('#global-add').addEventListener('click', () => openModal({title:'Nowe zlecenie warsztatowe',content:orderForm()}));
document.querySelector('#open-search').addEventListener('click', openSearch);
document.querySelector('#quick-scan').addEventListener('click', () => openDocumentScanner());
document.querySelector('#mobile-menu').addEventListener('click', () => document.querySelector('#sidebar').classList.toggle('open'));
window.addEventListener('hashchange', () => navigate());
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !modalLayer.hidden) closeModal();
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') { event.preventDefault(); openSearch(); }
  if (state.auth?.role !== 'worker' && event.key.toLowerCase() === 'n' && !['INPUT','TEXTAREA','SELECT'].includes(document.activeElement.tagName) && modalLayer.hidden) openModal({title:'Nowe zlecenie warsztatowe',content:orderForm()});
});

(async function init() {
  try {
    if (!await restoreSession()) return showLogin();
    await loadBootstrap();
    if (!routeAllowed((location.hash.slice(1) || 'dashboard').split('/')[0])) location.hash = '#orders';
    await navigate();
  }
  catch (error) { showLogin(error.message); }
})();
