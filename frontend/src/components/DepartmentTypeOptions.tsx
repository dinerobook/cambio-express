import { useDepartmentTypes } from "../api/dayclose";
import { groupName, groupedTypes, typeName } from "../lib/departmentTypes";
import { useT } from "../i18n";

/** The `<option>`s of a department type picker: the superadmin's list,
 *  under the superadmin's groups. */
export function DepartmentTypeOptions() {
  useT(); // re-render on a language switch
  const data = useDepartmentTypes().data;
  const types = data?.types ?? [];
  return (
    <>
      {groupedTypes(types, data?.groups ?? []).map((g) => (
        <optgroup key={g.group.key} label={groupName(g.group)}>
          {g.types.map((ty) => (
            <option key={ty.key} value={ty.key}>{typeName(ty.key, types)}</option>
          ))}
        </optgroup>
      ))}
    </>
  );
}
