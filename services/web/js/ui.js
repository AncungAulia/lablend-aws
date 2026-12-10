// Shared UI pieces: page states, toasts, confirmation dialog, busy buttons.

/** Build an element: h("p", {class: "x"}, "text", child). */
export function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === false || v == null) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...children.flat().filter((c) => c != null && c !== false));
  return el;
}

// ---------- section states ----------

export function showSkeleton(region, rows = 4) {
  region.setAttribute("aria-busy", "true");
  region.replaceChildren(
    h("ul", { class: "rows", "aria-hidden": "true" },
      Array.from({ length: rows }, () =>
        h("li", { class: "row skeleton-row" },
          h("span", { class: "skeleton skeleton-title" }),
          h("span", { class: "skeleton skeleton-meta" }),
        ))),
    h("span", { class: "visually-hidden" }, "Memuat data…"),
  );
}

/**
 * kind: "empty" | "error" | "offline"
 * action: {label, onclick} (optional)
 */
export function showState(region, { kind, title, body, action }) {
  region.removeAttribute("aria-busy");
  region.replaceChildren(
    h("div", { class: `state state-${kind}`, role: kind === "empty" ? null : "alert" },
      h("p", { class: "state-title" }, title),
      body ? h("p", { class: "state-body" }, body) : null,
      action ? h("button", { class: "btn btn-secondary", type: "button", onclick: action.onclick }, action.label) : null,
    ),
  );
}

export function showError(region, err, retry) {
  const offline = err.kind === "offline";
  showState(region, {
    kind: offline ? "offline" : "error",
    title: offline ? "Perangkat sedang offline" : "Data belum bisa dimuat",
    body: err.message,
    action: { label: "Coba lagi", onclick: retry },
  });
}

export function showContent(region, node) {
  region.removeAttribute("aria-busy");
  region.replaceChildren(node);
}

// ---------- buttons ----------

export function setBusy(button, busy, busyLabel) {
  const label = button.querySelector(".btn-label");
  if (busy) {
    button.dataset.idleLabel = label.textContent;
    label.textContent = busyLabel;
    button.disabled = true;
    button.classList.add("is-busy");
  } else {
    label.textContent = button.dataset.idleLabel ?? label.textContent;
    button.disabled = false;
    button.classList.remove("is-busy");
  }
}

// ---------- toasts ----------

const toastRoot = () => document.getElementById("toasts");

/** tone: "success" | "error". action: {label, onclick} */
export function toast(message, { tone = "success", action } = {}) {
  const el = h("div", { class: `toast toast-${tone}` },
    h("p", { class: "toast-text" }, message),
    action
      ? h("button", {
          class: "toast-action", type: "button",
          onclick: () => { el.remove(); action.onclick(); },
        }, action.label)
      : null,
  );
  toastRoot().append(el);
  setTimeout(() => el.remove(), tone === "error" ? 8000 : 4000);
}

// ---------- confirmation ----------

/**
 * Ask before a risky action. `run` executes while the dialog stays open with
 * cancel disabled; the dialog closes only after it finishes.
 * Resolves true if the action ran successfully.
 */
export function confirmAction({ title, body, confirmLabel, busyLabel, run }) {
  const dialog = document.getElementById("confirm-dialog");
  const ok = document.getElementById("confirm-ok");
  const cancel = document.getElementById("confirm-cancel");
  document.getElementById("confirm-title").textContent = title;
  document.getElementById("confirm-body").textContent = body;
  ok.querySelector(".btn-label").textContent = confirmLabel;

  return new Promise((resolve) => {
    const close = (result) => {
      ok.onclick = cancel.onclick = dialog.oncancel = null;
      dialog.close();
      resolve(result);
    };
    cancel.onclick = () => close(false);
    dialog.oncancel = (e) => {
      if (ok.disabled) e.preventDefault(); // keep open while running
      else close(false);
    };
    ok.onclick = async () => {
      setBusy(ok, true, busyLabel);
      cancel.disabled = true;
      try {
        await run();
        close(true);
      } catch (err) {
        close(false);
        toast(err.message, { tone: "error" });
      } finally {
        setBusy(ok, false);
        cancel.disabled = false;
      }
    };
    dialog.showModal();
    cancel.focus();
  });
}

// ---------- form fields ----------

export function setFieldError(input, message) {
  const err = document.getElementById(`${input.id}-error`);
  if (!err) return;
  err.textContent = message ?? "";
  err.hidden = !message;
  input.toggleAttribute("aria-invalid", Boolean(message));
  if (message) input.setAttribute("aria-describedby", err.id);
  else input.removeAttribute("aria-describedby");
}

/**
 * Validate on leave (blur), then live once a field has been touched.
 * rules: {inputId: (value) => errorMessage | null}
 * Returns validateAll() -> boolean.
 */
export function wireValidation(form, rules) {
  const touched = new Set();
  const check = (input) => {
    const rule = rules[input.id];
    if (!rule) return true;
    const message = rule(input.value.trim());
    setFieldError(input, message);
    return !message;
  };
  for (const id of Object.keys(rules)) {
    const input = form.querySelector(`#${id}`);
    input.addEventListener("blur", () => { touched.add(id); check(input); });
    input.addEventListener("input", () => { if (touched.has(id)) check(input); });
    input.addEventListener("change", () => { if (touched.has(id)) check(input); });
  }
  return () => {
    let firstInvalid = null;
    for (const id of Object.keys(rules)) {
      touched.add(id);
      const input = form.querySelector(`#${id}`);
      if (!check(input) && !firstInvalid) firstInvalid = input;
    }
    firstInvalid?.focus();
    return !firstInvalid;
  };
}

export function clearForm(form) {
  form.reset();
  form.querySelectorAll("[aria-invalid]").forEach((i) => setFieldError(i, null));
}
