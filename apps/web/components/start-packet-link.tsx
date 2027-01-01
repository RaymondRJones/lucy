"use client";

import Link from "next/link";
import type { ReactNode } from "react";

import { clearSavedCaseId } from "@/lib/case-storage";

// The prescreen reopens the saved case, so starting a new packet forgets which one that was.
export function StartPacketLink({ className, children }: { className: string; children: ReactNode }) {
  return (
    <Link href="/prescreen" onClick={clearSavedCaseId} className={className}>
      {children}
    </Link>
  );
}
