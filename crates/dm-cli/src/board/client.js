'use strict';

const columns = [...document.querySelectorAll('.column')];
const message = document.getElementById('message');
const refreshButton = document.getElementById('board-refresh');
const search = document.getElementById('board-search');
const searchStatus = document.getElementById('board-search-status');
const tagFilter = document.getElementById('board-tag');
const priorityFilter = document.getElementById('board-priority');
const clearFilters = document.getElementById('board-clear-filters');
const jumpResults = document.getElementById('board-jump-results');
const jumpLastResult = document.getElementById('board-jump-last-result');
const cardRows = new Map();
const columnSnapshots = new Map();
let cardTitleSequence = 0;
const addForm = document.getElementById('board-add');
const addInput = document.getElementById('nt');
const addButton = document.getElementById('board-add-submit');
let addRevision = 0;
let filtering = false;
let loaded = false;
let tasks = [];
let dragged = null;
let marker = null;
let busy = false;
let unknownWrite = false;
const unknownWriteMessage = 'Нет ответа сервера. Обновите доску перед повторной попыткой.';
let dragPoint = null;
let scrollFrame = 0;
let touchDrag = null;
const TOUCH_START_DISTANCE = 8;
const openMoveDialog = bindMoveDialog({
  getTasks: () => tasks,
  move: (id, where, before, onConflict) => move(id, where, before, onConflict),
  report: () => message.textContent,
});

const openEditDialog = bindEditDialog({save: editCard, reconcile: reconcileEdit});

function clearMarker() {
  if (marker) marker.classList.remove('drop-before', 'drop-end');
  marker = null;
}

function cardAction(text, title, callback) {
  const button = document.createElement('button');
  button.type = 'button';
  button.textContent = text;
  button.setAttribute('aria-label', title);
  button.addEventListener('click', callback);
  return button;
}

function filterKey(text) {
  return text.trim().toLowerCase().normalize('NFC');
}

// Search each normalized field separately; a query never spans field boundaries.
function matchesSearch(row, query) {
  if (!query || row.title.includes(query) || row.description.includes(query)) return true;
  for (const label of row.tags) {
    if (label.includes(query)) return true;
  }
  return false;
}

function refreshTagOptions() {
  const chosen = tagFilter.value;
  const selected = tagFilter.selectedOptions[0];
  const chosenLabel = selected?.dataset.label || selected?.textContent || chosen;
  const labels = new Map();
  for (const task of tasks) {
    for (const label of task.tags || []) {
      const key = filterKey(label);
      if (key && !labels.has(key)) labels.set(key, label.trim());
    }
  }
  const options = document.createDocumentFragment();
  options.append(new Option('Все метки', ''));
  const compare = new Intl.Collator(document.documentElement.lang || 'ru');
  for (const [key, display] of [...labels].sort(([a], [b]) => compare.compare(a, b))) {
    options.append(new Option(display, key));
  }
  if (chosen && !labels.has(chosen)) {
    // A refresh from another tab must not silently broaden this user's filter.
    const missing = new Option(`Метка больше не используется: ${chosenLabel}`, chosen);
    missing.dataset.label = chosenLabel;
    options.append(missing);
  }
  tagFilter.replaceChildren(options);
  tagFilter.value = chosen;
  tagFilter.disabled = labels.size === 0 && !chosen;
}

function refreshPriorityOptions() {
  const chosen = priorityFilter.value;
  const values = new Set(tasks.map(task => task.priority ?? 0));
  const options = document.createDocumentFragment();
  options.append(new Option('Все приоритеты', ''));
  for (const priority of [...values].sort((a, b) => a - b)) {
    options.append(new Option(priority === 0 ? 'Без приоритета' : String(priority), String(priority)));
  }
  if (chosen !== '' && !values.has(Number(chosen))) {
    options.append(new Option(`Приоритет больше не используется: ${chosen}`, chosen));
  }
  priorityFilter.replaceChildren(options);
  priorityFilter.value = chosen;
  priorityFilter.disabled = values.size === 0 && chosen === '';
}

