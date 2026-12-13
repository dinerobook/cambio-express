import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import TVDisplayAdmin, {
  TVDisplayContent, TVDisplayDevice, TVDisplayOverview,
} from "./TVDisplayAdmin";
import { ToastProvider } from "../components/ui";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// TV Display console. Pinned here:
//   - The layout's load failure is an ErrorState whose Retry refetches;
//     a 409 (add-on off) explains how to turn it on instead.
//   - The public URL is the kit CopyField: it copies, and says so.
//   - Rotating the URL needs settings.update — without it the button
//     is not there at all (no access, no control).
//   - "At a glance" totals the countries' banks and rate cells.

const overview = vi.fn();
const saveSettings = vi.fn();
const createCountry = vi.fn();
const mutation = () => ({
  mutate: vi.fn(), mutateAsync: vi.fn(), isPending: false, error: null,
});

vi.mock("../api/tvDisplay", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/tvDisplay")>();
  return {
    ...real,
    useTVDisplayOverview: () => overview(),
    useRegenerateTVDisplayToken: () => mutation(),
    useSaveTVDisplaySettings: () => ({ ...mutation(), mutateAsync: saveSettings }),
    useClaimTVPairCode: () => mutation(),
    useRevokeTVPairing: () => mutation(),
    useCreateTVDisplayCountry: () => ({ ...mutation(), mutateAsync: createCountry }),
    useDeleteTVDisplayCountry: () => mutation(),
  };
});

const DATA = {
  display_id: 1,
  title: "Cheapest Money Transfer",
  subtitle: "",
  orientation: "auto",
  theme: "dark",
  public_token: "tok",
  public_url: "https://dinerobook.test/tv/tok",
  last_updated_at: "2026-10-08T14:00:00",
  countries: [
    { id: 1, country_code: "MX", country_name: "Mexico", sort_order: 0,
      mt_companies: "", bank_count: 3, rate_count: 7 },
    { id: 2, country_code: "GT", country_name: "Guatemala", sort_order: 1,
      mt_companies: "", bank_count: 2, rate_count: 4 },
  ],
  active_pairing: null,
};

function loaded() {
  return {
    data: DATA, isLoading: false, isError: false, error: null,
    refetch: vi.fn(),
  };
}

function renderAt(ui: React.ReactNode) {
  return render(
    <ToastProvider>
      <MemoryRouter>{ui}</MemoryRouter>
    </ToastProvider>,
  );
}

