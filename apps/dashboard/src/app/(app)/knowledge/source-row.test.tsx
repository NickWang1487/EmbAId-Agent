import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { SourceRow } from "./page";
import type { Source } from "@/lib/api/types";

describe("SourceRow crawl failures", () => {
  it("shows the failed status and saved crawl reason", () => {
    const source: Source = {
      id: "src_test",
      project_id: "prj_test",
      type: "url_crawl",
      config: { url: "https://example.test" },
      schedule: null,
      status: "failed",
      last_run_at: null,
      last_error: "The website returned 403 Forbidden.",
      created_at: "2026-01-01T00:00:00Z",
    };
    const t = ((key: string) => {
      const labels: Record<string, string> = {
        "knowledge.statusFailed": "Failed",
        "knowledge.sourceTypeUrlCrawl": "Web crawl",
        "knowledge.subpageCount": "Subpages",
        "knowledge.reindex": "Reindex",
        "common.delete": "Delete",
      };
      return labels[key] ?? key;
    }) as Parameters<typeof SourceRow>[0]["t"];

    render(
      <table>
        <tbody>
          <SourceRow
            source={source}
            childDocs={[]}
            expanded={false}
            busy={false}
            locale="en"
            t={t}
            onToggleExpand={vi.fn()}
            onReindex={vi.fn()}
            onDelete={vi.fn()}
          />
        </tbody>
      </table>,
    );

    expect(screen.getByText("Failed")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("403 Forbidden");
  });
});
