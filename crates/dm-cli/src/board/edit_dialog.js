'use strict';

function bindEditDialog({save, reconcile}) {
  const dialog = document.getElementById('edit-dialog');
  const title = document.getElementById('edit-card-title');
  const description = document.getElementById('edit-card-description');
  const cancel = document.getElementById('edit-cancel');
  const submit = document.getElementById('edit-submit');
  const check = document.getElementById('edit-reconcile');
  const error = document.getElementById('edit-error');
  const bytes = value => new TextEncoder().encode(value).length;
  let active = null;
  let waiting = false;
  let stale = false;
  let uncertain = null;

  function update() {
    const nextTitle = title.value.trim();
    check.hidden = !uncertain;
    check.disabled = waiting;
    title.readOnly = description.readOnly = Boolean(uncertain);
    submit.disabled = !active || waiting || stale || uncertain !== null || !nextTitle
      || bytes(nextTitle) > 512 || bytes(description.value) > 4096
      || (nextTitle === active.task.title && description.value === active.originalDescription);
  }

  cancel.addEventListener('click', () => { if (!waiting) dialog.close(); });
  dialog.addEventListener('cancel', event => { if (waiting) event.preventDefault(); });
  dialog.addEventListener('close', () => {
    if (dialog.open || !active) return;
    const {task, trigger} = active;
    active = null;
    uncertain = null;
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
      const payload = {
        expected: {title: task.title, description: task.description},
        replacement: {
          title: title.value.trim(),
          description: description.value === originalDescription ? task.description : description.value,
        },
      };
      const result = await save(task.id, payload);
      if (result === 'saved' || result === 'saved-refresh-failed') {
        dialog.close();
      } else if (result === 'unknown') {
        uncertain = payload;
        error.textContent = 'Ответ потерян. Текст остался в форме. Проверьте состояние перед повторной попыткой.';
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
      if (uncertain) check.focus();
    }
  });

  check.addEventListener('click', async () => {
    if (!active || !uncertain || waiting) return;
    waiting = true;
    cancel.disabled = true;
    update();
    error.textContent = 'Проверяем состояние…';
    try {
      const result = await reconcile(active.task.id, uncertain);
      if (result === 'saved') {
        uncertain = null;
        dialog.close();
      } else if (result === 'unchanged') {
        uncertain = null;
        error.textContent = 'Сервер ещё хранит прежний текст. Можно сохранить вручную.';
      } else if (result === 'stale') {
        uncertain = null;
        stale = true;
        error.textContent = 'Карточка изменилась в другой вкладке. Текст остался в форме. Скопируйте его и откройте карточку заново.';
      } else {
        error.textContent = 'Не удалось проверить состояние. Текст остался в форме.';
      }
    } finally {
      waiting = false;
      cancel.disabled = false;
      update();
      if (dialog.open) (uncertain ? check : stale ? title : submit).focus();
    }
  });

  return (task, trigger) => {
    if (dialog.open || waiting) return;
    title.value = task.title;
    description.value = task.description;
    active = {task, trigger, originalDescription: description.value};
    stale = false;
    uncertain = null;
    error.textContent = '';
    update();
    dialog.showModal();
    title.focus();
  };
}
