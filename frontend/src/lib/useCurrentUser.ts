"use client";

import { useEffect, useState } from "react";
import { fetchMe, type CurrentUser } from "@/lib/api";

// One /api/me request per page load, shared by every component that asks.
let pending: Promise<CurrentUser | null> | null = null;

/**
 * The signed-in user and what the UI should offer them. Write controls stay
 * visible until we positively know the user is a viewer (and when there is no
 * user, e.g. the mock-data dev mode) -- the API enforces roles either way.
 */
export function useCurrentUser() {
  const [me, setMe] = useState<CurrentUser | null | undefined>(undefined);
  useEffect(() => {
    let alive = true;
    pending ??= fetchMe();
    pending.then((u) => {
      if (!u) pending = null; // retry next time rather than caching "signed out"
      if (alive) setMe(u);
    });
    return () => { alive = false; };
  }, []);
  return {
    me,
    isAdmin: me?.role === "admin",
    canWrite: me?.role !== "viewer",
  };
}