// Filtering only hides live rows: persisted data and DOM order stay unchanged.
function filterCards() {
  const query = filterKey(search.value);
  const tag = tagFilter.value;
  const priority = priorityFilter.value;
  filtering = query.length !== 0 || tag.length !== 0 || priority !== '';
  const clearDisabled = !loaded || (!search.value && !tag && priority === '');
  if (clearFilters.disabled !== clearDisabled) clearFilters.disabled = clearDisabled;
  let totalShown = 0;
  for (const column of columns) {
    const cards = cardRows.get(column) || [];
    let shown = 0;
    for (const row of cards) {
      const {card, tags, priority: rowPriority, restrictedActions} = row;
      const visible = matchesSearch(row, query) && (tag === '' || tags.has(tag))
        && (priority === '' || rowPriority === Number(priority));
      if (card.hidden === visible) card.hidden = !visible;
      if (card.draggable === filtering) card.draggable = !filtering;
      for (const button of restrictedActions) {
        if (button.disabled !== filtering) button.disabled = filtering;
      }
      if (visible) shown++;
    }
    const counter = column.querySelector('.column-count');
    const count = filtering ? `${shown}/${cards.length}` : String(cards.length);
    if (counter.textContent !== count) counter.textContent = count;
    const countDescription = column.querySelector('.column-count-description');
    const description = !loaded ? '' : filtering
      ? `Показано карточек: ${shown} из ${cards.length}`
      : `Карточек: ${cards.length}`;
    if (countDescription.textContent !== description) countDescription.textContent = description;
    const empty = column.querySelector('.column-empty');
    const emptyHidden = !loaded || shown > 0;
    if (empty.hidden !== emptyHidden) empty.hidden = emptyHidden;
    if (!emptyHidden) {
      const hint = cards.length > 0
        ? 'Нет совпадений в этой колонке.'
        : 'В колонке пока нет карточек.' + (filtering ? '' : ' Сюда можно переместить карточку.');
      if (empty.textContent !== hint) empty.textContent = hint;
    }
    totalShown += shown;
  }
  const status = filtering
    ? `Найдено: ${totalShown} из ${tasks.length}. Сбросьте поиск и фильтр, чтобы перемещать или удалять карточки.`
    : '';
  if (searchStatus.textContent !== status) searchStatus.textContent = status;
  const hideJump = !loaded || !filtering;
  const disableJump = hideJump || totalShown === 0;
  if (jumpResults.hidden !== hideJump) jumpResults.hidden = hideJump;
  if (jumpResults.disabled !== disableJump) jumpResults.disabled = disableJump;
  const hideLast = hideJump || totalShown < 2;
  if (jumpLastResult.hidden !== hideLast) jumpLastResult.hidden = hideLast;
  if (jumpLastResult.disabled !== hideLast) jumpLastResult.disabled = hideLast;
}

