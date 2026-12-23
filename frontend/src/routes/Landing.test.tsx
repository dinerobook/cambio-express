import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { setLanguage, t } from "../i18n";
import { PRODUCT_GROUPS } from "../lib/productFeatures";
import { mockFetch } from "../test/fetchMock";
import { englishLeftovers } from "../test/i18n";
import { renderRoute, signInAs } from "../test/renderRoute";
import Landing from "./Landing";

// The product page at /features: the pitch, the example day and the
// whole tour (SiteSections), with prices from the server.

const plans = [
  { key: "basic", label: "Basic", monthly_cents: 4900, yearly_cents: 49000, months_free: 2 },
  { key: "pro", label: "Pro", monthly_cents: 9950, yearly_cents: 110000, months_free: 0 },
];
const pricing = { "GET /api/v2/billing/pricing": { body: { plans } } };

const show = () => renderRoute(<Landing />, { path: "/features" });

describe("Landing (/features)", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    window.history.replaceState(null, "", "/");
  });

  it("speaks to stores of every kind and shows every module", () => {
    mockFetch(pricing);
    show();
    expect(screen.getByRole("heading", { level: 1 }))
      .toHaveTextContent("Close the day. Know what you made.");
    for (const g of PRODUCT_GROUPS) {
      const group = screen.getByRole("heading", { name: t(g.title) }).closest("div")!.parentElement!;
      for (const m of g.modules) {
        expect(within(group).getByText(t(m.name))).toBeInTheDocument();
        expect(within(group).getByText(t(m.body))).toBeInTheDocument();
      }
    }
  });

  it("says which modules are switched on by request", () => {
    mockFetch(pricing);
    show();
    const onRequest = PRODUCT_GROUPS.flatMap((g) => g.modules).filter((m) => m.onRequest);
    expect(onRequest.map((m) => t(m.name))).toEqual(["Fuel", "Check cashing"]);
    expect(screen.getAllByText("Ask us and we switch it on for your store."))
      .toHaveLength(onRequest.length);
  });

  it("takes the prices from the server", async () => {
    mockFetch(pricing);
    show();
    expect(await screen.findByText("$49")).toBeInTheDocument();
    expect(screen.getByText("or $490 a year, 2 months free")).toBeInTheDocument();
    // Cents show when there are some; no "0 months free".
    expect(screen.getByText("$99.50")).toBeInTheDocument();
    expect(screen.getByText("or $1,100 a year")).toBeInTheDocument();
  });

  it("still shows the plans and the way to start when prices can't load", async () => {
    const calls = mockFetch({
      "GET /api/v2/billing/pricing": { status: 500, body: { detail: "down" } },
    });
    show();
    await vi.waitFor(() => expect(calls.length).toBeGreaterThan(0));
    expect(screen.getAllByText("You see the price before you pay anything.")).toHaveLength(2);
    expect(screen.getByText("Everything in Basic")).toBeInTheDocument();
    for (const a of screen.getAllByRole("link", { name: "Start free trial" })) {
      expect(a).toHaveAttribute("href", "/signup");
    }
  });

  it("opens an answer when its question is pressed", async () => {
    mockFetch(pricing);
    show();
    const question = screen.getByText("Do I have to connect my bank?");
    const box = question.closest("details")!;
    expect(box.open).toBe(false);
    await userEvent.click(question);
    expect(box.open).toBe(true);
    expect(within(box).getByText(/Everything can be typed/)).toBeInTheDocument();
  });

  it("links the top bar to parts that are on the page, and to sign-in", () => {
    mockFetch(pricing);
    show();
    const nav = screen.getByRole("navigation", { name: "Site" });
    const anchors = within(nav).getAllByRole("link", { hidden: true })
      .map((a) => a.getAttribute("href")!).filter((h) => h.startsWith("#"));
    expect(anchors).toEqual(["#product", "#day", "#pricing", "#questions"]);
    for (const h of anchors) expect(document.querySelector(h)).not.toBeNull();
    expect(within(nav).getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/login");
    expect(screen.getByRole("link", { name: "Privacy" })).toHaveAttribute("href", "/privacy");
  });

  it("goes to the part a shared link names", () => {
    mockFetch(pricing);
    const scrolled: string[] = [];
    Element.prototype.scrollIntoView = function () { scrolled.push(this.id); };
    window.history.replaceState(null, "", "/#pricing");
    show();
    expect(scrolled).toEqual(["pricing"]);
  });

  it("opens for someone already signed in", () => {
    mockFetch(pricing);
    signInAs();
    show();
    expect(screen.getByRole("heading", { level: 1 })).toBeInTheDocument();
  });

  it("is fully in Spanish", async () => {
    mockFetch(pricing);
    setLanguage("es");
    show();
    expect(await screen.findByText("o $490 al año, 2 meses gratis")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["site."])).toEqual([]);
  });
});
