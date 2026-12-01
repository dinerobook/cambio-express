import { canDo } from "../lib/access";
import { PageHeader, PageShell } from "../components/ui";
import { PageCrumbs } from "../components/PageCrumbs";
import { RolePermissionsEditor } from "../components/RolePermissionsEditor";
import { useT } from "../i18n";
import { navWord } from "../i18n/navWords";

// The platform defaults every store starts from. The grid, save and
// unsaved-changes bar are the shared RolePermissionsEditor's.
export default function SuperadminPermissions() {
  const t = useT();
  return (
    <PageShell gap="1.25rem">
      <PageCrumbs />
      <PageHeader
        title={navWord("Default permissions")}
        subtitle={t("saPerm.subtitle")}
      />
      <RolePermissionsEditor
        endpoint="/api/v2/superadmin/permissions"
        queryKey={["superadmin", "permissions"]}
        enabled={canDo("sa_permissions.read")}
        readOnly={!canDo("sa_permissions.update")}
      />
    </PageShell>
  );
}
