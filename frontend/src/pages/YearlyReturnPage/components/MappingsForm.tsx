import {
  DbsCategory,
  type StatisticsReturnCollectionOut,
} from "../../../api/generated/model";
import { ErrorState, Spinner } from "../../../components";
import { useTranslation } from "../../../i18n";
import { useReturnMappings } from "../hooks";

/**
 * What the return sorts the stock by, set once: whether each collection holds
 * children's and youth books, the one category the 2025 form counts (owner,
 * Q345), and the shelf locations that are closed stacks, which count apart
 * from the open shelves. The server keeps the four categories, so a later
 * edition can ask again; a collection stored under another reads as not
 * children's.
 */
export default function MappingsForm() {
  const { t } = useTranslation();
  const {
    mappings,
    isLoading,
    error,
    mapCollection,
    markPlace,
    refused,
    isSaving,
  } = useReturnMappings();
  if (isLoading) return <Spinner label={t("yearlyReturn.mappings.loading")} />;
  if (error || !mappings) {
    return (
      <ErrorState
        error={error}
        fallback={t("yearlyReturn.mappings.couldNotLoad")}
      />
    );
  }
  return (
    <section className="flex flex-col gap-3 text-sm print:hidden">
      <h2 className="font-medium">{t("yearlyReturn.mappings.title")}</h2>
      <p className="text-paper-600 dark:text-paper-400">
        {t("yearlyReturn.mappings.hint")}
      </p>
      {refused ? (
        <ErrorState
          error={refused}
          fallback={t("yearlyReturn.mappings.refused")}
        />
      ) : null}
      <fieldset className="flex flex-col gap-1">
        <legend className="font-medium">
          {t("yearlyReturn.mappings.collections")}
        </legend>
        {mappings.collections.length === 0 ? (
          <p>{t("yearlyReturn.mappings.noCollections")}</p>
        ) : (
          mappings.collections.map((collection) => (
            <CollectionChoice
              key={collection.id}
              collection={collection}
              disabled={isSaving}
              onChoose={(children) =>
                mapCollection(
                  collection.id,
                  children ? DbsCategory.children : null,
                )
              }
            />
          ))
        )}
      </fieldset>
      <fieldset className="flex flex-col gap-1">
        <legend className="font-medium">
          {t("yearlyReturn.mappings.places")}
        </legend>
        {mappings.places.length === 0 ? (
          <p>{t("yearlyReturn.mappings.noPlaces")}</p>
        ) : (
          mappings.places.map((place) => (
            <label key={place.key} className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={place.closed}
                disabled={isSaving}
                onChange={(event) => markPlace(place.key, event.target.checked)}
              />
              {t("yearlyReturn.mappings.place", {
                place: place.key,
                copies: place.copies,
              })}
            </label>
          ))
        )}
      </fieldset>
    </section>
  );
}

/** The three answers a collection reads: unmarked, children's, or not. */
const UNMARKED = "unmarked";
const CHILDREN = "children";
const NOT_CHILDREN = "not";

/**
 * Children's and youth books or not, for one collection. **A collection
 * nobody has marked reads "not marked yet"**, which the return reads as
 * partial (owner, Q346). It cannot be chosen: no write makes an answered
 * collection unanswered again.
 */
function CollectionChoice({
  collection,
  disabled,
  onChoose,
}: {
  collection: StatisticsReturnCollectionOut;
  disabled: boolean;
  onChoose: (children: boolean) => void;
}) {
  const { t } = useTranslation();
  const id = `return-collection-${collection.id}`;
  return (
    <div className="flex items-center gap-2">
      <select
        id={id}
        className="field w-auto"
        value={choiceOf(collection)}
        disabled={disabled}
        onChange={(event) => onChoose(event.target.value === CHILDREN)}
      >
        {collection.marked ? null : (
          <option value={UNMARKED} disabled>
            {t("yearlyReturn.mappings.unmarked")}
          </option>
        )}
        <option value={CHILDREN}>{t("yearlyReturn.mappings.children")}</option>
        <option value={NOT_CHILDREN}>
          {t("yearlyReturn.mappings.notChildren")}
        </option>
      </select>
      <label htmlFor={id}>{collection.name}</label>
    </div>
  );
}

/** The option a collection reads: a category other than children's is "not". */
function choiceOf(collection: StatisticsReturnCollectionOut): string {
  if (!collection.marked) return UNMARKED;
  return collection.category === DbsCategory.children ? CHILDREN : NOT_CHILDREN;
}
