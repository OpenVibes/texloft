// Auth screens: Sign in, Create owner account (first run), Join by invite, Reset password.

import { get, post } from "../api.js";
import { state } from "../state.js";
import { h, fill, btn, input, field, toast, fail } from "../ui.js";

export function renderAuth(mount, { mode, token, onAuthed, navigate }) {
  const minLen = state.authState?.password_min || 10;
  const needsOwner = !!state.authState?.needs_owner;
  const openReg = state.authState?.registration === "open";
  let effectiveMode = mode || (needsOwner ? "register-owner" : "login");

  const card = h("div.auth-card");
  fill(mount, h("div.auth-wrap", card));

  const brand = h("div.auth-brand",
    h("img", { src: "./icon.svg", alt: "" }),
    h("div",
      h("div.name", "Texloft"),
      h("div.tagline", "Every draft finds its shelf.")));

  async function draw() {
    if (effectiveMode === "join" && token) {
      fill(card, brand, h("p.mut", "Checking invite…"));
      try {
        const inv = await get(`/auth/invite/${encodeURIComponent(token)}`);
        drawRegister({ inviteToken: token, inviteInfo: inv });
      } catch (e) {
        fill(card, brand,
          h("h2", "Invite unavailable"),
          h("p.err-text", e.message),
          btn("Go to sign in", () => { effectiveMode = "login"; navigate("/login"); draw(); }, "primary"));
      }
      return;
    }

    if (effectiveMode === "reset" && token) {
      drawReset(token);
      return;
    }

    if (effectiveMode === "register-owner" || (effectiveMode === "register" && (needsOwner || openReg))) {
      drawRegister({ isOwner: needsOwner });
      return;
    }

    drawLogin();
  }

  function drawLogin() {
    const emailIn = input({ type: "email", placeholder: "you@example.com", autocomplete: "email", autofocus: true });
    const passIn = input({ type: "password", placeholder: "Password", autocomplete: "current-password" });
    const errEl = h("div.err-text", { style: { fontSize: "13px" }, hidden: true });
    const submitBtn = btn("Sign in", null, "primary", null, { type: "submit" });

    const form = h("form.stack-v", {
      onsubmit: async (e) => {
        e.preventDefault();
        errEl.hidden = true;
        submitBtn.disabled = true;
        try {
          const r = await post("/auth/login", { email: emailIn.value.trim(), password: passIn.value, device: "Web browser" });
          onAuthed(r.user);
        } catch (err) {
          errEl.textContent = err.message;
          errEl.hidden = false;
        } finally {
          submitBtn.disabled = false;
        }
      },
    },
      field("Email", emailIn),
      field("Password", passIn),
      errEl,
      submitBtn);

    fill(card, brand,
      h("h2", "Sign in"),
      form,
      openReg ? h("div.mut", { style: { fontSize: "13px" } },
        "No account yet? ",
        h("a", { href: "#/register", onclick: (e) => { e.preventDefault(); effectiveMode = "register"; draw(); } }, "Create one")) : null);
  }

  function drawRegister({ isOwner = false, inviteToken = null, inviteInfo = null } = {}) {
    const emailIn = input({
      type: "email",
      value: inviteInfo?.email || "",
      disabled: !!inviteInfo?.email,
      placeholder: "you@example.com",
      autocomplete: "email",
      autofocus: !inviteInfo?.email,
    });
    const nameIn = input({ placeholder: "Your name", autocomplete: "name", autofocus: !!inviteInfo?.email });
    const passIn = input({ type: "password", placeholder: `At least ${minLen} characters`, autocomplete: "new-password" });
    const errEl = h("div.err-text", { style: { fontSize: "13px" }, hidden: true });
    const submitBtn = btn(isOwner ? "Create owner account" : "Create account", null, "primary", null, { type: "submit" });

    const form = h("form.stack-v", {
      onsubmit: async (e) => {
        e.preventDefault();
        errEl.hidden = true;
        if (passIn.value.length < minLen) {
          errEl.textContent = `Password must be at least ${minLen} characters.`;
          errEl.hidden = false;
          return;
        }
        submitBtn.disabled = true;
        try {
          const body = { email: emailIn.value.trim(), name: nameIn.value.trim(), password: passIn.value };
          if (inviteToken) body.invite = inviteToken;
          const r = await post("/auth/register", body);
          toast(isOwner ? "Owner account created." : "Welcome to Texloft.");
          onAuthed(r.user);
        } catch (err) {
          errEl.textContent = err.message;
          errEl.hidden = false;
        } finally {
          submitBtn.disabled = false;
        }
      },
    },
      field("Email", emailIn),
      field("Display name", nameIn),
      field("Password", passIn, `At least ${minLen} characters.`),
      errEl,
      submitBtn);

    const heading = isOwner ? "Create the owner account"
      : inviteInfo ? `Join Texloft (${inviteInfo.role})`
      : "Create account";
    const sub = isOwner
      ? "First run: this account owns the server and can invite others."
      : inviteInfo
        ? `Invited by ${inviteInfo.invited_by || "an admin"}.`
        : null;

    fill(card, brand,
      h("div", h("h2", heading), sub ? h("p.mut.mt-sm", { style: { fontSize: "13px" } }, sub) : null),
      form,
      !isOwner ? h("div.mut", { style: { fontSize: "13px" } },
        "Already have an account? ",
        h("a", { href: "#/login", onclick: (e) => { e.preventDefault(); effectiveMode = "login"; navigate("/login"); draw(); } }, "Sign in")) : null);
  }

  function drawReset(resetToken) {
    const passIn = input({ type: "password", placeholder: `At least ${minLen} characters`, autocomplete: "new-password", autofocus: true });
    const errEl = h("div.err-text", { style: { fontSize: "13px" }, hidden: true });
    const submitBtn = btn("Set new password", null, "primary", null, { type: "submit" });

    const form = h("form.stack-v", {
      onsubmit: async (e) => {
        e.preventDefault();
        errEl.hidden = true;
        if (passIn.value.length < minLen) {
          errEl.textContent = `Password must be at least ${minLen} characters.`;
          errEl.hidden = false;
          return;
        }
        submitBtn.disabled = true;
        try {
          const r = await post("/auth/reset", { token: resetToken, password: passIn.value });
          toast("Password updated.");
          onAuthed(r.user);
        } catch (err) {
          errEl.textContent = err.message;
          errEl.hidden = false;
        } finally {
          submitBtn.disabled = false;
        }
      },
    },
      field("New password", passIn, `At least ${minLen} characters.`),
      errEl,
      submitBtn);

    fill(card, brand,
      h("h2", "Reset your password"),
      form);
  }

  draw();
}
