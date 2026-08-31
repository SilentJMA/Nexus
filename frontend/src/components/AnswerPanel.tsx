"use client";

interface AnswerPanelProps {
  answer: string;
  isLoading: boolean;
  error?: string | null;
}

function LoadingSkeleton() {
  return (
    <div className="animate-pulse space-y-3">
      <div className="h-4 w-3/4 rounded bg-gray-200 dark:bg-gray-700" />
      <div className="h-4 w-full rounded bg-gray-200 dark:bg-gray-700" />
      <div className="h-4 w-5/6 rounded bg-gray-200 dark:bg-gray-700" />
      <div className="h-4 w-2/3 rounded bg-gray-200 dark:bg-gray-700" />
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
      <div className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700 dark:border-red-800 dark:bg-red-900/20 dark:text-red-400">
        {error}
      </div>
    );
  }

  if (isLoading && !answer) {
    return (
      <div className="rounded-lg border border-gray-200 bg-white p-6 dark:border-gray-700 dark:bg-gray-800">
        <LoadingSkeleton />
      </div>
    );
  }

  if (!answer) {
    return null;
  }

  return (
    <div className="rounded-lg border border-gray-200 bg-white p-6 dark:border-gray-700 dark:bg-gray-800">
      <div className="prose prose-sm max-w-none dark:prose-invert">
        {answer.split("\n").map((paragraph, i) => (
          <p key={i} className="mb-2 last:mb-0 text-gray-800 dark:text-gray-200">
            {paragraph}
          </p>
        ))}
        {isLoading && (
          <span className="inline-block h-4 w-1.5 animate-pulse bg-blue-500 align-middle" />
        )}
      </div>
    </div>
  );
}