function render() {
  // Action closures capture the full task and its neighbours. Reuse rows
  // only while the entire ordered column snapshot is byte-for-byte equal.
  const changes = columns.map(column => {
    const status = column.dataset.status;
    const items = tasks.filter(task => task.status === status);
    return { column, status, items, snapshot: JSON.stringify(items) };
  }).filter(({column, snapshot}) => columnSnapshots.get(column) !== snapshot);
  // Disclosures stay open even on a card moved between two rebuilt columns.
  const expanded = new Set(changes.flatMap(({column}) => (cardRows.get(column) || [])
    .filter(({card}) => card.querySelector('.card-details[open]'))
    .map(({card}) => card.dataset.id)));
  for (const {column, status, items, snapshot} of changes) {
    const list = document.getElementById(status);
    const rows = [];
    const previousById = new Map((cardRows.get(column) || []).map(row => [row.card.dataset.id, row]));
    cardRows.set(column, rows);
    items.forEach((task, index) => {
      // Retain a row only when its rendered data, button presence and
      // captured movement anchors are unchanged. The label ID belongs to
      // the node, not its position. Rebuilt rows get fresh action closures.
      const signature = JSON.stringify([
        task, items[index - 1]?.id, items[index + 1]?.id, items[index + 2]?.id,
      ]);
      const previous = previousById.get(task.id);
      if (previous?.signature === signature && previous.card !== dragged &&
          previous.card !== touchDrag?.card && !previous.card.classList.contains('drop-before')) {
        rows.push(previous);
        return;
      }
      const card = document.createElement('article');
      card.className = 'card';
      card.dataset.id = task.id;
      card.draggable = true;
      card.tabIndex = 0;

      const title = document.createElement('div');
      title.className = 'title';
      title.id = `board-card-title-${++cardTitleSequence}`;
      title.textContent = task.title;
      card.setAttribute('aria-labelledby', title.id);
      const actions = document.createElement('div');
      actions.className = 'actions';
      if (index > 0) actions.append(cardAction('↑', 'Поднять карточку', () => move(task.id, status, items[index - 1].id)));
      if (index < items.length - 1) actions.append(cardAction('↓', 'Опустить карточку', () => move(task.id, status, items[index + 2]?.id)));
      for (const [destination, label] of [['todo', 'Todo'], ['doing', 'Doing'], ['done', 'Done']]) {
        if (destination !== status) actions.append(cardAction(label, 'Переместить в ' + label, () => move(task.id, destination)));
      }
      actions.append(cardAction('Переместить…', 'Переместить в выбранную позицию',
        event => { if (!busy && !dragged && !touchDrag) openMoveDialog(task, event.currentTarget); }));
      const edit = cardAction('Изменить', 'Редактировать карточку', event => {
        if (!busy && !dragged && !touchDrag) openEditDialog(task, event.currentTarget);
      });
      edit.className = 'edit-card';
      actions.append(edit);
      const remove = cardAction('✕', 'Удалить карточку', () => mutate('/api/delete/' + encodeURIComponent(task.id)));
      remove.className = 'del';
      actions.append(remove);
      for (const button of actions.children) button.setAttribute('aria-describedby', title.id);
      const handle = document.createElement('span');
      handle.className = 'drag-handle';
      handle.textContent = '⠿';
      handle.title = 'Перетащить карточку';
      handle.setAttribute('aria-hidden', 'true');
      bindTouchHandle(handle, card);
      card.append(title, handle, actions);
      const details = makeCardDetails(task);
      if (details) {
        details.open = expanded.has(task.id);
        card.append(details);
      }
      rows.push({
        card,
        signature,
        title: filterKey(task.title),
        description: filterKey(task.description || ''),
        priority: task.priority ?? 0,
        tags: new Set((task.tags || []).map(filterKey)),
        restrictedActions: [...actions.children].filter(action => action !== edit),
      });

      card.addEventListener('pointerdown', event => {
        card.draggable = !filtering && event.pointerType !== 'touch'
          && !(event.target instanceof Element && event.target.closest('button, .card-details'));
      });
      card.addEventListener('dragstart', event => {
        if (filtering || busy || touchDrag || !event.dataTransfer
          || (event.target instanceof Element && event.target.closest('.card-details'))) {
          return event.preventDefault();
        }
        dragged = card;
        card.classList.add('dragging');
        event.dataTransfer.effectAllowed = 'move';
        event.dataTransfer.setData('text/plain', task.id);
      });
      card.addEventListener('dragend', () => {
        card.classList.remove('dragging');
        dragged = null;
        stopDragScroll();
        clearMarker();
      });
    });
    // Remove only obsolete DOM rows. Insert new or moved rows in order,
    // leaving already-correct nodes attached (and their focus/disclosure
    // state untouched). The list contains only card elements.
    const retained = new Set(rows.map(row => row.card));
    for (const previous of previousById.values()) {
      if (!retained.has(previous.card)) previous.card.remove();
    }
    let cursor = list.firstChild;
    for (const {card} of rows) {
      if (card === cursor) cursor = cursor.nextSibling;
      else list.insertBefore(card, cursor);
    }
    columnSnapshots.set(column, snapshot);
  }
}

