/** A line diff for the comparison view: longest common subsequence of the lines of two texts. */
export type DiffLine = { kind: "same" | "added" | "removed"; text: string };

export function diffLines(a: string, b: string): DiffLine[] {
  const x = a.split("\n");
  const y = b.split("\n");
  const table: number[][] = Array.from({ length: x.length + 1 }, () => new Array<number>(y.length + 1).fill(0));
  for (let i = x.length - 1; i >= 0; i--)
    for (let j = y.length - 1; j >= 0; j--) table[i]![j] = x[i] === y[j] ? table[i + 1]![j + 1]! + 1 : Math.max(table[i + 1]![j]!, table[i]![j + 1]!);
  const out: DiffLine[] = [];
  let i = 0;
  let j = 0;
  while (i < x.length && j < y.length) {
    if (x[i] === y[j]) out.push({ kind: "same", text: x[i++]! }), j++;
    else if (table[i + 1]![j]! >= table[i]![j + 1]!) out.push({ kind: "removed", text: x[i++]! });
    else out.push({ kind: "added", text: y[j++]! });
  }
  while (i < x.length) out.push({ kind: "removed", text: x[i++]! });
  while (j < y.length) out.push({ kind: "added", text: y[j++]! });
  return out;
}

export const identical = (lines: DiffLine[]) => lines.every((l) => l.kind === "same");

/** Plan differences: the workers each framework chose, in order. */
export function planDifference(a: string[], b: string[]): { same: boolean; onlyA: string[]; onlyB: string[] } {
  const onlyA = a.filter((w) => !b.includes(w));
  const onlyB = b.filter((w) => !a.includes(w));
  return { same: a.length === b.length && a.every((w, i) => w === b[i]), onlyA, onlyB };
}
