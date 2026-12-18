import { afterEach, describe, it, expect, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ImpersonationBannerView } from "./ImpersonationBanner";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

describe("<ImpersonationBannerView>", () => {
  afterEach(() => { setLanguage("en"); });

  it("names who the superadmin is acting as and who is behind it, in plain words", () => {
    render(
      <ImpersonationBannerView
        actingAs="Maria Lopez" role="admin" storeName="Cambio Express"
        byName="Platform Admin" onExit={vi.fn()}
      />,
    );
    expect(screen.getByText(/signed in as a customer/i)).toBeInTheDocument();
    expect(screen.getByText("Maria Lopez")).toBeInTheDocument();
    expect(screen.getByText(/Cambio Express/)).toBeInTheDocument();
    // The role by its name, not its slug.
    expect(screen.getByText(/· Admin/)).toBeInTheDocument();
    expect(screen.getByText(/with a note that Platform Admin did it/)).toBeInTheDocument();
    expect(screen.queryByText(/impersonat/i)).not.toBeInTheDocument();
  });

  it("'Back to my login' fires the handler and shows the button busy while it runs", async () => {
    let resolve: () => void = () => {};
    const onExit = vi.fn(() => new Promise<void>((r) => { resolve = r; }));
    render(
      <ImpersonationBannerView
        actingAs="Maria Lopez" role="admin" storeName=""
        byName="" onExit={onExit}
      />,
    );
    const btn = screen.getByRole("button", { name: "Back to my login" });
    await userEvent.click(btn);
    expect(onExit).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(btn).toBeDisabled());
    resolve();
    await waitFor(() => expect(btn).not.toBeDisabled());
  });

  it("says it in Spanish", () => {
    setLanguage("es");
    render(
      <ImpersonationBannerView
        actingAs="Maria Lopez" role="admin" storeName="Cambio Express"
        byName="Platform Admin" onExit={vi.fn()}
      />,
    );
    expect(screen.getByRole("button", { name: "Volver a mi usuario" })).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["impersonation.", "role."])).toEqual([]);
  });
});
