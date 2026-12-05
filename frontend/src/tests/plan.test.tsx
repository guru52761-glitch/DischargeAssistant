import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

vi.mock("../auth/AuthContext", () => ({
  useAuth: () => ({ profile: { voice_enabled: false }, user: null, loading: false }),
  AuthProvider: ({ children }: { children: React.ReactNode }) => children,
  homeForRole: () => "/app",
}));

// Mock the API layer so tests never touch the network.
vi.mock("../api/endpoints", () => ({
  docsApi: {
    status: vi.fn().mockResolvedValue({
      id: "doc-1",
      status: "needs_review",
      page_count: 1,
      open_flags: 1,
      item_count: 4,
      verified_count: 3,
    }),
    plan: vi.fn().mockResolvedValue({
      document: {
        id: "doc-1",
        filename: "synthetic.pdf",
        status: "needs_review",
        page_count: 1,
        hospital: "Demo Hospital",
      },
      warning_signs: [
        {
          id: "w1",
          type: "warning_sign",
          text: "Call 108 if you notice severe bleeding.",
          status: "verified",
          confidence: 1,
          source: { page_number: 1, char_start: 0, char_end: 20, quoted_text: "Call 108 if you notice severe bleeding." },
          medication: null,
          follow_up: null,
          flags: [],
        },
      ],
      today_schedule: [
        { time: "08:00", slot: "morning", item_id: "m1", name: "Paracetamol", dose: "1 tablet", text: "Paracetamol 500 mg, twice a day.", rule: "named:BD" },
      ],
      medications: [
        {
          id: "m1",
          type: "medication",
          text: "Paracetamol 500 mg, take 1 tablet, twice a day, for 5 days.",
          status: "verified",
          confidence: 1,
          source: { page_number: 1, char_start: 10, char_end: 40, quoted_text: "Paracetamol 500 mg BD" },
          medication: {
            name: "Paracetamol",
            strength: "500 mg",
            dose: "1 tablet",
            frequency_text: "BD",
            frequency_code: "BD",
            duration_text: "for 5 days",
            with_food: true,
            schedule: [{ time: "08:00", slot: "morning", rule: "named:BD" }],
          },
          follow_up: null,
          flags: [],
        },
      ],
      follow_ups: [],
      precautions: [],
      diet: [],
      activity: [],
      summary: [],
      unclear: [{ id: "u1", type: "medication", label: "Details for ORS are unclear", flags: [] }],
      open_flags: [],
      disclaimer: "This assistant explains your discharge document. It does not replace your doctor.",
    }),
    page: vi.fn().mockResolvedValue({
      page_number: 1,
      extraction_method: "pymupdf_text",
      mean_confidence: null,
      text: "Paracetamol 500 mg BD",
      words: [],
      image_data_url: null,
    }),
    impact: vi.fn().mockResolvedValue({
      total_items: 4,
      verified_items: 3,
      traceable_items: 4,
      open_flags: 1,
      jargon_terms: ["BD"],
      jargon_count: 1,
      medication: { medications: 1, fields_filled_percent: 100 },
      simplification_coverage: 100,
    }),
  },
  voiceApi: { start: vi.fn(), end: vi.fn(), saveTranscript: vi.fn() },
  authApi: { grantConsent: vi.fn() },
  chatApi: { ask: vi.fn(), history: vi.fn().mockResolvedValue([]) },
  pushApi: {},
}));

import { PlanPage } from "../features/dashboard/PlanPage";

describe("PlanPage", () => {
  it("shows warning signs first and unclear items without guessing", async () => {
    render(
      <MemoryRouter initialEntries={["/app/documents/doc-1"]}>
        <PlanPage />
      </MemoryRouter>,
    );

    const warning = await screen.findByText(/When to get help/i);
    expect(warning).toBeInTheDocument();
    expect(screen.getByText(/Call 108 if you notice severe bleeding/i)).toBeInTheDocument();

    // unclear items are labelled, never filled in
    expect(await screen.findByText(/A few details are unclear/i)).toBeInTheDocument();
    expect(screen.getByText(/Details for ORS are unclear/i)).toBeInTheDocument();

    // today's schedule shows the mapped time, and the disclaimer is present
    expect((await screen.findAllByText("08:00")).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/does not replace your doctor/i).length).toBeGreaterThan(0);
  });
});
