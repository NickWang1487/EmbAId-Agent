import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { OnboardingBar } from "./onboarding-bar";
import { I18nProvider } from "@/lib/i18n";

vi.mock("next/navigation", () => ({
    usePathname: () => "/",
}));

vi.mock("@/lib/launch", () => ({
    useLaunchStatus: () => ({
        data: {
            hasDocuments: true,
            indexed: true,
            tested: false,
            customized: true,
            hasKey: true,
            hasOrigins: true,
            live: false,
            liveAt: null,
        },
        reload: vi.fn(),
    }),
}));

describe("OnboardingBar", () => {
    it("guides users to /embed instead of /playground for the test step", () => {
        window.localStorage.setItem("embaid.locale", "zh-TW");

        render(
            <I18nProvider>
                <OnboardingBar projectId="proj_test" />
            </I18nProvider>,
        );

        // 1. 預設收合狀態下的「下一步」連結應指向 /embed
        const nextLink = screen.getByRole("link", { name: /下一步\s*試答驗證/ });
        expect(nextLink).toHaveAttribute("href", "/embed");

        // 2. 點擊「全部步驟」展開後，該步驟的完整 CTA 連結也應指向 /embed
        fireEvent.click(screen.getByRole("button", { name: "全部步驟" }));
        const expandedTestLink = screen.getByRole("link", { name: /部署並用右下角機器人測試/ });
        expect(expandedTestLink).toHaveAttribute("href", "/embed");
        expect(screen.queryByRole("link", { name: /playground/i })).not.toBeInTheDocument();
    });
});