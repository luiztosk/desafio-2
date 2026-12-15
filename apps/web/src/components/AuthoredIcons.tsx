// Authored inline SVG subset shared by authored chrome (Plan 70
// vendored-SVG pattern; the lucide-react package stays confined to
// ui/** per Plan 72 Q-D5). Path data below was verified against the
// installed lucide-react 1.91.0 icon nodes (activity.mjs,
// refresh-cw.mjs); only the path data differs between icons.

export function AuthoredIconShell({
  paths,
  fill = "none",
}: {
  paths: readonly string[];
  fill?: string;
}) {
  return (
    <svg
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill={fill}
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {paths.map((d) => (
        <path key={d} d={d} />
      ))}
    </svg>
  );
}

// Traces split toggle icon (lucide "activity" path data, verified
// against the installed package; the brief-draft path was superseded).
export function ActivityIcon() {
  return (
    <AuthoredIconShell
      paths={[
        "M22 12h-2.48a2 2 0 0 0-1.93 1.46l-2.35 8.36a.25.25 0 0 1-.48 0L9.24 2.18a.25.25 0 0 0-.48 0l-2.35 8.36A2 2 0 0 1 4.49 12H2",
      ]}
    />
  );
}

// Circular traces refresh icon (lucide "refresh-cw" path data,
// verified against the installed package).
export function RefreshCwIcon() {
  return (
    <AuthoredIconShell
      paths={[
        "M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8",
        "M21 3v5h-5",
        "M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16",
        "M8 16H3v5",
      ]}
    />
  );
}

// Copy icon (lucide "copy" path data, verified against the installed
// lucide-react 1.91.0 copy.mjs: the rect x8 y8 w14 h14 rx2 expressed
// as the rounded-rect path below, plus the sheet path).
export function CopyIcon() {
  return (
    <AuthoredIconShell
      paths={[
        "M8 10a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H10a2 2 0 0 1-2-2Z",
        "M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2",
      ]}
    />
  );
}

// Star icon (lucide "star" path data, verified against installed
// lucide-react 1.91.0 star.mjs).
export function StarIcon({ filled }: { filled: boolean }) {
  return (
    <AuthoredIconShell
      fill={filled ? "currentColor" : "none"}
      paths={["M11.525 2.295a.53.53 0 0 1 .95 0l2.31 4.679a2.12 2.12 0 0 0 1.595 1.16l5.166.756a.53.53 0 0 1 .294.904l-3.736 3.638a2.12 2.12 0 0 0-.611 1.878l.882 5.14a.53.53 0 0 1-.771.56l-4.618-2.428a2.12 2.12 0 0 0-1.973 0L6.396 21.01a.53.53 0 0 1-.77-.56l.881-5.139a2.12 2.12 0 0 0-.611-1.879L2.16 9.795a.53.53 0 0 1 .294-.906l5.165-.755a2.12 2.12 0 0 0 1.597-1.16z"]}
    />
  );
}
