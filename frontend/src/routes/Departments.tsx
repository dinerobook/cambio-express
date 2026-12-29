import DepartmentsManager from "../components/DepartmentsManager";
import { PageShell } from "../components/ui";

// Setup → Departments: the store's department setup, modelled on
// Modisoft's Setup → Departments (register number, type, tax, age
// limit, NACS code). The first thing a new retail store sets up — the
// register import and the daily paperwork both read it. This is the
// one place departments are set up (the Price book has no Departments
// tab; owner, 2026-11-19).
export default function Departments() {
  return (
    <PageShell>
      <DepartmentsManager />
    </PageShell>
  );
}
