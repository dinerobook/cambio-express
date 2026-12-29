import { HomeLink } from "../components/ErrorPages";
import { StatusPage } from "../components/StatusPage";
import { ButtonLink } from "../components/ui";
import { getCurrentIdentity } from "../lib/auth";
import { useT } from "../i18n";

// Catch-all for unknown SPA routes. Mounted twice in App.tsx — once
// inside AuthedShell (so the chrome stays put when an authed user
// hits a typo) and once at the top level (so unauthed visitors land
// on something other than a blank screen).
//
// A signed-in person goes back to their own home page (never `/`,
// the marketing landing, which made them feel signed out); anyone
// else to sign in.
export default function NotFound() {
  const t = useT();
  const identity = getCurrentIdentity();
  return (
    <StatusPage
      code="404"
      title={t("notFound.title")}
      body={t("notFound.message")}
      actions={identity ? (
        <HomeLink />
      ) : (
        <ButtonLink to="/login" tone="primary">{t("notFound.backSignIn")}</ButtonLink>
      )}
    />
  );
}
