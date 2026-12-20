import { OwnershipStatus, type BookOut } from "../../../api/generated/model";
import { useTranslation } from "../../../i18n";

/**
 * A vendor's licensed ebook, a record set's Book: `licensed` is held by a set's
 * Book and by nothing else, which the server's CHECK holds both ways.
 */
export function isVendorRecord(book: BookOut): boolean {
  return book.ownership === OwnershipStatus.licensed;
}

/**
 * Says the record is a vendor's (owner Q327): a record set's next load
 * overwrites any edit made here, and the ebook is read online through its
 * links, so the page offers no copy, loan, file or ownership for it. Nothing
 * for any other book.
 */
export default function VendorRecordNotice({ book }: { book: BookOut }) {
  const { t } = useTranslation();
  if (!isVendorRecord(book)) return null;
  return (
    <p
      role="note"
      className="text-sm text-amber-800 bg-amber-50 border border-amber-100 rounded-lg px-3 py-2 dark:text-amber-200 dark:bg-amber-950 dark:border-amber-900"
    >
      {t("book.vendorRecord")}
    </p>
  );
}
