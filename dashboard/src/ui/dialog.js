// The DOM steps behind <Dialog>, apart from React so node --test can drive them with stand-in elements.
// The dialog is the native <dialog> opened with showModal(): the browser makes the rest of the page inert, keeps
// Tab inside, gives it the dialog role and modality, and turns Escape into a "cancel" event.

// Which element to focus on open: one marked data-autofocus, else the browser's own pick (the first focusable).
export const AUTOFOCUS = "[data-autofocus]";
export const LOCK_CLASS = "ui-dialog-open";

// Open the dialog as a modal. Returns the element that had focus before, to give it back on close.
export function openDialog(dialog, doc) {
  const opener = doc.activeElement;
  if (!dialog.open) dialog.showModal();
  dialog.querySelector(AUTOFOCUS)?.focus();
  doc.documentElement.classList.add(LOCK_CLASS);
  return opener;
}

// Close it and put focus back where it was, if that element is still on the page.
export function closeDialog(dialog, opener, doc) {
  if (dialog.open) dialog.close();
  doc.documentElement.classList.remove(LOCK_CLASS);
  if (opener && opener.isConnected && typeof opener.focus === "function") opener.focus();
}

// A click on the dialog element itself, outside its box: the backdrop. (The panel fills the box, so a click
// anywhere inside lands on the panel or its content, never on the dialog element.)
export function isBackdropClick(rect, { clientX, clientY }) {
  return clientX < rect.left || clientX > rect.right || clientY < rect.top || clientY > rect.bottom;
}
