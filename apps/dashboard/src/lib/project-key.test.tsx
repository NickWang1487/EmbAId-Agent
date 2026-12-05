import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { useProjectKey } from "./project-key";

function EmbedDeployer({ projectId }: { projectId: string }) {
    const { setKey, clearKey } = useProjectKey(projectId, "embed");
    return (
        <div>
            <button type="button" onClick={() => setKey("  emb_live_123  ")}>
                Deploy
            </button>
            <button type="button" onClick={() => clearKey()}>
                Clear
            </button>
        </div>
    );
}

function BotStatus({ projectId }: { projectId: string }) {
    const { key } = useProjectKey(projectId, "embed");
    return <div>{key ? `Unlocked:${key}` : "Locked"}</div>;
}

describe("useProjectKey", () => {
    it("syncs deployed and cleared keys immediately across components", () => {
        window.localStorage.clear();

        render(
            <>
                <EmbedDeployer projectId="proj_1" />
                <BotStatus projectId="proj_1" />
            </>,
        );

        expect(screen.getByText("Locked")).toBeInTheDocument();

        fireEvent.click(screen.getByRole("button", { name: "Deploy" }));
        expect(screen.getByText("Unlocked:emb_live_123")).toBeInTheDocument();

        fireEvent.click(screen.getByRole("button", { name: "Clear" }));
        expect(screen.getByText("Locked")).toBeInTheDocument();
    });
});