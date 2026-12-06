interface Props {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: string;
  description?: string;
  accentColor?: "accent" | "emerald" | "amber";
}

export function ToggleSwitch({
  checked,
  onChange,
  label,
  description,
  accentColor = "accent",
}: Props) {
  const trackBg = checked
    ? accentColor === "emerald"
      ? "bg-emerald-500"
      : accentColor === "amber"
      ? "bg-amber-500"
      : "bar-accent"
    : "bg-current/20";

  return (
    <label className="group flex items-center justify-between gap-3 cursor-pointer select-none">
      <div className="min-w-0 flex-1">
        <div className="text-xs font-bold leading-snug group-hover:opacity-100 transition-opacity">
          {label}
        </div>
        {description && (
          <div className="text-[11px] opacity-60 leading-snug mt-0.5 truncate">
            {description}
          </div>
        )}
      </div>
      <span className="relative inline-flex items-center shrink-0">
        <input
          type="checkbox"
          checked={checked}
          onChange={(e) => onChange(e.target.checked)}
          className="sr-only peer"
        />
        <span
          aria-hidden="true"
          className={`w-10 h-5.5 rounded-full p-0.5 flex items-center toggle-track peer-focus-visible:ring-2 peer-focus-visible:ring-[var(--color-ring)] ${trackBg}`}
          style={{ height: "22px" }}
        >
          <span
            className={`w-[18px] h-[18px] rounded-full bg-white shadow-sm toggle-thumb ${
              checked ? "-translate-x-[18px]" : "translate-x-0"
            }`}
          />
        </span>
      </span>
    </label>
  );
}
