// The client's words: the English message catalog and the functions that read it.
//   import { t } from "../i18n";
//   t("board.column.count", { count: 3 })   // "3 tasks"
export {
  DURATION,
  fill,
  formatAgo,
  formatDateTime,
  formatList,
  formatNumber,
  formatWhen,
  has,
  idsWithPrefix,
  isoBefore,
  locale,
  t,
  tOr,
  type Params,
} from "./format";
export { catalogs, en, type Locale, type Message, type MessageId, type PluralForms } from "./messages";
