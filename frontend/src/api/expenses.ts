// Retail's expenses and their names — typed client for /api/v2/expenses.
// Shapes come from the generated OpenAPI types; money is integer cents.
import { useQuery, type QueryClient } from "@tanstack/react-query";

import { api } from "../lib/api";
import { getCurrentIdentity } from "../lib/auth";
import type { components } from "./openapi";

export type Expenses = components["schemas"]["ExpensesResponse"];
export type Expense = components["schemas"]["ExpenseRow"];
export type ExpenseOption = components["schemas"]["ExpenseOption"];
export type ExpenseWrite = components["schemas"]["ExpenseRequest"];
/** What the store pays for, or what it earns outside the register. */
export type ExpenseSection = Expense["section"];
export type PaidBy = NonNullable<Expense["paid_by"]>;
/** What the list looks at to say whether it shows a row just saved
 *  (a name made by the same save has no slug yet). */
export type SavedExpense = Pick<
  Expense, "section" | "day" | "slug" | "name" | "note" | "paid_by"
>;
export type ExpenseCategories = components["schemas"]["ExpenseCategoriesResponse"];
export type ExpenseCategory = components["schemas"]["ExpenseCategoryRow"];
export type StartingCategory = components["schemas"]["StartingCategoryRow"];

const URL = "/api/v2/expenses";

/** One month's expenses and other income, newest first, and what each
 *  can be for. */
export function useExpenses(year: number, month: number) {
  const store = getCurrentIdentity()?.store_id;
  const at = `${year}-${String(month).padStart(2, "0")}`;
  return useQuery<Expenses>({
    enabled: store != null,
    // Names change on the Chart of accounts: coming back reads again.
    staleTime: 0,
    queryKey: ["expenses", store, "month", at],
    queryFn: () => api<Expenses>(`${URL}?month=${at}`),
  });
}

/** Add one, or change the one a popup was opened on. */
export async function saveExpense(
  body: ExpenseWrite, was: Expense | null,
): Promise<void> {
  await api(was == null ? URL : `${URL}/${was.id}`, {
    method: was == null ? "POST" : "PUT",
    json: was == null ? body : { ...body, version: was.version },
  });
}

export async function deleteExpense(id: number): Promise<void> {
  await api(`${URL}/${id}`, { method: "DELETE" });
}

/** The store's own names, and the four that are always there. */
export function useExpenseCategories() {
  const store = getCurrentIdentity()?.store_id;
  return useQuery<ExpenseCategories>({
    enabled: store != null,
    staleTime: 0,
    queryKey: ["expenses", store, "categories"],
    queryFn: () => api<ExpenseCategories>(`${URL}/categories`),
  });
}

/** The name as it was written down: every word with a capital. */
type Saved = components["schemas"]["ExpenseCategorySaved"];

export async function addExpenseCategory(
  name: string, section: ExpenseSection,
): Promise<Saved> {
  return api(`${URL}/categories`, { method: "POST", json: { name, section } });
}

export async function renameExpenseCategory(id: number, name: string): Promise<Saved> {
  return api(`${URL}/categories/${id}`, { method: "PUT", json: { name } });
}

export async function deleteExpenseCategory(id: number): Promise<void> {
  await api(`${URL}/categories/${id}`, { method: "DELETE" });
}

/** The superadmin's names for the store's kind of shop, to tick. */
export function useStartingCategories(on = true) {
  const store = getCurrentIdentity()?.store_id;
  return useQuery<{ rows: StartingCategory[] }>({
    enabled: store != null && on,
    staleTime: 0,
    queryKey: ["expenses", store, "starting"],
    queryFn: () => api<{ rows: StartingCategory[] }>(`${URL}/starting-categories`),
  });
}

/** Add the ticked ones; how many were new. */
export async function addStartingCategories(names: string[]): Promise<number> {
  const { added } = await api<{ added: number }>(`${URL}/starting-categories`, {
    method: "POST", json: { names },
  });
  return added;
}

/** Everything a saved expense or a changed name shows on. */
export function refreshExpenses(client: QueryClient): void {
  for (const queryKey of [
    ["expenses"], ["retail-pl"], ["dashboard"], ["bank", "categories"],
  ]) void client.invalidateQueries({ queryKey });
}
