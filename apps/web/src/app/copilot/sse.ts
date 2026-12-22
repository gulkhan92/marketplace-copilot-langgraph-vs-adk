/** Server sent events over fetch (EventSource cannot send an Authorization header or a POST body). */

export type SseEvent = { event: string; data: unknown };

/**
 * An incremental parser. Chunks can end anywhere, so the unfinished tail is kept until the rest
 * arrives. An event is `event: name` plus `data:` lines, ended by a blank line; comments (": ...")
 * and unknown fields are ignored.
 */
export class SseParser {
  private buffer = "";

  push(chunk: string): SseEvent[] {
    this.buffer += chunk.replace(/\r\n?/g, "\n");
    const events: SseEvent[] = [];
    let end: number;
    while ((end = this.buffer.indexOf("\n\n")) >= 0) {
      const block = this.buffer.slice(0, end);
      this.buffer = this.buffer.slice(end + 2);
      const parsed = parseBlock(block);
      if (parsed) events.push(parsed);
    }
    return events;
  }

  /** What is left when the stream ends. A non-empty rest means the connection was cut mid-event. */
  get pending(): string {
    return this.buffer.trim();
  }
}

function parseBlock(block: string): SseEvent | null {
  let event = "message";
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (!line || line.startsWith(":")) continue;
    const colon = line.indexOf(":");
    const field = colon < 0 ? line : line.slice(0, colon);
    const value = colon < 0 ? "" : line.slice(colon + 1).replace(/^ /, "");
    if (field === "event") event = value;
    else if (field === "data") data.push(value);
  }
  if (!data.length) return null;
  try {
    return { event, data: JSON.parse(data.join("\n")) };
  } catch {
    return { event: "malformed", data: data.join("\n").slice(0, 200) };
  }
}

export class StreamError extends Error {
  constructor(
    message: string,
    public readonly kind: "http" | "network" | "cut",
    public readonly status?: number,
    public readonly retryAfter?: number,
  ) {
    super(message);
    this.name = "StreamError";
  }
}

/**
 * Reads a response body as events. Resolves when the stream ends cleanly, and throws a StreamError when the
 * request is refused, the network fails, or the stream is cut in the middle of an event. An abort
 * (the caller's signal) ends the read quietly.
 */
export async function readEvents(response: Response, onEvent: (event: SseEvent) => void, signal?: AbortSignal): Promise<void> {
  if (!response.ok) {
    let detail = "The request failed.";
    try {
      const problem = (await response.json()) as { detail?: string; title?: string };
      detail = problem.detail ?? problem.title ?? detail;
    } catch {
      /* not a problem document */
    }
    const retry = Number(response.headers.get("Retry-After"));
    throw new StreamError(detail, "http", response.status, Number.isFinite(retry) && retry > 0 ? retry : undefined);
  }
  if (!response.body) throw new StreamError("The server sent no stream.", "network");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  const parser = new SseParser();
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      for (const event of parser.push(decoder.decode(value, { stream: true }))) onEvent(event);
    }
  } catch (error) {
    if (signal?.aborted) return;
    throw new StreamError(error instanceof Error ? error.message : "The connection was lost.", "network");
  }
  if (parser.pending) throw new StreamError("The connection was cut in the middle of an event.", "cut");
}
