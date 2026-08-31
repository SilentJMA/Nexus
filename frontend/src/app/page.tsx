"use client";

import { useRouter } from "next/navigation";
import SearchBar from "@/components/SearchBar";

export default function Home() {
  const router = useRouter();

  const handleSearch = (query: string) => {
    const params = new URLSearchParams({ q: query });
    router.push(`/query?${params.toString()}`);
  };

  return (
    <div className="flex min-h-[calc(100vh-3.5rem)] flex-col items-center justify-center px-4">
      <div className="mb-8 text-center">
        <h1 className="mb-2 text-3xl font-bold tracking-tight text-gray-900 dark:text-gray-100">
          Ask your knowledge base
        </h1>
        <p className="text-sm text-gray-500 dark:text-gray-400">
          Search across Slack, code, wikis, and documents
        </p>
      </div>
      <SearchBar onSubmit={handleSearch} />
    </div>
  );
}