function touchColumn(x, y) {
  return document.elementFromPoint(x, y)?.closest('.column');
}

function dragAnchor(column, y) {
  return marker && column.contains(marker)
    ? (marker === column ? undefined : marker)
    : targetIn(column, y);
}

function finishTouchDrag() {
  const gesture = touchDrag;
  if (!gesture) return;
  touchDrag = null;
  gesture.card.classList.remove('dragging');
  if (dragged === gesture.card) dragged = null;
  stopDragScroll();
  clearMarker();
  if (gesture.handle.hasPointerCapture(gesture.pointerId)) {
    gesture.handle.releasePointerCapture(gesture.pointerId);
  }
}

function bindTouchHandle(handle, card) {
  handle.addEventListener('pointerdown', event => {
    if (filtering || event.pointerType !== 'touch' || !event.isPrimary || busy || dragged || touchDrag) return;
    handle.setPointerCapture(event.pointerId);
    touchDrag = {handle, card, pointerId: event.pointerId, x: event.clientX, y: event.clientY};
  });
  handle.addEventListener('pointermove', event => {
    const gesture = touchDrag;
    if (!gesture || event.pointerId !== gesture.pointerId) return;
    if (busy) return finishTouchDrag();
    const {clientX: x, clientY: y} = event;
    if (!dragged) {
      if (Math.hypot(x - gesture.x, y - gesture.y) < TOUCH_START_DISTANCE) return;
      dragged = card;
      card.classList.add('dragging');
    }
    const column = touchColumn(x, y);
    if (!column) {
      stopDragScroll();
      return clearMarker();
    }
    showMarker(column, y);
    dragPoint = {x, y};
    if (!scrollFrame) scrollFrame = requestAnimationFrame(dragScroll);
  });
  handle.addEventListener('pointerup', event => {
    if (event.pointerId !== touchDrag?.pointerId) return;
    const column = dragged && !busy ? touchColumn(event.clientX, event.clientY) : null;
    const before = column && dragAnchor(column, event.clientY);
    finishTouchDrag();
    if (column) move(card.dataset.id, column.dataset.status, before?.dataset.id);
  });
  for (const type of ['pointercancel', 'lostpointercapture']) {
    handle.addEventListener(type, event => {
      if (event.pointerId === touchDrag?.pointerId) finishTouchDrag();
    });
  }
}

// A physical keyboard can cancel a touch drag on a hybrid device.
document.addEventListener('keydown', event => {
  if (event.key !== 'Escape' || event.defaultPrevented || event.isComposing ||
      !touchDrag || document.querySelector('dialog[open]')) return;
  event.preventDefault();
  finishTouchDrag();
}, {capture: true});

document.addEventListener('pointerdown', event => {
  if (event.pointerType === 'touch' && touchDrag && event.pointerId !== touchDrag.pointerId) {
    finishTouchDrag();
  }
}, {capture: true});

function targetIn(column, y) {
  return [...column.querySelectorAll('.card')].find(card => {
    const bounds = card.getBoundingClientRect();
    return card !== dragged && y < bounds.top + bounds.height / 2;
  });
}

function showMarker(column, y) {
  const before = targetIn(column, y);
  const next = before || column;
  if (next === marker) return;
  clearMarker();
  marker = next;
  marker.classList.add(before ? 'drop-before' : 'drop-end');
}

function stopDragScroll() {
  dragPoint = null;
  if (scrollFrame) cancelAnimationFrame(scrollFrame);
  scrollFrame = 0;
}

