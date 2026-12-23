import type { StoreBookAccounts } from "../api/storebook";
import {
  LINE_NEW, LINE_TYPE, MERCHANDISE, NONE, isLine, lineGroups, lineNaming,
} from "../lib/storeBookLines";
import { Field, Input, Select } from "./ui";
import type { BookLineChoice } from "../lib/useDepartmentAnswer";
import { useT } from "../i18n";

// "Where do its sales go?" on the department form (owner, 2026-12-22:
// what a person has to make, a person makes, in Gilbarco and then
// here). The form shows where the answer puts them (owner, 2026-12-23:
// one question) and opens this full list behind "Change": what its type
// says, a line the person names now, one that exists, or none. The
// Chart of accounts page can change it later. Only for a store with the
// register feed and a person who may edit that page; the server asks
// both again (DayClose `_may_place`).

const NAME_MAX = 40;

export default function DepartmentBookLine({
  data, value, onChange, follows, departmentName, error,
}: {
  data: StoreBookAccounts;
  value: BookLineChoice;
  onChange: (next: BookLineChoice) => void;
  /** The line its type puts it on (`typePlace`), null = none yet. */
  follows: string | null;
  departmentName: string;
  error: string | null;
}) {
  const t = useT();
  const names = lineNaming(data);
  const groups = lineGroups(data, names);
  const nameOf = (line: string) => (
    line === MERCHANDISE ? t("dept.line.merchandise") : names.get(line) ?? line
  );
  const listed = groups.some((g) => g.lines.some((l) => l.key === value.line));

  return (
    <>
      <Field label={t("dept.line.label")} hint={t("dept.line.hint")} error={error}>
        <Select
          value={value.line}
          onChange={(e) => {
            const line = e.target.value;
            onChange({
              line,
              name: line === LINE_NEW && !value.name
                ? departmentName.trim().slice(0, NAME_MAX) : value.name,
            });
          }}
        >
          {value.line === "" && (
            <option value="" disabled>{t("dept.line.choose")}</option>
          )}
          {(follows != null || value.line === LINE_TYPE) && (
            <option value={LINE_TYPE}>
              {follows != null
                ? t("dept.line.type", { line: nameOf(follows) })
                : t("dept.line.typeNone")}
            </option>
          )}
          <option value={LINE_NEW}>{t("dept.line.new")}</option>
          {groups.map((group) => (
            <optgroup key={group.label} label={group.label}>
              {group.lines
                .filter((l) => !l.hidden || l.key === value.line)
                .map((l) => <option key={l.key} value={l.key}>{l.label}</option>)}
            </optgroup>
          ))}
          <optgroup label={t("coa.group.other")}>
            <option value={MERCHANDISE}>{t("dept.line.merchandise")}</option>
            <option value={NONE}>{t("dept.line.none")}</option>
            {/* A line the sheet dropped since still shows. */}
            {value.line !== "" && value.line !== LINE_TYPE && value.line !== LINE_NEW
              && isLine(value.line) && !listed && (
              <option value={value.line}>{nameOf(value.line)}</option>
            )}
          </optgroup>
        </Select>
      </Field>
      {value.line === LINE_NEW && (
        <Field label={t("dept.line.newName")} hint={t("dept.line.newHint")} required>
          <Input
            type="text" value={value.name} maxLength={NAME_MAX} required
            onChange={(e) => onChange({ line: LINE_NEW, name: e.target.value })}
          />
        </Field>
      )}
    </>
  );
}
