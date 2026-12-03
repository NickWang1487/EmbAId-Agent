"use client";

import type { ReactNode } from "react";

import type { Locale } from "@/lib/i18n";

import { formatSourceError } from "./crawl-error-messages";
import styles from "./source-status.module.css";

export function SourceStatus({
  status,
  lastError,
  locale,
  children,
}: {
  status: string;
  lastError: string | null;
  locale: Locale;
  children: ReactNode;
}) {
  return (
    <div className={styles.status}>
      {children}
      {status === "failed" && lastError ? (
        <p className={styles.error}>{formatSourceError(lastError, locale)}</p>
      ) : null}
    </div>
  );
}