// Scroll the document only while a drag is over a column edge.
// After each scroll, recompute the insertion marker at the same pointer.
function dragScroll() {
  scrollFrame = 0;
  if (!dragged || busy || !dragPoint) return;
  const {x, y} = dragPoint;
  const column = document.elementFromPoint(x, y)?.closest('.column');
  if (!column) return clearMarker();
  const edge = Math.min(72, innerHeight / 8);
  const amount = matchMedia('(prefers-reduced-motion: reduce)').matches ? 7 : 14;
  const delta = y < edge ? -amount : y > innerHeight - edge ? amount : 0;
  if (!delta) return;
  const previous = scrollY;
  window.scrollBy({top: delta, behavior: 'instant'});
  showMarker(column, y);
  if (scrollY !== previous) scrollFrame = requestAnimationFrame(dragScroll);
}

for (const column of columns) {
  column.addEventListener('dragover', event => {
    if (filtering || !dragged || busy || !event.dataTransfer) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = 'move';
    showMarker(column, event.clientY);
    dragPoint = {x: event.clientX, y: event.clientY};
    if (!scrollFrame) scrollFrame = requestAnimationFrame(dragScroll);
  });
  column.addEventListener('drop', event => {
    if (filtering || !dragged || busy) return;
    event.preventDefault();
    const id = dragged.dataset.id;
    // Commit the insertion position the user actually saw. Browser
    // dragover and drop can straddle the last auto-scrolled frame.
    const before = dragAnchor(column, event.clientY);
    stopDragScroll();
    clearMarker();
    move(id, column.dataset.status, before?.dataset.id);
  });
}

document.addEventListener('dragover', event => {
  if (event.target instanceof Element && !event.target.closest('.column')) {
    stopDragScroll();
    clearMarker();
  }
});
window.addEventListener('blur', () => {
  finishTouchDrag();
  stopDragScroll();
});
document.addEventListener('visibilitychange', () => {
  if (document.hidden) finishTouchDrag();
});

async function load(focusId) {
  const response = await fetch('/api/tasks');
  if (!response.ok) throw new Error('load');
  tasks = await response.json();
  loaded = true;
  // Snapshot the control reached while the server was busy. Render replaces
  // existing cards, so DOM node identity alone cannot restore keyboard focus.
  const focused = document.activeElement;
  const cardId = focused?.closest('.card')?.dataset.id;
  const action = focused?.closest('.actions button')?.getAttribute('aria-label');
  const summary = focused?.matches('.card-details summary');
  const edit = focused?.matches('.edit-card');
  refreshTagOptions();
  refreshPriorityOptions();
  render();
  filterCards();
  refreshButton.hidden = true;
  unknownWrite = false;
  if (focused === refreshButton) {
    search.focus();
  } else if (cardId && (cardId !== focusId || summary || edit)) {
    // A pending move must not take focus from Details or Edit on the same
    // card. If the initiating move button stayed focused, use the card below.
    const card = [...document.querySelectorAll('.card')].find(
      node => node.dataset.id === cardId && !node.hidden,
    );
    const control = action
      ? [...(card?.querySelectorAll('.actions button:not(:disabled)') || [])].find(
        button => button.getAttribute('aria-label') === action,
      )
      : summary ? card?.querySelector('.card-details summary') : null;
    (control || card || search).focus();
  } else if (focusId && (cardId || focused === document.body)) {
    const replacement = [...document.querySelectorAll('.card')].find(
      card => card.dataset.id === focusId && !card.hidden,
    );
    (replacement || search).focus();
  }
}

function offerUnknownWriteRefresh() {
  unknownWrite = true;
  message.textContent = unknownWriteMessage;
  refreshButton.hidden = false;
}

function offerSavedRefresh() {
  message.textContent = 'Изменение сохранено, но доска не обновилась.';
  refreshButton.hidden = false;
}

refreshButton.addEventListener('click', async () => {
  if (busy || refreshButton.hidden) return;
  busy = true;
  refreshButton.setAttribute('aria-busy', 'true');
  message.textContent = 'Обновляем доску…';
  try {
    await load();
    message.textContent = 'Доска обновлена.';
  } catch {
    if (unknownWrite) offerUnknownWriteRefresh();
    else offerSavedRefresh();
  } finally {
    refreshButton.removeAttribute('aria-busy');
    busy = false;
  }
});

