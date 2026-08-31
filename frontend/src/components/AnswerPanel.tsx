"use client";

interface AnswerPanelProps {
  answer: string;
  isLoading: boolean;
  error?: string | null;
}

function LoadingSkeleton() {
  return (
    <div className="animate-pulse space-y-3">
      <div className="h-4 w-3/4 rounded bg-secondary" />
      <div className="h-4 w-full rounded bg-secondary" />
      <div className="h-4 w-5/6 rounded bg-secondary" />
      <div className="h-4 w-2/3 rounded bg-secondary" />
    </div>
  );
}

export default function AnswerPanel({
  answer,
  isLoading,
  error,
}: AnswerPanelProps) {
  if (error) {
    return (
      <div className="rounded-xl border border-destructive/30 bg-destructive/5 p-4 text-sm text-destructive">
        {error}
      </div>
    );
  }

  if (isLoading && !answer) {
    return (
      <div className="rounded-xl border border-border bg-card p-6">
        <LoadingSkeleton />
      </div>
    );
  }

  if (!answer) {
    return null;
  }

  return (
    <div className="rounded-xl border border-border bg-card p-6">
      <div className="max-w-none space-y-2 text-sm leading-relaxed text-card-foreground">
        {answer.split("\n").map((paragraph, i) => (
          <p key={i} className="last:mb-0">
            {paragraph}
          </p>
        ))}
        {isLoading && (
          <span className="inline-block h-4 w-1.5 animate-pulse bg-primary align-middle" />
        )}
      </div>
    </div>
  );
}
