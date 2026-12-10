"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { readToken } from "../lib/session";

export default function Home() {
  const router = useRouter();

  useEffect(() => {
    router.replace(readToken() ? "/chat" : "/login");
  }, [router]);

  return <main className="shell"><div className="card">Loading…</div></main>;
}
