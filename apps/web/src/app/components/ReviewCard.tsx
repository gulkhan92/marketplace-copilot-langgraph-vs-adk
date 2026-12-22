import { useMutation } from "@tanstack/react-query";
import { Languages } from "lucide-react";
import { Fragment } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatDateTime, prettyCategory } from "../format";
import type { ReviewHit, Translation } from "../types";

/** Renders the API's highlight markers (U+27E6 and U+27E7) as <mark>, without ever inserting HTML. */
export function Highlighted({ text }: { text: string }) {
  const parts = text.split(/(⟦[^⟧]*⟧)/);
  return (
    <>
      {parts.map((part, i) =>
        part.startsWith("⟦") ? (
          <mark key={i} className="rounded bg-warning-soft px-0.5 font-semibold text-warning">
            {part.slice(1, -1)}
          </mark>
        ) : (
          <Fragment key={i}>{part}</Fragment>
        ),
      )}
    </>
  );
}

const SENTIMENT = { positive: "success", negative: "danger", neutral: "neutral" } as const;
const LANG = { pt: "Portuguese", en: "English" } as Record<string, string>;

export function ReviewCard({ review }: { review: ReviewHit }) {
  const { api } = useAuth();
  const target = review.language === "en" ? "pt" : "en";
  const translate = useMutation({
    mutationFn: () => api<Translation>(`/api/v1/reviews/${review.id}/translate`, { method: "POST", body: JSON.stringify({ target }) }),
  });
  const failure = translate.error instanceof ApiError ? (translate.error.status === 503 ? "Translation is not available right now." : translate.error.status === 429 ? "Too many translations. Wait a moment." : translate.error.message) : translate.error ? "The translation failed." : null;
  return (
    <li className="grid gap-2 rounded-lg border border-border bg-card p-4" data-testid="review-card">
      <div className="flex flex-wrap items-center gap-2 text-caption text-muted-foreground">
        <span className="num font-semibold text-foreground" aria-label={`${review.score} out of 5 stars`}>
          {"★".repeat(review.score)}
          <span aria-hidden="true" className="text-border">{"★".repeat(5 - review.score)}</span>
        </span>
        {review.sentiment ? <Badge variant={SENTIMENT[review.sentiment as keyof typeof SENTIMENT] ?? "neutral"}>{review.sentiment}</Badge> : null}
        {review.topic ? <Badge variant="accent">{review.topic}</Badge> : null}
        <span>{LANG[review.language] ?? review.language}</span>
        {review.state ? <span>{review.state}</span> : null}
        {review.category ? <span>{prettyCategory(review.category)}</span> : null}
        <span>{formatDateTime(review.created_at)}</span>
      </div>
      <p lang={review.language} className="whitespace-pre-line text-[0.9375rem]">
        {review.highlight ? <Highlighted text={review.highlight} /> : review.text}
      </p>
      {translate.data ? (
        <blockquote className="rounded-md border-l-4 border-accent bg-muted p-3 text-sm" lang={translate.data.target_language}>
          <p>{translate.data.text}</p>
          <footer className="mt-1 text-caption text-muted-foreground">Machine translated to {LANG[translate.data.target_language]} by {translate.data.model}. It may contain mistakes; the original text above is the review.</footer>
        </blockquote>
      ) : (
        <div>
          <Button variant="ghost" size="sm" onClick={() => translate.mutate()} disabled={translate.isPending}>
            <Languages /> {translate.isPending ? "Translating..." : `Translate to ${LANG[target]}`}
          </Button>
          {failure ? <span role="alert" className="ml-2 text-sm text-danger">{failure}</span> : null}
        </div>
      )}
    </li>
  );
}
