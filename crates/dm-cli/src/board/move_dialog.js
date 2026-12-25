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
  let listedDestination = null;
  let saving = false;
  let focusMoved = false;

  const cardNext = (items, id) => items[items.findIndex(item => item.id === id) + 1]?.id || '';

  function updateSubmit() {
    submit.disabled = saving || (destination.value === session.task.status && before.value === session.initialBefore);
  }

  function listPositions() {
    listedDestination = destination.value;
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

  function syncDestination() {
    // Some browsers dispatch input on a keyboard choice and commit change
    // only on blur. Rebuild immediately, but do not replace options twice.
    if (!session || listedDestination === destination.value) return;
    note.textContent = '';
    listPositions();
  }
  function syncPosition() {
    if (!session) return;
    note.textContent = '';
    updateSubmit();
  }
  for (const event of ['input', 'change']) {
    destination.addEventListener(event, syncDestination);
    before.addEventListener(event, syncPosition);
  }
  cancel.addEventListener('click', () => { if (!saving) dialog.close(); });
  dialog.addEventListener('cancel', event => { if (saving) event.preventDefault(); });
  dialog.addEventListener('close', () => {
    // close is queued. A quick keyboard reopen already has a new session.
    if (dialog.open || !session) return;
    const {task, trigger} = session;
    session = null;
    const restored = [...document.querySelectorAll('.card')].find(card => card.dataset.id === task.id);
    if (focusMoved) {
      (restored || document.getElementById('nt')).focus();
    } else {
      const replacement = restored?.querySelector('[aria-label="Переместить в выбранную позицию"]');
      (trigger.isConnected ? trigger : replacement || document.getElementById('nt')).focus();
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
    let refreshed = false;
    const onConflict = () => {
      const current = getTasks().find(task => task.id === item);
      if (!current) {
        dialog.close();
        return;
      }
      session.task = current;
      session.initialBefore = cardNext(getTasks().filter(task => task.status === current.status), item);
      subject.textContent = current.title;
      listPositions();
      refreshed = true;
    };
    try {
      // Preserve the choice on ordinary save errors. Rebuild stale positions only after a 409 and a read.
      if (await move(item, where, anchor, onConflict)) {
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
        if (dialog.open) (refreshed ? before : submit).focus();
      }
    }
  });

  return launch;
}
