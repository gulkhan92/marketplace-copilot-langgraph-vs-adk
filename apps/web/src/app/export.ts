/** Chart downloads: PNG from the rendered SVG, CSV from the data behind the chart. */

const FORMULA_PREFIX = /^[=+\-@\t\r]/;

/** Neutralizes spreadsheet formula injection in text cells (the server export does the same). */
export const safeCell = (value: unknown): string => {
  if (value === null || value === undefined) return "";
  const text = typeof value === "number" ? String(value) : String(value);
  return typeof value === "string" && FORMULA_PREFIX.test(text) ? `'${text}` : text;
};

const quote = (cell: string) => (/[",\n\r]/.test(cell) ? `"${cell.replace(/"/g, '""')}"` : cell);

export function toCsv(columns: string[], rows: Record<string, unknown>[]): string {
  const lines = [columns.map(quote).join(",")];
  for (const row of rows) lines.push(columns.map((c) => quote(safeCell(row[c]))).join(","));
  return `${lines.join("\n")}\n`;
}

export function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1_000);
}

export const downloadCsv = (filename: string, columns: string[], rows: Record<string, unknown>[]) =>
  downloadBlob(new Blob([toCsv(columns, rows)], { type: "text/csv;charset=utf-8" }), filename);

/** A file name safe on every system: lowercase words joined by dashes, with the date. */
export function fileName(title: string, extension: "png" | "csv" | "md", date = new Date()): string {
  const slug = title.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60) || "chart";
  return `${slug}-${date.toISOString().slice(0, 10)}.${extension}`;
}

/** Serializes an SVG element with its size and a solid background, ready to draw on a canvas. */
export function svgMarkup(svg: SVGSVGElement, background: string): { markup: string; width: number; height: number } {
  const box = svg.getBoundingClientRect();
  const width = Math.max(1, Math.round(box.width || Number(svg.getAttribute("width")) || 600));
  const height = Math.max(1, Math.round(box.height || Number(svg.getAttribute("height")) || 360));
  const clone = svg.cloneNode(true) as SVGSVGElement;
  clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  clone.setAttribute("width", String(width));
  clone.setAttribute("height", String(height));
  clone.setAttribute("viewBox", `0 0 ${width} ${height}`);
  const fill = document.createElementNS("http://www.w3.org/2000/svg", "rect");
  fill.setAttribute("width", "100%");
  fill.setAttribute("height", "100%");
  fill.setAttribute("fill", background);
  clone.insertBefore(fill, clone.firstChild);
  return { markup: new XMLSerializer().serializeToString(clone), width, height };
}

export async function svgToPng(svg: SVGSVGElement, background: string, scale = 2): Promise<Blob> {
  const { markup, width, height } = svgMarkup(svg, background);
  // A data URL, not a blob URL: the Content Security Policy allows images from data: and not from blob:.
  const url = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(markup)}`;
  const image = new Image();
  image.decoding = "sync";
  await new Promise<void>((resolve, reject) => {
    // Never leave the person waiting in silence: a browser that cannot decode the image reports it.
    const timer = setTimeout(() => reject(new Error("The image took too long to create. Try again.")), 8_000);
    image.onload = () => (clearTimeout(timer), resolve());
    image.onerror = () => (clearTimeout(timer), reject(new Error("The chart could not be rendered as an image.")));
    image.src = url;
  });
  const canvas = document.createElement("canvas");
  canvas.width = width * scale;
  canvas.height = height * scale;
  const context = canvas.getContext("2d");
  if (!context) throw new Error("This browser cannot create an image.");
  context.scale(scale, scale);
  context.drawImage(image, 0, 0, width, height);
  return await new Promise<Blob>((resolve, reject) => canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("The image is empty."))), "image/png"));
}
