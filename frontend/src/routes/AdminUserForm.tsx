import { useNavigate, useParams } from "react-router-dom";

import { useEmployees } from "../api/employees";
import { LoginAccessForm } from "../components/LoginAccessForm";
import { AppLink, Card, PageHeader, PageShell } from "../components/ui";
import { PageCrumbs } from "../components/PageCrumbs";
import { tNodes, useT } from "../i18n";
import styles from "./AdminUserForm.module.css";

// /app/admin/users/:uid/edit — a login's role and active on a page of
// its own, for an old bookmark. The employee page opens the same
// LoginAccessForm in a popup from its Login & access tab (owner,
// 2026-12-10). Nobody makes a login here (owner, 2026-12-09:
// invitation only): a person is added on Employees, with "Can sign
// in" sending the invite.

export default function AdminUserForm() {
  const { uid: uidStr } = useParams();
  const uid = Number(uidStr);
  const navigate = useNavigate();
  const t = useT();
  // The person's employee record: their name, email, phone, address
  // and password are edited there.
  const employees = useEmployees();
  const record = employees.data?.rows.find((r) => r.login?.user_id === uid) ?? null;

  return (
    <PageShell maxWidth="36rem">
      <PageCrumbs under="/employees" current={t("userForm.editLogin")} />
      <PageHeader title={t("userForm.editTitle")} />
      <Card>
        <LoginAccessForm
          uid={uid}
          top={(user) => (
            <div className={styles.profileNote}>
              <div>
                <span className="ds-muted">{t("userForm.signsInWith")}</span>{" "}
                <strong>{user.username}</strong>
              </div>
              <p className="ds-muted" style={{ margin: 0 }}>
                {record
                  ? tNodes("userForm.profileOnRecord", {
                      link: (
                        <AppLink to={`/employees/${record.id}/edit`}>
                          {t("userForm.openRecord", { name: record.name })}
                        </AppLink>
                      ),
                    })
                  : t("userForm.noRecord")}
              </p>
            </div>
          )}
          onSaved={() => navigate("/employees")}
          onCancel={() => navigate("/employees")}
        />
      </Card>
    </PageShell>
  );
}
