import { vi } from "vitest";

/** jsdom has no layout, so charts are replaced by a stub that exposes its label and option. */
vi.mock("@/components/charts/Chart", () => ({
  default: ({ label, option }: { label: string; option: object }) => (
    <div role="img" aria-label={label} data-option={JSON.stringify(option).slice(0, 40)} />
  ),
}));

vi.mock("@/app/charts/AppChart", () => ({
  default: ({ label, option, onEvents }: { label: string; option: object; onEvents?: Record<string, (p: unknown) => void> }) => (
    <div role="img" aria-label={label} data-testid="app-chart" data-option={JSON.stringify(option).slice(0, 60)} onClick={() => onEvents?.click?.({ dataIndex: 0 })} />
  ),
}));
