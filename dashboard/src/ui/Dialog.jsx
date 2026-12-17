import { useEffect, useId, useRef } from "react";
import { closeDialog, handleBackdropClick, handleCancel, handleNativeClose, openDialog } from "./dialog.js";

// A modal dialog: a centred panel on desktop, a bottom sheet with full-width buttons (the main one on top) on a
// phone. open is the caller's state; onClose asks the caller to close it (Escape, a backdrop click), so the state
// and the screen never disagree.
//
// title names the dialog (aria-labelledby); description, when given, is read with it (aria-describedby).
// actions: the buttons, least important first (Cancel, then the main action): right-aligned on desktop, so the
// main action ends the row, and stacked in reverse on a phone, so it is on top.
// dismissible={false}: Escape and the backdrop do nothing; only the dialog's own buttons close it (for a step that
// must be answered). alert: role="alertdialog", for a confirmation that interrupts (removing, overriding).
// Focus moves into the dialog on open (to an element marked data-autofocus, else the first focusable one) and
// back to whatever had it on close.
export function Dialog({
  open, onClose, title, description, actions, dismissible = true, alert = false, className, children, ...props
}) {
  const ref = useRef(null);
  const opener = useRef(null);
  const wanted = useRef(open);
  const pressedBackdrop = useRef(false);
  const titleId = useId();
  const descId = useId();
  wanted.current = open;

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open) opener.current = openDialog(dialog, document);
    else closeDialog(dialog, opener.current, document);
  }, [open]);

  // unmounted while open: still give focus back and unlock the page (the ref is gone by cleanup time, so keep
  // the element from mount)
  useEffect(() => {
    const dialog = ref.current;
    return () => {
      if (dialog) closeDialog(dialog, opener.current, document);
    };
  }, []);

  const onCancel = (event) => handleCancel(event, { dismissible, onClose });
  const onNativeClose = () => {
    if (!ref.current) return;
    handleNativeClose(ref.current, { wanted: wanted.current, dismissible, onClose, opener: opener.current, doc: document });
  };
  const onPointerDown = (event) => {
    pressedBackdrop.current = event.target === ref.current;
  };
  const onClick = (event) => {
    const pressedOnBackdrop = pressedBackdrop.current;
    pressedBackdrop.current = false;
    if (ref.current) handleBackdropClick(ref.current, event, { pressedOnBackdrop, dismissible, onClose });
  };

  return (
    <dialog ref={ref} className={["ui-dialog", className].filter(Boolean).join(" ")}
      role={alert ? "alertdialog" : undefined} aria-modal="true" aria-labelledby={titleId}
      aria-describedby={description ? descId : undefined} onCancel={onCancel} onClose={onNativeClose}
      onPointerDown={onPointerDown} onClick={onClick} {...props}>
      <div className="ui-dialog__panel">
        <span className="ui-dialog__grip" aria-hidden="true" />
        <h2 id={titleId} className="ui-dialog__title">{title}</h2>
        {description && <p id={descId} className="ui-dialog__desc">{description}</p>}
        {children && <div className="ui-dialog__body">{children}</div>}
        {actions && <div className="ui-dialog__actions">{actions}</div>}
      </div>
    </dialog>
  );
}
