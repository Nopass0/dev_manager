'use strict';

function bindEditDialog({save}) {
  const dialog = document.getElementById('edit-dialog');
  const title = document.getElementById('edit-card-title');
  const description = document.getElementById('edit-card-description');
  const cancel = document.getElementById('edit-cancel');
  const submit = document.getElementById('edit-submit');
  const error = document.getElementById('edit-error');
  const bytes = value => new TextEncoder().encode(value).length;
  let active = null;
  let waiting = false;
  let stale = false;

  function update() {
    const nextTitle = title.value.trim();
    submit.disabled = !active || waiting || stale || !nextTitle
      || bytes(nextTitle) > 512 || bytes(description.value) > 4096
      || (nextTitle === active.task.title && description.value === active.originalDescription);
  }

  cancel.addEventListener('click', () => { if (!waiting) dialog.close(); });
  dialog.addEventListener('cancel', event => { if (waiting) event.preventDefault(); });
  dialog.addEventListener('close', () => {
    if (dialog.open || !active) return;
    const {task, trigger} = active;
    active = null;
    const card = [...document.querySelectorAll('.card')].find(node => node.dataset.id === task.id && !node.hidden);
    (trigger.isConnected ? trigger : card?.querySelector('.edit-card') || document.getElementById('board-search')).focus();
  });
  title.addEventListener('input', update);
  // Enter confirms an IME candidate here; only a later Enter saves.
  title.addEventListener('keydown', event => {
    if (event.key === 'Enter' && event.isComposing) event.preventDefault();
  });
  description.addEventListener('input', update);
  dialog.querySelector('form').addEventListener('submit', async event => {
    event.preventDefault();
    if (submit.disabled || !active) return;
    const {task, originalDescription} = active;
    waiting = true;
    cancel.disabled = title.disabled = description.disabled = true;
    update();
    error.textContent = 'Сохраняем…';
    try {
      const result = await save(task.id, {
        expected: {title: task.title, description: task.description},
        replacement: {
          title: title.value.trim(),
          description: description.value === originalDescription ? task.description : description.value,
        },
      });
      if (result === 'saved' || result === 'saved-refresh-failed') {
        dialog.close();
      } else if (result === 'stale') {
        stale = true;
        error.textContent = 'Карточка изменилась в другой вкладке. Текст остался в форме. Скопируйте его и откройте карточку заново.';
      } else {
        error.textContent = 'Изменение не подтверждено. Текст остался в форме.';
      }
    } finally {
      waiting = false;
      cancel.disabled = title.disabled = description.disabled = false;
      update();
    }
  });

  return (task, trigger) => {
    if (dialog.open || waiting) return;
    title.value = task.title;
    description.value = task.description;
    active = {task, trigger, originalDescription: description.value};
    stale = false;
    error.textContent = '';
    update();
    dialog.showModal();
    title.focus();
  };
}
