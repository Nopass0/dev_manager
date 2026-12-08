'use strict';

const columns = [...document.querySelectorAll('.column')];
const message = document.getElementById('message');
let tasks = [];
let dragged = null;
let marker = null;
let busy = false;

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

function render(focusId) {
  for (const column of columns) {
    const status = column.dataset.status;
    const list = document.getElementById(status);
    const items = tasks.filter(task => task.status === status);
    list.replaceChildren();
    items.forEach((task, index) => {
      const card = document.createElement('article');
      card.className = 'card';
      card.dataset.id = task.id;
      card.draggable = true;
      card.tabIndex = 0;

      const title = document.createElement('div');
      title.className = 'title';
      title.textContent = task.title;
      const actions = document.createElement('div');
      actions.className = 'actions';
      if (index > 0) actions.append(cardAction('↑', 'Поднять карточку', () => move(task.id, status, items[index - 1].id)));
      if (index < items.length - 1) actions.append(cardAction('↓', 'Опустить карточку', () => move(task.id, status, items[index + 2]?.id)));
      for (const [destination, label] of [['todo', 'Todo'], ['doing', 'Doing'], ['done', 'Done']]) {
        if (destination !== status) actions.append(cardAction(label, 'Переместить в ' + label, () => move(task.id, destination)));
      }
      const remove = cardAction('✕', 'Удалить карточку', () => mutate('/api/delete/' + encodeURIComponent(task.id)));
      remove.className = 'del';
      actions.append(remove);
      card.append(title, actions);
      list.append(card);

      card.addEventListener('pointerdown', event => {
        card.draggable = !(event.target instanceof Element && event.target.closest('button'));
      });
      card.addEventListener('dragstart', event => {
        if (busy || !event.dataTransfer) return event.preventDefault();
        dragged = card;
        card.classList.add('dragging');
        event.dataTransfer.effectAllowed = 'move';
        event.dataTransfer.setData('text/plain', task.id);
      });
      card.addEventListener('dragend', () => {
        card.classList.remove('dragging');
        dragged = null;
        clearMarker();
      });
      if (focusId === task.id) card.focus();
    });
  }
}

function targetIn(column, y) {
  return [...column.querySelectorAll('.card')].find(card => {
    const bounds = card.getBoundingClientRect();
    return card !== dragged && y < bounds.top + bounds.height / 2;
  });
}

for (const column of columns) {
  column.addEventListener('dragover', event => {
    if (!dragged || busy) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = 'move';
    const before = targetIn(column, event.clientY);
    const next = before || column;
    if (next === marker) return;
    clearMarker();
    marker = next;
    marker.classList.add(before ? 'drop-before' : 'drop-end');
  });
  column.addEventListener('drop', event => {
    if (!dragged || busy) return;
    event.preventDefault();
    const id = dragged.dataset.id;
    const before = targetIn(column, event.clientY);
    clearMarker();
    move(id, column.dataset.status, before?.dataset.id);
  });
}

document.addEventListener('dragover', event => {
  if (marker && event.target instanceof Element && !event.target.closest('.column')) clearMarker();
});

async function load(focusId) {
  const response = await fetch('/api/tasks');
  if (!response.ok) throw new Error('load');
  tasks = await response.json();
  render(focusId);
}

async function mutate(path, focusId) {
  if (busy) return false;
  busy = true;
  message.textContent = '';
  try {
    const response = await fetch(path, {method: 'POST'});
    if (!response.ok) {
      message.textContent = response.status === 409
        ? 'Позиция уже изменилась. Обновите доску и повторите.'
        : 'Изменение не сохранено. Доска оставлена без изменений.';
      return false;
    }
    try {
      await load(focusId);
    } catch {
      message.textContent = 'Изменение сохранено, но доска не обновилась. Перезагрузите страницу.';
    }
    return true;
  } catch {
    message.textContent = 'Нет ответа сервера. Обновите доску перед повторной попыткой.';
    return false;
  } finally {
    busy = false;
  }
}

function move(id, status, before) {
  const url = '/api/move/' + encodeURIComponent(id) + '/' + status;
  return mutate(before ? url + '/' + encodeURIComponent(before) : url, id);
}

async function add() {
  const input = document.getElementById('nt');
  const title = input.value.trim();
  if (title && await mutate('/api/add/' + encodeURIComponent(title))) input.value = '';
}

load().catch(() => { message.textContent = 'Не удалось загрузить доску. Проверьте файл проекта.'; });
