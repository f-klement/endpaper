/** One labelled input of the reset page's two forms. */
export default function Field({
  id,
  label,
  hint,
  value,
  onChange,
  type = "text",
  autoComplete,
}: {
  id: string;
  label: string;
  hint?: string;
  value: string;
  onChange: (value: string) => void;
  type?: "text" | "password";
  autoComplete: string;
}) {
  return (
    <div className="space-y-1">
      <label
        htmlFor={id}
        className="block text-xs font-medium text-paper-600 dark:text-paper-300"
      >
        {label}
      </label>
      <input
        id={id}
        type={type}
        autoComplete={autoComplete}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="w-full px-3 py-2.5 rounded-lg border border-paper-200 text-sm dark:border-paper-700"
      />
      {hint && (
        <p className="text-xs text-paper-600 dark:text-paper-400">{hint}</p>
      )}
    </div>
  );
}