describe("TVDisplayAdmin", () => {
  beforeEach(() => {
    overview.mockReset();
    overview.mockReturnValue(loaded());
  });
  afterEach(() => {
    Object.defineProperty(navigator, "clipboard", {
      configurable: true, value: undefined,
    });
  });

  it("shows the tabs once the overview loads", () => {
    render(
      <ToastProvider>
        <MemoryRouter initialEntries={["/tv-display/overview"]}>
          <Routes>
            <Route path="/tv-display" element={<TVDisplayAdmin />}>
              <Route path="overview" element={<p>overview tab</p>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </ToastProvider>,
    );
    expect(screen.getByRole("tab", { name: "Overview" })).toBeInTheDocument();
    expect(screen.getByText("overview tab")).toBeInTheDocument();
  });

  it("a load failure offers a Retry that refetches", async () => {
    const refetch = vi.fn();
    overview.mockReturnValue({
      data: undefined, isLoading: false, isError: true,
      error: new ApiError(500, "boom", null), refetch,
    });
    renderAt(<TVDisplayAdmin />);
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't load the TV display.");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(refetch).toHaveBeenCalledTimes(1);
  });

  it("an inactive add-on (409) points at the subscription page", () => {
    overview.mockReturnValue({
      data: undefined, isLoading: false, isError: true,
      error: new ApiError(409, "addon off", null), refetch: vi.fn(),
    });
    renderAt(<TVDisplayAdmin />);
    expect(screen.getByText(/isn't active for this store/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  });

  it("copies the public display URL", async () => {
    const writeText = vi.fn(() => Promise.resolve());
    Object.defineProperty(navigator, "clipboard", {
      configurable: true, value: { writeText },
    });
    renderAt(<TVDisplayOverview />);
    expect(screen.getByLabelText("Public display URL")).toHaveValue(DATA.public_url);
    fireEvent.click(screen.getByRole("button", { name: "Copy" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(DATA.public_url));
    expect(await screen.findByRole("button", { name: "Copied" })).toBeInTheDocument();
  });

  it("offers to rotate the URL to someone who can change settings", () => {
    renderAt(<TVDisplayOverview />);
    expect(
      screen.getByRole("button", { name: "Regenerate display URL" }),
    ).toBeInTheDocument();
  });

  it("hides the rotate button from someone who can only view", () => {
    setCurrentIdentity({ ...TEST_ADMIN, permissions: ["settings.read"] });
    renderAt(<TVDisplayOverview />);
    // The URL itself is still there to copy…
    expect(screen.getByLabelText("Public display URL")).toBeInTheDocument();
    // …but the destructive control is gone, not disabled.
    expect(
      screen.queryByRole("button", { name: "Regenerate display URL" }),
    ).toBeNull();
  });

  it("totals banks and rate cells across countries at a glance", () => {
    renderAt(<TVDisplayDevice />);
    expect(screen.getByText("Country sections").parentElement).toHaveTextContent("2");
    expect(screen.getByText("Payout banks").parentElement).toHaveTextContent("5");
    expect(screen.getByText("Rate cells filled").parentElement).toHaveTextContent("11");
    expect(screen.getByText("Subscription").parentElement).toHaveTextContent("$5/mo");
  });

  // One open/close look (owner, 2026-12-13): the rarely needed
  // "new link" section is the kit Disclosure; Add opens a popup.
  it("keeps the new-link control in a closed disclosure until asked", async () => {
    renderAt(<TVDisplayOverview />);
    const details = screen.getByText("URL leaked or lost? Regenerate the token.").closest("details")!;
    expect(details).not.toHaveAttribute("open");
    await userEvent.click(screen.getByText("URL leaked or lost? Regenerate the token."));
    expect(details).toHaveAttribute("open");
  });

  describe("add a country", () => {
    beforeEach(() => { createCountry.mockReset(); });

    it("opens a popup from the dashed tile and closes on Cancel", async () => {
      renderAt(<TVDisplayContent />);
      expect(screen.queryByRole("dialog")).toBeNull();
      await userEvent.click(screen.getByRole("button", { name: /^Add a country/ }));
      const dialog = screen.getByRole("dialog", { name: "Add a country" });
      expect(dialog).toBeInTheDocument();
      await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(createCountry).not.toHaveBeenCalled();
    });

    it("says so in the popup when the country cannot be made", async () => {
      createCountry.mockRejectedValue(new ApiError(403, "Needs TV display rights.", null));
      renderAt(<TVDisplayContent />);
      await userEvent.click(screen.getByRole("button", { name: /^Add a country/ }));
      await userEvent.selectOptions(screen.getByLabelText(/Country/), "HN");
      await userEvent.click(screen.getByRole("button", { name: "Add country" }));
      expect(createCountry).toHaveBeenCalledWith({ country_name: expect.any(String), country_code: "HN" });
      expect(await screen.findByText("Needs TV display rights.")).toBeInTheDocument();
      expect(screen.getByRole("dialog")).toBeInTheDocument();
    });
  });

  describe("display settings", () => {
    beforeEach(() => { saveSettings.mockReset(); });

    it("saves the edited title and shows Unsaved changes until then", async () => {
      saveSettings.mockResolvedValue({});
      renderAt(<TVDisplayDevice />);
      expect(screen.queryByText("Unsaved changes")).toBeNull();
      const title = screen.getByLabelText("Title (top line)");
      await userEvent.clear(title);
      await userEvent.type(title, "Best rates");
      expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
      await userEvent.click(screen.getByRole("button", { name: "Save settings" }));
      expect(saveSettings).toHaveBeenCalledWith(expect.objectContaining({ title: "Best rates" }));
      expect(await screen.findByText("Display settings saved.")).toBeInTheDocument();
    });

    it("says so when the save is refused, and keeps the edit", async () => {
      saveSettings.mockRejectedValue(new ApiError(403, "Needs settings rights.", null));
      renderAt(<TVDisplayDevice />);
      const title = screen.getByLabelText("Title (top line)");
      await userEvent.type(title, "!");
      await userEvent.click(screen.getByRole("button", { name: "Save settings" }));
      expect(await screen.findByText("Needs settings rights.")).toBeInTheDocument();
      expect(screen.queryByText("Display settings saved.")).not.toBeInTheDocument();
      expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
    });
  });

  it("reads in Spanish on every tab, country picker included", async () => {
    setLanguage("es");
    overview.mockReturnValue({
      ...loaded(),
      data: { ...DATA, active_pairing: {
        id: 4, device_label: "Sala", paired_at: "2026-10-08T14:00:00", last_seen_at: "2026-10-08T15:00:00",
      } },
    });
    render(
      <ToastProvider>
        <MemoryRouter initialEntries={["/tv-display/overview"]}>
          <Routes>
            <Route path="/tv-display" element={<TVDisplayAdmin />}>
              <Route path="overview" element={<TVDisplayOverview />} />
              <Route path="content" element={<TVDisplayContent />} />
              <Route path="device" element={<TVDisplayDevice />} />
            </Route>
          </Routes>
        </MemoryRouter>
      </ToastProvider>,
    );
    expect(screen.getByRole("heading", { name: "Pantalla de TV" })).toBeInTheDocument();
    expect(screen.getByText("Enlace público de la pantalla")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["tv."])).toEqual([]);

    await userEvent.click(screen.getByRole("tab", { name: "Contenido" }));
    expect(screen.getByText("Secciones por país", { selector: "h2" })).toBeInTheDocument();
    expect(screen.getByText("Mexico").closest("a")).toHaveTextContent("3 bancos · 7 tasas");
    await userEvent.click(screen.getByRole("button", { name: /^Agregar un país/ }));
    expect(screen.getByRole("option", { name: "México" })).toHaveValue("MX");
    expect(englishLeftovers(document.body, ["tv."])).toEqual([]);
    await userEvent.click(screen.getByRole("button", { name: "Cancelar" }));

    await userEvent.click(screen.getByRole("tab", { name: "Equipo y ajustes" }));
    expect(screen.getByText("Fire TV vinculado: Sala")).toBeInTheDocument();
    expect(screen.getByText("Suscripción").parentElement).toHaveTextContent("$5/mes");
    expect(screen.getByText("Oscuro")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["tv."])).toEqual([]);
    await userEvent.click(screen.getByRole("button", { name: "Desvincular este Fire TV" }));
    expect(await screen.findByRole("dialog", { name: "¿Desvincular el Fire TV?" })).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["tv."])).toEqual([]);
  });
});
