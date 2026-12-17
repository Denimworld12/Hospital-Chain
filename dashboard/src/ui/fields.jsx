import { useId } from "react";

// Form fields: a visible label for every control, an optional hint, and an error that says what to fix.
// The hint and error are tied to the control (aria-describedby), an error also marks it invalid (aria-invalid),
// and a required field says "required" in words, not only with a mark.

const cx = (...names) => names.filter(Boolean).join(" ");
const describedBy = (...ids) => ids.filter(Boolean).join(" ") || undefined;

function Required() {
  return <span className="ui-field__required"> (required)</span>;
}

function FieldError({ id, children }) {
  return (
    <p id={id} className="ui-field__error">
      <span className="ui-field__error-mark" aria-hidden="true">!</span>
      {children}
    </p>
  );
}

// The shared frame of a one-control field; control(props) renders the control with the ids and states wired in.
function Field({ id, label, hint, error, required, disabled, className, control }) {
  const auto = useId();
  const controlId = id || `${auto}-control`;
  const hintId = hint ? `${controlId}-hint` : undefined;
  const errorId = error ? `${controlId}-error` : undefined;
  return (
    <div className={cx("ui-field", error && "ui-field--error", disabled && "ui-field--disabled", className)}>
      <label className="ui-field__label" htmlFor={controlId}>{label}{required && <Required />}</label>
      {hint && <p id={hintId} className="ui-field__hint">{hint}</p>}
      {control({
        id: controlId,
        required: required || undefined,
        disabled: disabled || undefined,
        "aria-invalid": error ? true : undefined,
        "aria-describedby": describedBy(hintId, errorId),
      })}
      {error && <FieldError id={errorId}>{error}</FieldError>}
    </div>
  );
}

// A one-line text input. mono: for codes and keys (monospace, spaced).
export function TextField({ id, label, hint, error, required, disabled, mono = false, className, type = "text", ...props }) {
  return (
    <Field id={id} label={label} hint={hint} error={error} required={required} disabled={disabled} className={className}
      control={(wired) => (
        <input type={type} className={cx("ui-input", mono && "ui-input--mono")} {...wired} {...props} />
      )} />
  );
}

// A drop-down. children are its <option>s.
export function SelectField({ id, label, hint, error, required, disabled, className, children, ...props }) {
  return (
    <Field id={id} label={label} hint={hint} error={error} required={required} disabled={disabled} className={className}
      control={(wired) => (
        <select className="ui-input ui-input--select" {...wired} {...props}>{children}</select>
      )} />
  );
}

// A single checkbox with its words beside it (the whole line is clickable), and an optional hint under them.
export function Checkbox({ id, label, hint, error, disabled, className, ...props }) {
  const auto = useId();
  const controlId = id || `${auto}-check`;
  const hintId = hint ? `${controlId}-hint` : undefined;
  const errorId = error ? `${controlId}-error` : undefined;
  return (
    <div className={cx("ui-check", error && "ui-field--error", disabled && "ui-field--disabled", className)}>
      <input type="checkbox" id={controlId} className="ui-check__box" disabled={disabled || undefined}
        aria-invalid={error ? true : undefined} aria-describedby={describedBy(hintId, errorId)} {...props} />
      <div className="ui-check__text">
        <label htmlFor={controlId} className="ui-check__label">{label}</label>
        {hint && <p id={hintId} className="ui-field__hint">{hint}</p>}
        {error && <FieldError id={errorId}>{error}</FieldError>}
      </div>
    </div>
  );
}

// One choice out of a few, as cards: a fieldset with its legend, native radios inside (arrow keys move between
// them). options: [{ value, label, description?, disabled? }]; value and onChange(value) are the caller's state.
export function ChoiceGroup({ legend, name, options, value, onChange, hint, error, required, className }) {
  const auto = useId();
  const group = name || auto;
  const hintId = hint ? `${group}-hint` : undefined;
  const errorId = error ? `${group}-error` : undefined;
  return (
    <fieldset className={cx("ui-choices", error && "ui-field--error", className)}
      aria-describedby={describedBy(hintId, errorId)} aria-invalid={error ? true : undefined}
      aria-required={required || undefined}>
      <legend className="ui-field__label">{legend}{required && <Required />}</legend>
      {hint && <p id={hintId} className="ui-field__hint">{hint}</p>}
      <div className="ui-choices__list">
        {options.map((o) => {
          const optionId = `${group}-${o.value}`;
          const descId = o.description ? `${optionId}-desc` : undefined;
          return (
            <label key={o.value} htmlFor={optionId}
              className={cx("ui-choice", value === o.value && "ui-choice--selected", o.disabled && "ui-choice--disabled")}>
              <input type="radio" id={optionId} name={group} value={o.value} className="ui-choice__radio"
                checked={value === o.value} disabled={o.disabled || undefined} aria-describedby={descId}
                onChange={() => onChange?.(o.value)} />
              <span className="ui-choice__text">
                <span className="ui-choice__label">{o.label}</span>
                {o.description && <span id={descId} className="ui-choice__desc">{o.description}</span>}
              </span>
            </label>
          );
        })}
      </div>
      {error && <FieldError id={errorId}>{error}</FieldError>}
    </fieldset>
  );
}