async function editCard(id, payload) {
  if (busy || unknownWrite) return 'failed';
  busy = true;
  message.textContent = '';
  try {
    const response = await fetch('/api/edit/' + encodeURIComponent(id), {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
    });
    if (response.status === 409 || response.status === 404) {
      try { await load(); } catch { message.textContent = 'Не удалось обновить доску. Перезагрузите страницу.'; }
      return 'stale';
    }
    if (!response.ok) return 'failed';
    try {
      await load();
      return 'saved';
    } catch {
      offerSavedRefresh();
      return 'saved-refresh-failed';
    }
  } catch {
    offerUnknownWriteRefresh();
    return 'unknown';
  } finally {
    busy = false;
  }
}

// Reconcile only through a fresh GET; never replay an uncertain POST.
async function reconcileEdit(id, payload) {
  if (busy) return 'failed';
  busy = true;
  try {
    await load();
    const card = tasks.find(task => task.id === id);
    const matches = text => card && card.title === text.title && card.description === text.description;
    if (matches(payload.replacement)) {
      message.textContent = 'Сервер уже хранит этот текст.';
      return 'saved';
    }
    message.textContent = 'Доска обновлена.';
    if (matches(payload.expected)) return 'unchanged';
    return 'stale';
  } catch {
    offerUnknownWriteRefresh();
    return 'failed';
  } finally {
    busy = false;
  }
}

async function mutate(path, focusId, onConflict) {
  if (busy || unknownWrite) return false;
  busy = true;
  message.textContent = '';
  try {
    const response = await fetch(path, {method: 'POST'});
    if (!response.ok) {
      const missingMove = response.status === 404 && path.startsWith('/api/move/');
      if (response.status === 409 || missingMove) {
        // Refresh stale cards or positions without replaying the rejected write.
        try {
          await load(focusId);
          if (onConflict) onConflict();
          if (!missingMove) {
            message.textContent = 'Позиция уже изменилась. Доска обновлена. Выберите место заново.';
          } else {
            message.textContent = tasks.some(task => task.id === focusId)
              ? 'Карточку не удалось переместить. Доска обновлена.'
              : 'Карточка уже удалена. Доска обновлена.';
          }
        } catch {
          message.textContent = missingMove
            ? 'Карточку не удалось переместить и доска не обновилась. Перезагрузите страницу.'
            : 'Позиция уже изменилась, но доска не обновилась. Перезагрузите страницу.';
        }
      } else {
        message.textContent = 'Изменение не сохранено. Доска оставлена без изменений.';
      }
      return false;
    }
    try {
      await load(focusId);
    } catch {
      offerSavedRefresh();
    }
    return true;
  } catch {
    offerUnknownWriteRefresh();
    return false;
  } finally {
    busy = false;
  }
}

function move(id, status, before, onConflict) {
  const url = '/api/move/' + encodeURIComponent(id) + '/' + status;
  return mutate(before ? url + '/' + encodeURIComponent(before) : url, id, onConflict);
}

addInput.addEventListener('input', () => { addRevision++; });
// Enter confirms the current IME candidate, not the quick-add form.
addInput.addEventListener('keydown', event => {
  if (event.key === 'Enter' && event.isComposing) event.preventDefault();
});
addForm.addEventListener('submit', async event => {
  event.preventDefault();
  const title = addInput.value.trim();
  if (busy || addButton.disabled || !title) return;
  const revision = addRevision;
  addButton.disabled = true;
  try {
    if (await mutate('/api/add/' + encodeURIComponent(title)) && revision === addRevision) {
      addInput.value = '';
    }
  } finally {
    addButton.disabled = false;
  }
});

