import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import Login from "./Login";
import { ApiError } from "../lib/api";
import { getCurrentIdentity } from "../lib/auth";
import { setLanguage } from "../i18n";
import { fakeDeskApp, leaveDeskApp } from "../test/deskApp";
import { englishLeftovers } from "../test/i18n";

// Sign-in is the front door. Pinned here (CLAUDE.md invariant #13):
//   - a role that needs 2FA never gets an identity from the password
//     step alone — the page moves to the code step and only the
//     TOTP / recovery response finishes the login;
//   - enroll_required sends the person to /login/2fa/enroll;
//   - the 409 store_ambiguous answer shows a store picker and the
//     pick re-submits with that store_id;
//   - someone who works at several stores is asked which one;
//   - server refusals render verbatim.

const api = vi.fn();
const afterMemberLogin = vi.fn();

vi.mock("../lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("../lib/api")>();
  return { ...real, api: (...a: unknown[]) => api(...a) };
});
vi.mock("../api/switchStore", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/switchStore")>();
  return {
    ...real,
    afterMemberLogin: () => afterMemberLogin(),
  };
});

const ok = {
  user_id: 9, username: "ana", full_name: "Ana", role: "admin",
  store_id: 3, permissions: ["transfers.read"], access_token: "jwt",
};

function renderPage(at = "/login") {
  return render(
    <MemoryRouter initialEntries={[at]}>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="/dashboard" element={<p>dashboard page</p>} />
        <Route path="/transfers" element={<p>transfers page</p>} />
        <Route path="/check-cashing" element={<p>cash a check page</p>} />
        <Route path="/login/2fa/enroll" element={<p>enroll page</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

async function signIn(user = " ana ", pw = "secret") {
  await userEvent.type(screen.getByLabelText("Email or phone"), user);
  await userEvent.type(screen.getByPlaceholderText("••••••••"), pw);
  await userEvent.click(screen.getByRole("button", { name: "Sign in →" }));
}

describe("Login", () => {
  beforeEach(() => {
    window.localStorage.clear();
    api.mockReset();
    afterMemberLogin.mockReset().mockResolvedValue("none");
  });

  it("disables Sign in until both fields are filled", async () => {
    renderPage();
    const btn = screen.getByRole("button", { name: "Sign in →" });
    expect(btn).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Email or phone"), "ana");
    expect(btn).toBeDisabled();
    await userEvent.type(screen.getByPlaceholderText("••••••••"), "x");
    expect(btn).toBeEnabled();
  });

  it("posts trimmed creds, stores the identity and lands on the dashboard", async () => {
    api.mockResolvedValue(ok);
    renderPage();
    await signIn();
    expect(await screen.findByText("dashboard page")).toBeInTheDocument();
    expect(api).toHaveBeenCalledWith("/api/v2/auth/login-cross-store", {
      method: "POST", json: { username: "ana", password: "secret" },
    });
    expect(getCurrentIdentity()).toMatchObject({ user_id: 9, role: "admin", store_id: 3 });
  });

  it("says the session ended and returns the person to the page they were on", async () => {
    // api() sends an ended session here (owner, 2026-11-20: every role).
    api.mockResolvedValue(ok);
    renderPage("/login?expired=1&next=%2Ftransfers%3Fpage%3D2");
    expect(screen.getByText("Your session has ended. Sign in again to continue."))
      .toBeInTheDocument();
    await signIn();
    expect(await screen.findByText("transfers page")).toBeInTheDocument();
  });

  it.each(["//evil.example/x", "https://evil.example", "/login?expired=1"])(
    "ignores a return path that is not a page in the app (%s)",
    async (next) => {
      api.mockResolvedValue(ok);
      renderPage(`/login?expired=1&next=${encodeURIComponent(next)}`);
      await signIn();
      expect(await screen.findByText("dashboard page")).toBeInTheDocument();
    },
  );

  it("shows no session notice on a plain visit", () => {
    renderPage();
    expect(screen.queryByText(/session has ended/)).not.toBeInTheDocument();
  });

  it("shows the server's refusal and stays on the form", async () => {
    api.mockRejectedValue(new ApiError(401, "Invalid username or password.", null));
    renderPage();
    await signIn();
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid username or password.");
    expect(getCurrentIdentity()).toBeNull();
  });

  it("says why when the person's store has been disabled", async () => {
    // 403, not 401: the server answers a good password at a store
    // the superadmin disabled with the reason, and the page shows it.
    const msg = "This store has been disabled. Contact support.";
    api.mockRejectedValue(new ApiError(403, msg, { detail: msg }));
    renderPage();
    await signIn();
    expect(await screen.findByRole("alert")).toHaveTextContent(msg);
    expect(getCurrentIdentity()).toBeNull();
  });

  it("asks for the TOTP code without persisting an identity, then finishes on verify", async () => {
    api.mockResolvedValueOnce({
      ...ok, role: "superadmin", requires_totp: true,
      pending_token: "pend", has_recovery_codes: true, access_token: null,
    });
    renderPage();
    await signIn();
    expect(await screen.findByText("Verify your identity")).toBeInTheDocument();
    expect(getCurrentIdentity()).toBeNull();

    api.mockResolvedValueOnce({ ...ok, role: "superadmin" });
    await userEvent.type(screen.getByLabelText("Verification code"), "123456");
    await userEvent.click(screen.getByRole("button", { name: "Verify →" }));
    expect(await screen.findByText("dashboard page")).toBeInTheDocument();
    expect(api).toHaveBeenLastCalledWith("/api/v2/auth/login/totp", {
      method: "POST",
      json: { pending_token: "pend", code: "123456", remember_browser: false },
    });
    expect(getCurrentIdentity()?.role).toBe("superadmin");
  });

  it("switches to the recovery endpoint and shows a wrong-code refusal", async () => {
    api.mockResolvedValueOnce({
      ...ok, requires_totp: true, pending_token: "pend", has_recovery_codes: true,
    });
    renderPage();
    await signIn();
    await userEvent.click(await screen.findByRole("button", { name: "Use a recovery code" }));
    api.mockRejectedValueOnce(new ApiError(401, "Invalid code.", null));
    await userEvent.type(screen.getByLabelText("Recovery code"), "ABCD-1234");
    await userEvent.click(screen.getByRole("button", { name: "Verify →" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid code.");
    expect(api).toHaveBeenLastCalledWith("/api/v2/auth/login/recovery", expect.anything());
    expect(getCurrentIdentity()).toBeNull();
  });

  it("sends a not-yet-enrolled 2FA role to the enrollment page", async () => {
    api.mockResolvedValue({
      ...ok, requires_totp: true, pending_token: "pend", enroll_required: true,
    });
    renderPage();
    await signIn();
    expect(await screen.findByText("enroll page")).toBeInTheDocument();
    expect(getCurrentIdentity()).toBeNull();
  });

  it("asks which store when the creds work at several, then signs in to the pick", async () => {
    api.mockRejectedValueOnce(new ApiError(409, "ambiguous", {
      detail: {
        code: "store_ambiguous",
        stores: [
          { store_id: 3, store_name: "North", role: "admin" },
          { store_id: 4, store_name: "", role: "employee" },
        ],
      },
    }));
    renderPage();
    await signIn();
    expect(await screen.findByText("Which store?")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Store #4/ })).toBeInTheDocument();

    api.mockResolvedValueOnce(ok);
    await userEvent.click(screen.getByRole("button", { name: /North/ }));
    expect(await screen.findByText("dashboard page")).toBeInTheDocument();
    expect(api).toHaveBeenLastCalledWith("/api/v2/auth/login", {
      method: "POST", json: { username: "ana", password: "secret", store_id: 3 },
    });
  });

  it("gives a long list of stores a search box, and a short one none", async () => {
    const many = ["North", "South", "East", "West", "Airport", "North Mall", ""];
    const answer = (names: string[]) => new ApiError(409, "ambiguous", {
      detail: {
        code: "store_ambiguous",
        stores: names.map((n, i) => ({ store_id: i + 1, store_name: n, role: "admin" })),
      },
    });
    api.mockRejectedValueOnce(answer(many));
    const first = renderPage();
    await signIn();
    const box = await screen.findByRole("searchbox", { name: "Search stores by name" });
    const list = () => screen.getAllByRole("button", { name: /admin$/ }).map((b) => b.textContent);
    expect(list()).toHaveLength(7);
    await userEvent.type(box, " north ");
    expect(list()).toEqual(["Northadmin", "North Malladmin"]);
    await userEvent.clear(box);
    await userEvent.type(box, "#7");
    expect(list()).toEqual(["Store #7admin"]);
    await userEvent.type(box, "zzz");
    expect(screen.getByRole("status")).toHaveTextContent("No stores match");
    await userEvent.clear(box);
    await userEvent.type(box, "mall");
    api.mockResolvedValueOnce(ok);
    await userEvent.click(screen.getByRole("button", { name: /North Mall/ }));
    expect(await screen.findByText("dashboard page")).toBeInTheDocument();
    expect(api).toHaveBeenLastCalledWith("/api/v2/auth/login", {
      method: "POST", json: { username: "ana", password: "secret", store_id: 6 },
    });
    first.unmount();

    api.mockRejectedValueOnce(answer(many.slice(0, 5)));
    renderPage();
    await signIn();
    expect(await screen.findByText("Which store?")).toBeInTheDocument();
    expect(screen.queryByRole("searchbox")).not.toBeInTheDocument();
  });

  it("asks someone who works at several stores which one, on the dashboard", async () => {
    api.mockResolvedValue(ok);
    afterMemberLogin.mockResolvedValue("pick");
    renderPage("/login?next=/transfers");
    await signIn();
    // The picker opens over the dashboard, not the return path: the
    // store is not chosen yet.
    expect(await screen.findByText("dashboard page")).toBeInTheDocument();
    expect(afterMemberLogin).toHaveBeenCalledTimes(1);
  });
});

// Owner, 2026-12-26: the Windows app has a sign-in of its own, only for
// check cashing, and a store without check cashing does not get in.
describe("signing in to the Check Desk Windows app", () => {
  beforeEach(() => {
    window.localStorage.clear();
    api.mockReset();
    afterMemberLogin.mockReset().mockResolvedValue("none");
    fakeDeskApp();
  });
  afterEach(leaveDeskApp);

  it("looks like check cashing, with nothing of the website", () => {
    renderPage();
    expect(screen.getByRole("heading", { name: "Sign in to cash checks" })).toBeInTheDocument();
    // Beside the form on a wide window (jsdom has none).
    expect(screen.getByText("Cash checks at the counter")).toBeInTheDocument();
    expect(document.querySelector('img[src="/static/check-desk-logo.svg"]')).not.toBeNull();
    expect(screen.queryByRole("link", { name: /Create/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Forgot?" })).toBeInTheDocument();
  });

  it("tells the server it is Check Desk and opens on Cash a check", async () => {
    api.mockResolvedValue(ok);
    renderPage();
    await signIn();
    expect(await screen.findByText("cash a check page")).toBeInTheDocument();
    expect(api).toHaveBeenCalledWith("/api/v2/auth/login-cross-store", {
      method: "POST", json: { username: "ana", password: "secret", app: "check_desk" },
    });
  });

  it("stays on the sign-in with the reason when the store has no check cashing", async () => {
    api.mockRejectedValue(new ApiError(
      403, "Check cashing is not available for this store. Contact DineroBook to add it.", {}));
    renderPage();
    await signIn();
    expect(await screen.findByText(/Check cashing is not available for this store/)).toBeInTheDocument();
    expect(getCurrentIdentity()).toBeNull();
    expect(afterMemberLogin).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Sign in →" })).toBeInTheDocument();
  });

  it("sends the store picked for a shared username, and picks a store over check cashing", async () => {
    api.mockRejectedValueOnce(new ApiError(409, "Pick a store", {
      detail: { code: "store_ambiguous", stores: [
        { store_id: 2, store_name: "South" }, { store_id: 3, store_name: "North" }] },
    })).mockResolvedValueOnce(ok);
    afterMemberLogin.mockResolvedValue("pick");
    renderPage();
    await signIn();
    await userEvent.click(await screen.findByRole("button", { name: /North/ }));
    expect(await screen.findByText("cash a check page")).toBeInTheDocument();
    expect(api).toHaveBeenLastCalledWith("/api/v2/auth/login", {
      method: "POST",
      json: { username: "ana", password: "secret", store_id: 3, app: "check_desk" },
    });
  });

  it("is in Spanish, the refusal too", async () => {
    setLanguage("es");
    api.mockRejectedValue(new ApiError(
      403, "Your login cannot use check cashing. Ask your store's Admin to give you access.", {}));
    renderPage();
    expect(englishLeftovers(document.body, ["desk.", "login."])).toEqual([]);
    await userEvent.type(screen.getByLabelText("Correo o teléfono"), "ana");
    await userEvent.type(screen.getByPlaceholderText("••••••••"), "x");
    await userEvent.click(screen.getByRole("button", { name: "Iniciar sesión →" }));
    await screen.findByRole("alert");
    expect(englishLeftovers(document.body, ["desk.", "login."])).toEqual([]);
  });
});


describe("Login in Spanish", () => {
  beforeEach(() => {
    window.localStorage.clear();
    api.mockReset();
    setLanguage("es");
  });

  it("shows the sign-in form in Spanish with no English left", () => {
    renderPage();
    expect(screen.getByRole("heading", { name: "Iniciar sesión" })).toBeInTheDocument();
    expect(screen.getByLabelText("Correo o teléfono")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Iniciar sesión →" })).toBeDisabled();
    expect(englishLeftovers(document.body, ["login.", "common."])).toEqual([]);
  });

  it("shows a wrong password in Spanish", async () => {
    api.mockRejectedValue(new ApiError(401, "Invalid username or password", {}));
    renderPage();
    await userEvent.type(screen.getByLabelText("Correo o teléfono"), "ana");
    await userEvent.type(screen.getByPlaceholderText("••••••••"), "nope");
    await userEvent.click(screen.getByRole("button", { name: "Iniciar sesión →" }));
    expect(await screen.findByText("Usuario o contraseña incorrectos")).toBeInTheDocument();
    expect(getCurrentIdentity()).toBeNull();
  });

  it("shows a server sentence it does not know as the server sent it", async () => {
    api.mockRejectedValue(new ApiError(403, "A brand-new refusal", {}));
    renderPage();
    await userEvent.type(screen.getByLabelText("Correo o teléfono"), "ana");
    await userEvent.type(screen.getByPlaceholderText("••••••••"), "x");
    await userEvent.click(screen.getByRole("button", { name: "Iniciar sesión →" }));
    expect(await screen.findByText("A brand-new refusal")).toBeInTheDocument();
  });

  it("walks the two-factor step in Spanish", async () => {
    api.mockResolvedValueOnce({
      requires_totp: true, pending_token: "p", has_recovery_codes: true,
    });
    renderPage();
    await userEvent.type(screen.getByLabelText("Correo o teléfono"), "root");
    await userEvent.type(screen.getByPlaceholderText("••••••••"), "x");
    await userEvent.click(screen.getByRole("button", { name: "Iniciar sesión →" }));
    expect(await screen.findByText("Verifique su identidad")).toBeInTheDocument();
    expect(getCurrentIdentity()).toBeNull();
    expect(englishLeftovers(document.body, ["login.", "common."])).toEqual([]);
    await userEvent.click(screen.getByRole("button", { name: "Usar un código de recuperación" }));
    expect(screen.getByLabelText("Código de recuperación")).toBeInTheDocument();
  });

  it("asks which store in Spanish", async () => {
    api.mockRejectedValueOnce(new ApiError(409, "pick", {
      detail: {
        code: "store_ambiguous", message: "pick",
        stores: [{ store_id: 1, store_name: "", role: "admin" }],
      },
    }));
    renderPage();
    await userEvent.type(screen.getByLabelText("Correo o teléfono"), "ana");
    await userEvent.type(screen.getByPlaceholderText("••••••••"), "x");
    await userEvent.click(screen.getByRole("button", { name: "Iniciar sesión →" }));
    expect(await screen.findByText("¿Qué tienda?")).toBeInTheDocument();
    expect(screen.getByText("Tienda #1")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Atrás" })).toBeInTheDocument();
  });

  it("switches language from the EN | ES buttons on the page", async () => {
    setLanguage("en");
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "Español" }));
    expect(screen.getByRole("heading", { name: "Iniciar sesión" })).toBeInTheDocument();
    expect(window.localStorage.getItem("dinerobook.language")).toBe("es");
    await userEvent.click(screen.getByRole("button", { name: "English" }));
    expect(screen.getByRole("heading", { name: "Sign in" })).toBeInTheDocument();
  });
});
