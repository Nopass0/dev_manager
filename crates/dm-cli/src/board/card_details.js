'use strict';

// Legacy metadata is display-only: opening a disclosure never saves the board.
function makeCardDetails(task) {
  const description = task.description?.trim() || '';
  const tags = (task.tags || []).filter(tag => tag.trim() !== '');
  const hasPriority = Number.isInteger(task.priority) && task.priority > 0;
  if (!description && tags.length === 0 && !hasPriority) return null;

  const details = document.createElement('details');
  details.className = 'card-details';
  const summary = document.createElement('summary');
  summary.textContent = 'Детали';
  summary.setAttribute('aria-label', 'Детали карточки: ' + task.title);
  details.append(summary);
  if (description) {
    const note = document.createElement('p');
    note.className = 'card-description';
    note.textContent = description;
    details.append(note);
  }
  if (tags.length) {
    const list = document.createElement('ul');
    list.setAttribute('aria-label', 'Метки');
    for (const tag of tags) {
      const item = document.createElement('li');
      item.textContent = tag;
      list.append(item);
    }
    details.append(list);
  }
  if (hasPriority) {
    const priority = document.createElement('p');
    priority.className = 'card-priority';
    priority.textContent = 'Приоритет: ' + task.priority;
    details.append(priority);
  }
  return details;
}