function onFilterChanged() {
  finishTouchDrag();
  stopDragScroll();
  clearMarker();
  filterCards();
}
search.addEventListener('input', onFilterChanged);
tagFilter.addEventListener('change', onFilterChanged);
priorityFilter.addEventListener('change', onFilterChanged);
clearFilters.addEventListener('click', () => {
  search.value = '';
  tagFilter.value = '';
  priorityFilter.value = '';
  onFilterChanged();
  search.focus();
});
function focusResult(last = false) {
  if (!filtering || dragged || touchDrag || document.querySelector('dialog[open]')) return false;
  // Read current rows: a refresh can replace their actual nodes.
  const results = document.querySelectorAll('.card:not([hidden]) .edit-card:not(:disabled)');
  const target = results[last ? results.length - 1 : 0];
  if (!target) return false;
  target.focus();
  return true;
}
jumpResults.addEventListener('click', () => focusResult());
jumpLastResult.addEventListener('click', () => focusResult(true));
search.addEventListener('keydown', event => {
  if (event.isComposing || event.defaultPrevented) return;
  if (event.key === 'Escape' && search.value) {
    event.preventDefault();
    search.value = '';
    onFilterChanged();
    return;
  }
  if (event.key !== 'Enter' || event.repeat || event.altKey || event.ctrlKey ||
      event.metaKey) return;
  if (focusResult(event.shiftKey)) event.preventDefault();
});

// Move focus without moving cards or changing filters.
document.addEventListener('keydown', event => {
  if (!['Escape', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Home', 'End', 'PageUp', 'PageDown'].includes(event.key) ||
      event.defaultPrevented || event.repeat || event.isComposing ||
      event.altKey || event.ctrlKey || event.shiftKey || event.metaKey ||
      !filtering || dragged || touchDrag || document.querySelector('dialog[open]')) return;
  const target = event.target;
  if (!(target instanceof HTMLElement) || target !== document.activeElement) return;
  const cards = '.card:not([hidden])';
  const editButtons = cards + ' .edit-card:not(:disabled)';
  // Keep the type of focus: reading the card and operating Edit are
  // separate stops for a keyboard or assistive-technology user.
  const selector = target.matches(cards) ? cards : editButtons;
  if (!target.matches(selector)) return;
  event.preventDefault();
  if (event.key === 'Escape') {
    search.focus();
    return;
  }
  const horizontal = event.key === 'ArrowLeft' || event.key === 'ArrowRight';
  if (horizontal || event.key === 'PageUp' || event.key === 'PageDown') {
    const current = columns.indexOf(target.closest('.column'));
    if (current < 0) return;
    const withinColumn = horizontal ?
      Array.from(columns[current].querySelectorAll(selector)).indexOf(target) : 0;
    const step = event.key === 'PageDown' || event.key === 'ArrowRight' ? 1 : -1;
    for (let i = current + step; i >= 0 && i < columns.length; i += step) {
      const matches = columns[i].querySelectorAll(selector);
      if (matches.length) {
        matches[Math.min(Math.max(0, withinColumn), matches.length - 1)].focus();
        break;
      }
    }
    return;
  }
  const results = Array.from(document.querySelectorAll(selector));
  const index = results.indexOf(target);
  if (index < 0) return;
  const next = event.key === 'Home' ? 0 :
    event.key === 'End' ? results.length - 1 :
    index + (event.key === 'ArrowDown' ? 1 : -1);
  results[next]?.focus();
});

// Focus only; never clear a filter or send a board write.
document.addEventListener('keydown', event => {
  if (event.defaultPrevented || event.repeat || event.isComposing ||
      event.code !== 'KeyF' || !event.ctrlKey || !event.shiftKey || event.altKey || event.metaKey ||
      dragged || touchDrag || document.querySelector('dialog[open]')) return;
  const target = event.target;
  if (target instanceof HTMLElement &&
      (target.isContentEditable || target.closest('input, textarea, select, [role="textbox"]'))) return;
  event.preventDefault();
  search.focus();
});

load().then(() => { addButton.disabled = false; }).catch(() => {
  message.textContent = 'Не удалось загрузить доску. Проверьте файл проекта.';
});
