"use strict";
(function () {
  function showFieldError(form, field, message) {
    $$(".field-error", form).forEach((e) => e.remove());
    const input = form[field];
    if (input) { input.classList.add("invalid"); input.insertAdjacentHTML("afterend", `<span class="field-error">${esc(message)}</span>`); input.focus(); } else toast(message, "error");
  }
  $("#password-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const f = ev.currentTarget;
    $$(".invalid", f).forEach((i) => i.classList.remove("invalid")); $$(".field-error", f).forEach((e) => e.remove());
    try {
      const r = await withBusy($("button[type=submit]", f), () => api("/api/profile/password", { method: "POST", json: { current_password: f.current_password.value, new_password: f.new_password.value, confirm_password: f.confirm_password.value } }));
      toast(r.message, "success"); f.reset();
    } catch (e) { showFieldError(f, e.field, e.message); }
  });
  $("#delete-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const f = ev.currentTarget;
    if (!(await confirmDialog("Delete your account and all of its data? This cannot be undone.", "Delete account"))) return;
    try {
      const r = await withBusy($("button[type=submit]", f), () => api("/api/profile/delete", { method: "POST", json: { password: f.password.value } }));
      window.location.href = r.redirect || "/login";
    } catch (e) { showFieldError(f, e.field, e.message); }
  });
})();
