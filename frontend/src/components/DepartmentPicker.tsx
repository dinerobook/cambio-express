import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { useDepartments } from "../api/dayclose";
import { canDo } from "../lib/access";
import { DepartmentModal } from "./DepartmentModal";
import { Select } from "./ui";
import { t, useT } from "../i18n";

/** The last choice (never a department's id). */
const NEW = "new";

/** Which department a new item of a purchase invoice belongs to. One the
 *  store does not have yet is added from here, in the Departments page's
 *  own popup, and picked. */
export function DepartmentPicker({ value, onPick }: {
  value: number | null;
  onPick: (id: number) => void;
}) {
  useT(); // re-render on a language switch
  const qc = useQueryClient();
  const departments = useDepartments().data?.departments ?? [];
  const [adding, setAdding] = useState(false);
  return (
    <>
      <Select
        value={departments.some((d) => d.id === value) ? String(value) : ""}
        onChange={(e) => {
          if (e.target.value === NEW) setAdding(true);
          else onPick(Number(e.target.value));
        }}
      >
        <option value="" disabled>{t("invForm.pickOne")}</option>
        {departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
        {canDo("departments.create") && <option value={NEW}>{t("invForm.newDepartment")}</option>}
      </Select>
      <DepartmentModal
        open={adding} existing={null} prefill={null} departments={departments}
        onClose={() => setAdding(false)}
        onDone={(saved) => {
          setAdding(false);
          void qc.invalidateQueries({ queryKey: ["dayclose"] });
          onPick(saved.id);
        }}
      />
    </>
  );
}
