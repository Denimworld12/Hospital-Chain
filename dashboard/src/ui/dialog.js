// The DOM steps and event handling behind <Dialog>, apart from React so node --test can drive every path with
// stand-in elements. The dialog is the native <dialog> opened with showModal(): the browser makes the rest of the
// page inert (Tab stays inside), gives it the dialog role and modality, and turns Escape into a "cancel" event.

// Which element to focus on open: one marked data-autofocus, else the browser's own pick (the first focusable).
export const AUTOFOCUS = "[data-autofocus]";
// Set on <html> while any dialog is open, to stop the page behind from scrolling.
export const LOCK_CLASS = "ui-dialog-open";

// The page lock counts open dialogs, so closing one stacked on another leaves the page locked for the other.
function lockPage(doc, delta) {
  const root = doc.documentElement;
  const count = Math.max(0, Number(root.dataset.uiDialogs || 0) + delta);
  if (count > 0) {
    root.dataset.uiDialogs = String(count);
    root.classList.add(LOCK_CLASS);
  } else {
    delete root.dataset.uiDialogs;
    root.classList.remove(LOCK_CLASS);
  }
}

// Open the dialog as a modal and lock the page. Returns the element that had focus before, to give it back.
export function openDialog(dialog, doc) {
  const opener = doc.activeElement;
  if (!dialog.open) dialog.showModal();
  dialog.querySelector(AUTOFOCUS)?.focus();
  if (!dialog.dataset.uiLocked) {
    dialog.dataset.uiLocked = "1";
    lockPage(doc, 1);
  }
  return opener;
}

// Close it (if the browser has not already), release its page lock and put focus back where it was. Safe to call
// on every close path, more than once, and on a dialog that never opened: only the first call after an open
// unlocks and moves focus.
export function closeDialog(dialog, opener, doc) {
  if (dialog.open) dialog.close();
  if (!dialog.dataset.uiLocked) return;
  delete dialog.dataset.uiLocked;
  lockPage(doc, -1);
  if (opener && opener.isConnected && typeof opener.focus === "function") opener.focus();
}

// Escape ("cancel"): never let the browser close it behind the caller's back; ask the caller, if it may close.
export function handleCancel(event, { dismissible, onClose }) {
  event.preventDefault();
  if (dismissible) onClose?.();
}

// The dialog's "close" event: the browser closed it (a repeated Escape, a <form method="dialog">, dialog.close()).
// wanted: the caller's open state. A close the caller asked for (wanted false) was already handled; a stale event
// that arrives after the dialog reopened (React StrictMode's mount, unmount, mount) is ignored. Otherwise a
// dismissible dialog is cleaned up and the caller told; one that must be answered opens again.
export function handleNativeClose(dialog, { wanted, dismissible, onClose, opener, doc }) {
  if (!wanted || dialog.open) return;
  if (dismissible) {
    closeDialog(dialog, opener, doc);
    onClose?.();
  } else {
    dialog.showModal();
  }
}

// A click on the dialog element itself, outside its box: the backdrop. (The panel fills the box, so a click
// anywhere inside lands on the panel or its content, never on the dialog element.)
export function isBackdropClick(rect, { clientX, clientY }) {
  return clientX < rect.left || clientX > rect.right || clientY < rect.top || clientY > rect.bottom;
}

// A click that both started and ended on the backdrop closes a dismissible dialog. (A press that started inside,
// selecting text say, and ended on the backdrop does not.) Returns whether it asked to close.
export function handleBackdropClick(dialog, event, { pressedOnBackdrop, dismissible, onClose }) {
  const backdrop = pressedOnBackdrop && event.target === dialog
    && isBackdropClick(dialog.getBoundingClientRect(), event);
  if (!backdrop || !dismissible) return false;
  onClose?.();
  return true;
}
