import { useDepartmentTypes } from "../api/dayclose";
import { groupedTypes, typeName, type TypeGroupKey } from "../lib/departmentTypes";
import { t, useT } from "../i18n";

/** The `<option>`s of a department type picker: the superadmin's list,
 *  grouped the way Modisoft groups them. With `group`, only that
 *  group's types (the Modisoft import narrows a Lottery or Services
 *  row this way). */
export function DepartmentTypeOptions({ group }: { group?: TypeGroupKey }) {
  useT(); // re-render on a language switch
  const types = useDepartmentTypes().data?.types ?? [];
  return (
    <>
      {groupedTypes(types, group).map((g) => (
        <optgroup key={g.key} label={t(g.label)}>
          {g.types.map((ty) => (
            <option key={ty.key} value={ty.key}>{typeName(ty.key, types)}</option>
          ))}
        </optgroup>
      ))}
    </>
  );
}
