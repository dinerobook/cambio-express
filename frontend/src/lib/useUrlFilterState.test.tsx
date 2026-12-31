import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, render, renderHook } from "@testing-library/react";
import {
  createBrowserRouter, createMemoryRouter, MemoryRouter, RouterProvider, useLocation, useNavigate,
} from "react-router-dom";
import { Suspense, useEffect, type ReactNode } from "react";

import { useUrlFilterState } from "./useUrlFilterState";

function wrapper(initial: string) {
  return ({ children }: { children: ReactNode }) => (
    <MemoryRouter initialEntries={[initial]}>{children}</MemoryRouter>
  );
}

describe("useUrlFilterState", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("reads initial values from URL", () => {
    const { result } = renderHook(
      () => useUrlFilterState({ q: "", status: "" }),
      { wrapper: wrapper("/?q=hello&status=active&page=3") },
    );
    expect(result.current.params.q).toBe("hello");
    expect(result.current.params.status).toBe("active");
    expect(result.current.page).toBe(3);
  });

  it("falls back to defaults when URL is empty", () => {
    const { result } = renderHook(
      () => useUrlFilterState({ q: "", status: "all" }),
      { wrapper: wrapper("/") },
    );
    expect(result.current.params.q).toBe("");
    expect(result.current.params.status).toBe("all");
    expect(result.current.page).toBe(1);
  });

  it("setParam resets page to 1", () => {
    const { result } = renderHook(
      () => useUrlFilterState({ q: "" }),
      { wrapper: wrapper("/?q=foo&page=5") },
    );
    expect(result.current.page).toBe(5);
    act(() => {
      result.current.setParam("q", "bar");
    });
    expect(result.current.params.q).toBe("bar");
    expect(result.current.page).toBe(1);
  });

  it("setParam clears the key when value is empty", () => {
    const { result } = renderHook(
      () => useUrlFilterState({ q: "" }),
      { wrapper: wrapper("/?q=foo") },
    );
    act(() => {
      result.current.setParam("q", "");
    });
    expect(result.current.params.q).toBe("");
  });

  it("setPage keeps other params intact", () => {
    const { result } = renderHook(
      () => useUrlFilterState({ q: "" }),
      { wrapper: wrapper("/?q=foo&page=1") },
    );
    act(() => {
      result.current.setPage(4);
    });
    expect(result.current.page).toBe(4);
    expect(result.current.params.q).toBe("foo");
  });

  it("debounced writes after 300ms by default", () => {
    const { result } = renderHook(
      () => useUrlFilterState({ q: "" }),
      { wrapper: wrapper("/") },
    );
    act(() => {
      result.current.debounced("q", "search");
    });
    expect(result.current.draft.q).toBe("search");
    expect(result.current.params.q).toBe("");
    act(() => {
      vi.advanceTimersByTime(300);
    });
    expect(result.current.params.q).toBe("search");
  });

  it("debounced respects 2-char minimum", () => {
    const { result } = renderHook(
      () => useUrlFilterState({ q: "" }),
      { wrapper: wrapper("/") },
    );
    act(() => {
      result.current.debounced("q", "a");
    });
    act(() => {
      vi.advanceTimersByTime(300);
    });
    expect(result.current.params.q).toBe("");
  });

  it("debounced allows clearing with empty string", () => {
    const { result } = renderHook(
      () => useUrlFilterState({ q: "" }),
      { wrapper: wrapper("/?q=existing") },
    );
    act(() => {
      result.current.debounced("q", "");
    });
    act(() => {
      vi.advanceTimersByTime(300);
    });
    expect(result.current.params.q).toBe("");
  });

  // ── something else is pressed while the typing still waits ──

  type State = ReturnType<typeof useUrlFilterState<"q" | "tab">>;
  const list = (at: string) => renderHook(
    () => ({
      f: useUrlFilterState({ q: "", tab: "" }, {
        defaultSort: { key: "date", direction: "desc" },
      }),
      at: useLocation().search,
      go: useNavigate(),
    }),
    { wrapper: wrapper(at) },
  );

  it.each<[string, (f: State) => void, string]>([
    ["a tab", (f) => f.setParam("tab", "paid"), "?q=cola&tab=paid"],
    ["a sort", (f) => f.sort!.onSort("total", "asc"), "?q=cola&tab=due&sort=total&dir=asc"],
    ["more rows", (f) => f.setPerPage(100), "?q=cola&tab=due"],
    // Its page 2 is not the page 2 the person pressed.
    ["the next page", (f) => f.setPage(3), "?q=cola&tab=due"],
  ])("typed, and %s pressed at once: both count", (_, press, address) => {
    const { result } = list("/?tab=due&page=2");
    act(() => result.current.f.debounced("q", "cola"));
    act(() => press(result.current.f));
    act(() => { vi.advanceTimersByTime(1000); });
    const got = new URLSearchParams(result.current.at);
    expect(Object.fromEntries(got)).toEqual(Object.fromEntries(new URLSearchParams(address)));
    expect(result.current.f.draft.q ?? result.current.f.params.q).toBe("cola");
  });

  it("typed, and a link to another tab clicked at once: both count", () => {
    const { result } = list("/?tab=due");
    act(() => result.current.f.debounced("q", "cola"));
    act(() => { void result.current.go("/?tab=paid"); });
    expect(result.current.f.draft.q ?? result.current.f.params.q).toBe("cola");
    act(() => { vi.advanceTimersByTime(300); });
    expect(result.current.f.params).toEqual({ q: "cola", tab: "paid" });
  });

  it("two filters changed before the page is drawn again: both count", () => {
    const { result } = list("/?page=2");
    act(() => {
      result.current.f.setParam("tab", "paid");
      result.current.f.setParam("q", "cola");
    });
    expect(result.current.f.params).toEqual({ q: "cola", tab: "paid" });
    expect(result.current.f.page).toBe(1);
  });

  it("typed, and all filters taken off at once: nothing comes back", () => {
    const { result } = list("/?tab=due");
    act(() => result.current.f.debounced("q", "cola"));
    act(() => result.current.f.reset());
    act(() => { vi.advanceTimersByTime(1000); });
    expect(result.current.at).toBe("");
    expect(result.current.f.draft.q ?? result.current.f.params.q).toBe("");
  });

  it("typed, and its own box emptied by a button at once: it stays empty", () => {
    const { result } = list("/?q=old");
    act(() => result.current.f.debounced("q", "cola"));
    act(() => result.current.f.setParam("q", ""));
    act(() => { vi.advanceTimersByTime(1000); });
    expect(result.current.f.draft.q ?? result.current.f.params.q).toBe("");
    expect(result.current.at).toBe("");
  });

  it.each(["/?page=2", "/?q=cola"])("somebody who types slowly keeps the first letter: %s", (at) => {
    const { result } = list(at);
    act(() => result.current.f.debounced("q", "c"));
    act(() => { vi.advanceTimersByTime(1000); });
    expect(result.current.f.params.q).toBe("");
    expect(result.current.f.draft.q ?? result.current.f.params.q).toBe("c");
  });

  it("one letter searches nothing, so the list stays on its page", () => {
    const { result } = list("/?page=3");
    act(() => result.current.f.debounced("q", "c"));
    act(() => { vi.advanceTimersByTime(1000); });
    expect(result.current.f.page).toBe(3);
  });

  it("one letter typed, then Next at once: the next page, not the first", () => {
    const { result } = list("/?page=3");
    act(() => result.current.f.debounced("q", "c"));
    act(() => result.current.f.setPage(4));
    expect(result.current.f.page).toBe(4);
  });

  it("a search taken back to one letter is a new list: its first page", () => {
    const { result } = list("/?q=cola&page=3");
    act(() => result.current.f.debounced("q", "c"));
    act(() => { vi.advanceTimersByTime(1000); });
    expect(result.current.f.params.q).toBe("");
    expect(result.current.f.page).toBe(1);
  });

  it("the browser's Back puts in the box what the address says", () => {
    const { result } = list("/?q=cola");
    act(() => { void result.current.go("/?tab=paid"); });
    act(() => result.current.f.debounced("q", "c"));
    act(() => { vi.advanceTimersByTime(300); });
    act(() => { void result.current.go(-1); });
    expect(result.current.f.draft.q ?? result.current.f.params.q).toBe("cola");
  });

  it("typed, and another page opened at once: that page's address is its own", async () => {
    vi.useRealTimers();
    let state: State | undefined;
    function List() {
      const f = useUrlFilterState({ q: "", tab: "" });
      useEffect(() => { state = f; });
      return null;
    }
    const router = createMemoryRouter([
      { path: "/list", element: <List /> }, { path: "/other", element: <p>Other</p> },
    ], { initialEntries: ["/list"] });
    render(<RouterProvider router={router} />);
    act(() => state!.debounced("q", "cola"));
    await act(() => router.navigate("/other?q=mine"));
    await act(() => new Promise((done) => { setTimeout(done, 400); }));
    expect(router.state.location.pathname + router.state.location.search).toBe("/other?q=mine");
  });

  // The clicked page is not loaded yet, so the list is still there when
  // the 300 ms are over, but the address is the next page's already.
  it.each([
    ["another page", "/other?q=mine", "/other?q=mine"],
    ["something on the same page", "/list?transaction=7", "/list?transaction=7&q=cola"],
  ])("typed, and %s opens slowly: neither address is spoiled", async (_, link, address) => {
    vi.useRealTimers();
    window.history.replaceState(null, "", "/list");
    let state: State | undefined;
    let arrives = () => {};
    const waits = new Promise<void>((done) => { arrives = done; });
    let here = false;
    function List() {
      const f = useUrlFilterState({ q: "", tab: "" });
      useEffect(() => { state = f; });
      return null;
    }
    function App() {
      const at = useLocation();
      if (at.pathname + at.search === link && !here) throw waits.then(() => { here = true; });
      return at.pathname === "/list" ? <List /> : <p>Other</p>;
    }
    const router = createBrowserRouter([
      { path: "*", element: <Suspense fallback={null}><App /></Suspense> },
    ]);
    render(<RouterProvider router={router} />);
    act(() => state!.debounced("q", "cola"));
    act(() => { void router.navigate(link); });
    await act(() => new Promise((done) => { setTimeout(done, 700); }));
    await act(async () => { arrives(); await waits; });
    await act(() => new Promise((done) => { setTimeout(done, 700); }));
    expect(window.location.pathname + window.location.search).toBe(address);
    router.dispose();
  });

  it("debounced cancels previous timer if called again", () => {
    const { result } = renderHook(
      () => useUrlFilterState({ q: "" }),
      { wrapper: wrapper("/") },
    );
    act(() => {
      result.current.debounced("q", "first");
    });
    act(() => {
      vi.advanceTimersByTime(200);
      result.current.debounced("q", "second");
    });
    act(() => {
      vi.advanceTimersByTime(200);
    });
    expect(result.current.params.q).toBe("");
    act(() => {
      vi.advanceTimersByTime(100);
    });
    expect(result.current.params.q).toBe("second");
  });

  it("reset clears all params", () => {
    const { result } = renderHook(
      () => useUrlFilterState({ q: "", status: "" }),
      { wrapper: wrapper("/?q=foo&status=bar&page=3") },
    );
    act(() => {
      result.current.reset();
    });
    expect(result.current.params.q).toBe("");
    expect(result.current.params.status).toBe("");
    expect(result.current.page).toBe(1);
  });

  it("supports custom debounce window", () => {
    const { result } = renderHook(
      () => useUrlFilterState({ q: "" }, { debounceMs: 500 }),
      { wrapper: wrapper("/") },
    );
    act(() => {
      result.current.debounced("q", "hi");
    });
    act(() => {
      vi.advanceTimersByTime(300);
    });
    expect(result.current.params.q).toBe("");
    act(() => {
      vi.advanceTimersByTime(200);
    });
    expect(result.current.params.q).toBe("hi");
  });

  it("supports custom minLength", () => {
    const { result } = renderHook(
      () => useUrlFilterState({ q: "" }, { minLength: 1 }),
      { wrapper: wrapper("/") },
    );
    act(() => {
      result.current.debounced("q", "a");
    });
    act(() => {
      vi.advanceTimersByTime(300);
    });
    expect(result.current.params.q).toBe("a");
  });

  describe("rows per page", () => {
    beforeEach(() => window.localStorage.clear());

    it("defaults to 50", () => {
      const { result } = renderHook(
        () => useUrlFilterState({ q: "" }, { pageSizeKey: "things" }),
        { wrapper: wrapper("/") },
      );
      expect(result.current.perPage).toBe(50);
    });

    it("remembers the choice per list and returns to page 1", () => {
      const { result } = renderHook(
        () => useUrlFilterState({ q: "" }, { pageSizeKey: "things" }),
        { wrapper: wrapper("/?page=4") },
      );
      act(() => result.current.setPerPage(100));
      expect(result.current.perPage).toBe(100);
      expect(result.current.page).toBe(1);
      expect(window.localStorage.getItem("db.page_size.things")).toBe("100");

      const other = renderHook(
        () => useUrlFilterState({ q: "" }, { pageSizeKey: "others" }),
        { wrapper: wrapper("/") },
      );
      expect(other.result.current.perPage).toBe(50);
      const again = renderHook(
        () => useUrlFilterState({ q: "" }, { pageSizeKey: "things" }),
        { wrapper: wrapper("/") },
      );
      expect(again.result.current.perPage).toBe(100);
    });

    it("ignores a stored value that is not a choice", () => {
      window.localStorage.setItem("db.page_size.things", "7");
      const { result } = renderHook(
        () => useUrlFilterState({ q: "" }, { pageSizeKey: "things" }),
        { wrapper: wrapper("/") },
      );
      expect(result.current.perPage).toBe(50);
    });

    it("still works when browser storage is blocked", () => {
      const get = vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
        throw new Error("blocked");
      });
      const set = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
        throw new Error("blocked");
      });
      const { result } = renderHook(
        () => useUrlFilterState({ q: "" }, { pageSizeKey: "things" }),
        { wrapper: wrapper("/") },
      );
      expect(result.current.perPage).toBe(50);
      act(() => result.current.setPerPage(25));
      expect(result.current.perPage).toBe(25);
      get.mockRestore();
      set.mockRestore();
    });
  });

  describe("sort", () => {
    it("is off unless a default sort is given", () => {
      const { result } = renderHook(
        () => useUrlFilterState({ q: "" }),
        { wrapper: wrapper("/?sort=name") },
      );
      expect(result.current.sort).toBeUndefined();
    });

    it("reads the URL, falling back to the default", () => {
      const { result } = renderHook(
        () => useUrlFilterState({ q: "" }, { defaultSort: { key: "date", direction: "desc" } }),
        { wrapper: wrapper("/?sort=name&dir=bogus") },
      );
      expect(result.current.sort).toMatchObject({ key: "name", direction: "desc" });
    });

    it("writes sort and direction together and returns to page 1", () => {
      const { result } = renderHook(
        () => useUrlFilterState({ q: "" }, { defaultSort: { key: "date", direction: "desc" } }),
        { wrapper: wrapper("/?q=ab&page=3") },
      );
      act(() => result.current.sort!.onSort("amount", "asc"));
      expect(result.current.sort).toMatchObject({ key: "amount", direction: "asc" });
      expect(result.current.page).toBe(1);
      expect(result.current.params.q).toBe("ab");
    });
  });
});
