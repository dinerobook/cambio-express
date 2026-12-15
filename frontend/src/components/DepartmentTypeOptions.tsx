import { useDepartmentTypes } from "../api/dayclose";
import { groupName, groupedTypes, typeName } from "../lib/departmentTypes";
import { useT } from "../i18n";

/** The `<option>`s of a department type picker: the superadmin's list,
 *  under the superadmin's groups. With `group`, only that group's types
 *  (the Modisoft import narrows a Lottery or Services row this way). */
export function DepartmentTypeOptions({ group }: { group?: string }) {
  useT(); // re-render on a language switch
  const data = useDepartmentTypes().data;
  const types = data?.types ?? [];
  return (
    <>
      {groupedTypes(types, data?.groups ?? [], { only: group }).map((g) => (
        <optgroup key={g.group.key} label={groupName(g.group)}>
          {g.types.map((ty) => (
            <option key={ty.key} value={ty.key}>{typeName(ty.key, types)}</option>
          ))}
        </optgroup>
      ))}
    </>
  );
}
