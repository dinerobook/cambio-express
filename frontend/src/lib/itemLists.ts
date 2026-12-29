import type { Category, PriceBookItem, PriceGroup } from "../api/catalog";
import type { MessageKey } from "../i18n";
import type { ItemArrival } from "./itemForm";

// The two lists a store keeps for its items: categories (to find
// items) and price groups (one price for every item in it). What is
// said and where each lives; the pages are the same for both.

export type ItemListKind = "category" | "group";
export type ItemListRow = Category | PriceGroup;

export const LIST_WORDS: Record<ItemListKind, Record<
  "tab" | "one" | "tip" | "add" | "addTitle" | "name" | "none" | "noneBody"
  | "loadFailed" | "deleteBody" | "change" | "gone", MessageKey
>> = {
  category: {
    tab: "pb.tabCategories", one: "item.category", tip: "itemList.categoryTip",
    add: "itemList.addCategory", addTitle: "itemList.addCategoryTitle",
    name: "itemList.categoryName", none: "itemList.noCategories",
    noneBody: "itemList.noCategoriesBody",
    loadFailed: "itemList.categoriesFailed",
    deleteBody: "itemList.deleteCategoryBody",
    change: "itemList.changeName", gone: "itemList.categoryGone",
  },
  group: {
    tab: "pb.tabGroups", one: "item.priceGroup", tip: "itemList.groupTip",
    add: "itemList.addGroup", addTitle: "itemList.addGroupTitle",
    name: "itemList.groupName", none: "itemList.noGroups",
    noneBody: "itemList.noGroupsBody",
    loadFailed: "itemList.groupsFailed",
    deleteBody: "itemList.deleteGroupBody",
    change: "itemList.changePrice", gone: "itemList.groupGone",
  },
};

const TAB: Record<ItemListKind, string> = {
  category: "categories", group: "groups",
};

/** The Price book tab that lists them. */
export const listTab = (kind: ItemListKind) => `/price-book?tab=${TAB[kind]}`;

/** One category's or price group's own page. */
export const listPage = (kind: ItemListKind, id: number) =>
  `/price-book/${TAB[kind]}/${id}`;

/** The price its items share; null for a category or an empty group. */
export const listPrice = (row: ItemListRow | null): number | null =>
  row != null && "price" in row ? row.price : null;

/** The list of this kind an item is in now. */
export const listOf = (kind: ItemListKind, item: PriceBookItem) =>
  kind === "category"
    ? { id: item.category_id, name: item.category_name }
    : { id: item.price_group_id, name: item.price_group_name };

/** Opens the item page with this list picked, and back here after. */
export function arrivalFrom(
  kind: ItemListKind, row: ItemListRow,
): ItemArrival {
  return {
    back: listPage(kind, row.id),
    start: kind === "category"
      ? { categoryId: String(row.id) }
      : { priceGroupId: String(row.id), price: listPrice(row) ?? 0 },
  };
}
