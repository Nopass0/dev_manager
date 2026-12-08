'use strict';

// The dialog asks the same board action to move a card; it owns no storage.
function bindMoveDialog({getTasks, move, report}) {
  const dialog = document.getElementById('move-dialog');
  const form = dialog.querySelector('form');
  const subject = document.getElementById('move-subject');
  const destination = document.getElementById('move-column');
  const before = document.getElementById('move-before');
  const submit = document.getElementById('move-submit');
  const cancel = document.getElementById('move-cancel');
  const note = document.getElementById('move-error');
  let session = null;
  let saving = false;
  let focusMoved = false;

  const cardNext = (items, id) => items[items.findIndex(item => item.id === id) + 1]?.id || '';

  function updateSubmit() {
    submit.disabled = saving || (destination.value === session.task.status && before.value === session.initialBefore);
  }

  function listPositions() {
    before.replaceChildren(new Option('В конец колонки', ''));
    for (const task of getTasks()) {
      if (task.id !== session.task.id && task.status === destination.value) {
        before.append(new Option('Перед: ' + task.title, task.id));
      }
    }
    before.value = destination.value === session.task.status ? session.initialBefore : '';
    updateSubmit();
  }

  function launch(task, trigger) {
    if (dialog.open || saving) return;
    const items = getTasks().filter(item => item.status === task.status);
    session = {task, trigger, initialBefore: cardNext(items, task.id)};
    focusMoved = false;
    subject.textContent = task.title;
    note.textContent = '';
    destination.value = task.status;
    listPositions();
    dialog.showModal();
    destination.focus();
  }

  destination.addEventListener('change', () => {
    note.textContent = '';
    listPositions();
  });
  before.addEventListener('change', () => {
    note.textContent = '';
    updateSubmit();
  });
  cancel.addEventListener('click', () => { if (!saving) dialog.close(); });
  dialog.addEventListener('cancel', event => { if (saving) event.preventDefault(); });
  dialog.addEventListener('close', () => {
    const {task, trigger} = session;
    session = null;
    if (focusMoved) {
      const restored = [...document.querySelectorAll('.card')].find(card => card.dataset.id === task.id);
      (restored || (trigger.isConnected ? trigger : document.getElementById('nt'))).focus();
    } else if (trigger.isConnected) {
      trigger.focus();
    }
  });

  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (submit.disabled || !session) return;
    saving = true;
    const item = session.task.id;
    const where = destination.value;
    const anchor = before.value;
    destination.disabled = before.disabled = cancel.disabled = true;
    updateSubmit();
    note.textContent = 'Сохраняем…';
    try {
      // Leave the dialog open on failure to preserve the choice and announce the error.
      if (await move(item, where, anchor)) {
        focusMoved = true;
        dialog.close();
      } else {
        note.textContent = report() || 'Попробуйте ещё раз после обновления доски.';
      }
    } finally {
      saving = false;
      destination.disabled = before.disabled = cancel.disabled = false;
      if (session) {
        updateSubmit();
        if (dialog.open) submit.focus();
      }
    }
  });

  return launch;
}
