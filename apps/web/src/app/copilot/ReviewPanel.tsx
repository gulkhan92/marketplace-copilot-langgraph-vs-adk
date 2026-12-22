import { useQuery } from "@tanstack/react-query";
import { Badge } from "@/components/ui/badge";
import { Sheet, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/lib/auth";
import { formatDateTime, prettyCategory } from "../format";
import type { ReviewDetail } from "./api";

const LANG: Record<string, string> = { pt: "Portuguese", en: "English" };

/** A cited review in a side panel: the original text with its score, language, topic and sentiment. */
export function ReviewPanel({ reviewId, onClose }: { reviewId: number | null; onClose: () => void }) {
  const { api, user, can } = useAuth();
  const allowed = can("reviews:search");
  const review = useQuery({
    queryKey: ["review", user?.user_id, reviewId],
    queryFn: () => api<ReviewDetail>(`/api/v1/reviews/${reviewId}`),
    enabled: reviewId !== null && allowed,
    staleTime: 10 * 60_000,
    retry: false,
  });
  return (
    <Sheet open={reviewId !== null} onOpenChange={(open) => !open && onClose()}>
      <SheetContent className="w-[min(32rem,100%)]">
        <SheetTitle className="text-h4">Review {reviewId}</SheetTitle>
        <SheetDescription className="sr-only">The full text of a review cited in the answer</SheetDescription>
        <div className="mt-4 grid gap-3" aria-live="polite">
          {!allowed ? <p role="alert" className="text-muted-foreground">Your role cannot open the full review. The cited excerpt is shown in the answer.</p> : null}
          {allowed && review.isPending ? <Skeleton className="h-32 w-full" /> : null}
          {review.isError ? <p role="alert" className="text-danger">This review is not available to you.</p> : null}
          {review.data ? (
            <>
              <div className="flex flex-wrap items-center gap-2 text-caption text-muted-foreground">
                <span className="num font-semibold text-foreground" aria-label={`${review.data.score} out of 5 stars`}>{"★".repeat(review.data.score)}</span>
                {review.data.sentiment ? <Badge variant={review.data.sentiment === "positive" ? "success" : review.data.sentiment === "negative" ? "danger" : "neutral"}>{review.data.sentiment}</Badge> : null}
                {review.data.topic ? <Badge variant="accent">{review.data.topic}</Badge> : null}
                <span>{LANG[review.data.language] ?? review.data.language}</span>
                {review.data.category ? <span>{prettyCategory(review.data.category)}</span> : null}
                {review.data.state ? <span>{review.data.state}</span> : null}
                <span>{formatDateTime(review.data.created_at)}</span>
              </div>
              {review.data.title ? <p className="font-semibold">{review.data.title}</p> : null}
              <p lang={review.data.language} className="whitespace-pre-line rounded-md bg-muted p-3 text-[0.9375rem]">{review.data.text}</p>
              <p className="text-caption text-muted-foreground">Original text. Open the Reviews page to translate it.</p>
            </>
          ) : null}
        </div>
      </SheetContent>
    </Sheet>
  );
}
