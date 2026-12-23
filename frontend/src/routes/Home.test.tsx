import { screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setLanguage } from "../i18n";
import { mockFetch } from "../test/fetchMock";
import { englishLeftovers } from "../test/i18n";
import { renderRoute, signInAs } from "../test/renderRoute";
import Home from "./Home";

// The site root opens on sign-in: a signed-out visitor sees the form
// first, the store picture beside it, then three pictures and the
// price; a signed-in one goes straight to the dashboard.

const below = vi.hoisted(() => ({ breaks: false }));
vi.mock("../components/HomeSections", async (importOriginal) => {
  const { default: Real } = await importOriginal<typeof import("../components/HomeSections")>();
  return {
    default: () => {
      if (below.breaks) throw new Error("broke");
      return <Real />;
    },
  };
});

const plans = [
  { key: "basic", label: "Basic", monthly_cents: 4900, yearly_cents: 49000, months_free: 2 },
  { key: "pro", label: "Pro", monthly_cents: 9950, yearly_cents: 99500, months_free: 2 },
];

const after = (a: Element, b: Element) =>
  Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);

describe("Home (site root)", () => {
  beforeEach(() => {
    window.localStorage.clear();
    below.breaks = false;
    mockFetch({ "GET /api/v2/billing/pricing": { body: { plans } } });
  });
  afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

  it("puts the sign-in form first, then the store, then the pictures", () => {
    renderRoute(<Home />);
    expect(screen.getByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    const form = screen.getByLabelText("Email or phone");
    const store = screen.getByRole("region", { name: "What DineroBook covers" });
    const pictures = screen.getByRole("region", { name: "How it works" });
    expect(after(form, store)).toBe(true);
    expect(after(store, pictures)).toBe(true);
    expect(within(pictures).getAllByRole("figure")).toHaveLength(3);
    expect(screen.queryByText(/Navigated to/)).not.toBeInTheDocument();
  });

  it("shows the server's prices, the trial and the way to the details", async () => {
    renderRoute(<Home />);
    expect(await screen.findByText("$49")).toBeInTheDocument();
    expect(screen.getByText("$99.50")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Start free trial" })).toHaveAttribute("href", "/signup");
    expect(screen.getByRole("link", { name: "See everything it does" }))
      .toHaveAttribute("href", "/features");
  });

  it("leaves the prices out when they can't load, never a made-up one", async () => {
    const calls = mockFetch({
      "GET /api/v2/billing/pricing": { status: 500, body: { detail: "down" } },
    });
    renderRoute(<Home />);
    await vi.waitFor(() => expect(calls.length).toBeGreaterThan(0));
    expect(screen.queryByText("Basic, per month")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Start free trial" })).toBeInTheDocument();
  });

  it("is fully in Spanish", async () => {
    setLanguage("es");
    renderRoute(<Home />);
    await screen.findByText("Basic, por mes");
    expect(englishLeftovers(document.body, ["site.", "login."])).toEqual([]);
  });

  it("keeps the sign-in form when the part under it breaks", () => {
    below.breaks = true;
    vi.spyOn(console, "error").mockImplementation(() => {});
    renderRoute(<Home />);
    expect(screen.getByLabelText("Email or phone")).toBeEnabled();
    expect(screen.queryByText("One price per store")).not.toBeInTheDocument();
  });

  it("sends a signed-in visitor straight to the dashboard", () => {
    signInAs();
    renderRoute(<Home />);
    expect(screen.getByText("Navigated to /dashboard")).toBeInTheDocument();
    expect(screen.queryByLabelText("Email or phone")).not.toBeInTheDocument();
  });
});
