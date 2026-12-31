import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { useDepartments } from "../api/dayclose";
import { canDo } from "../lib/access";
import { DepartmentModal } from "./DepartmentModal";
import { PickOrAdd } from "./PickOrAdd";
import { t, useT } from "../i18n";

/** Which department a new item of a purchase invoice belongs to. One the
 *  store does not have yet is added from here, in the Departments page's
 *  own popup, and picked. */
export function DepartmentPicker({ label, value, onPick, error, required }: {
  label: string;
  value: number | null;
  onPick: (id: number) => void;
  error?: string;
  required?: boolean;
}) {
  useT(); // re-render on a language switch
  const qc = useQueryClient();
  const departments = useDepartments().data?.departments ?? [];
  const [adding, setAdding] = useState(false);
  return (
    <>
      <PickOrAdd
        label={label} error={error} required={required} rows={departments}
        value={value == null ? "" : String(value)}
        onChange={(id) => onPick(Number(id))}
        add={t("dept.add")}
        onAdd={canDo("departments.create") ? () => setAdding(true) : undefined}
      />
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
