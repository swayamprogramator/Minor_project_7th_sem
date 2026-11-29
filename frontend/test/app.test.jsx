// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import React from "react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { App } from "../src/main.jsx";

const currentUser = { id: 42, full_name: "Alex Morgan", email: "alex@example.test" };
const emptyDashboard = {
  user: currentUser,
  summary: { resume_count: 0, interview_count: 0, completed_interview_count: 0, average_score: null },
  recent_interviews: [],
};
const resume = {
  candidate_id: 11,
  filename: "alex-resume.docx",
  name: "Alex Morgan",
  email: null,
  phone: null,
  skills: ["Python", "React"],
  experience_years: 2,
  experience: ["Research internship at a fictional lab"],
  education: ["Bachelor of Computer Science"],
  projects: ["Student Planner built with Python and React"],
  domain_tags: ["web development"],
  extracted: {
    candidate_name: "Alex Morgan", skills: ["Python", "React"], experience_years: 2,
    experience: ["Research internship at a fictional lab"], education: ["Bachelor of Computer Science"],
    projects: ["Student Planner built with Python and React"], domain_tags: ["web development"],
  },
  edited_fields: [],
};

function jsonResponse(body, status = 200) {
  return { ok: status >= 200 && status < 300, status, json: async () => body };
}

describe("authenticated product screens", () => {
  let signedIn;
  let fetchMock;

  beforeEach(() => {
    signedIn = false;
    window.history.replaceState({}, "", "/login");
    fetchMock = vi.fn(async (input, options = {}) => {
      const path = new URL(String(input), window.location.origin).pathname.replace(/^\/api/, "");
      const method = (options.method || "GET").toUpperCase();
      if (path === "/auth/csrf") return jsonResponse({ csrf_token: "synthetic-csrf-token" });
      if (path === "/auth/me") return signedIn ? jsonResponse(currentUser) : jsonResponse({ detail: "Sign in to continue." }, 401);
      if (path === "/auth/login" && method === "POST") {
        const body = JSON.parse(options.body);
        if (body.password === "wrong-password") return jsonResponse({ detail: "Email or password is incorrect." }, 401);
        signedIn = true;
        return jsonResponse({ user: currentUser, csrf_token: "signed-in-csrf" });
      }
      if (path === "/auth/register" && method === "POST") {
        signedIn = true;
        return jsonResponse({ user: currentUser, csrf_token: "registered-csrf" });
      }
      if (path === "/auth/logout" && method === "POST") { signedIn = false; return jsonResponse({ status: "ok" }); }
      if (path === "/dashboard") return jsonResponse(emptyDashboard);
      if (path === "/resumes") return jsonResponse({ items: [resume], total: 1 });
      if (path === "/resumes/11" && method === "PUT") {
        const body = JSON.parse(options.body);
        return jsonResponse({ ...resume, ...body, extracted: resume.extracted, edited_fields: ["skills"] });
      }
      if (path === "/interviews") return jsonResponse({ items: [{
        session_id: 73, candidate_id: 11, profile_name: "Alex Morgan", resume_name: "alex-resume.docx",
        job_role: "Python Developer", status: "completed", started_at: "2026-02-01T10:00:00Z",
        ended_at: "2026-02-01T11:00:00Z", report_available: true, overall_score: 8.1, question_count: 5,
      }], total: 1, page: 1, page_size: 10 });
      if (path === "/interview/73/report") return jsonResponse({
        id: 90, session_id: 73, overall_score: 8.1, generated_at: "2026-02-01T11:00:00Z",
        summary: { primary_answered_count: 5, primary_question_count: 5, semantic_evaluation_count: 5,
          evaluation_unavailable_count: 0, overall_score: 8.1, dimension_scores: null, question_results: [], follow_up_results: [] },
      });
      if (path === "/interview/73") return jsonResponse({ session_id: 73, candidate_id: 11, status: "completed", questions: [], profile: { skills: ["Python"], projects: [] } });
      return jsonResponse({ detail: `Unhandled test request ${method} ${path}` }, 404);
    });
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

  it("restores auth state and redirects protected pages to login", async () => {
    window.history.replaceState({}, "", "/history");
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Welcome back" })).toBeTruthy();
  });

  it("logs in, sends the CSRF header, and renders the real dashboard empty state", async () => {
    const user = userEvent.setup();
    render(<App />);
    await screen.findByRole("heading", { name: "Welcome back" });
    await user.type(screen.getByLabelText("Email address"), "alex@example.test");
    await user.type(screen.getByLabelText("Password"), "a-long-synthetic-password");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("heading", { name: "Good to see you, Alex" })).toBeTruthy();
    expect(screen.getByText("Your interview history starts here")).toBeTruthy();
    const loginCall = fetchMock.mock.calls.find(([input, options]) => String(input).includes("/auth/login") && options?.method === "POST");
    expect(loginCall?.[1]?.headers.get("X-CSRF-Token")).toBe("synthetic-csrf-token");
  });

  it("validates registration fields before sending account data", async () => {
    const user = userEvent.setup();
    window.history.replaceState({}, "", "/register");
    render(<App />);
    await screen.findByRole("heading", { name: "Create your account" });
    await user.type(screen.getByLabelText("Email address"), "alex@example.test");
    await user.type(screen.getByLabelText("Full name"), "Alex Morgan");
    await user.type(screen.getByLabelText("Password"), "short");
    await user.type(screen.getByLabelText("Confirm password"), "short");
    await user.click(screen.getByRole("button", { name: "Create account" }));
    expect((await screen.findByRole("alert")).textContent).toContain("at least 12 characters");
    expect(fetchMock.mock.calls.some(([input]) => String(input).includes("/auth/register"))).toBe(false);
  });

  it("loads and saves a candidate-corrected resume profile", async () => {
    const user = userEvent.setup();
    signedIn = true;
    window.history.replaceState({}, "", "/resumes");
    render(<App />);
    await screen.findByRole("heading", { name: "My resumes" });
    const skills = await screen.findByLabelText(/Skills/);
    await user.clear(skills);
    await user.type(skills, "Python\nReact\nPostgreSQL");
    await user.click(screen.getByRole("button", { name: "Save profile changes" }));
    expect((await screen.findByRole("status")).textContent).toContain("Profile saved");
    expect(screen.getByText("Corrected", { selector: "span" })).toBeTruthy();
  });

  it("navigates from interview history to the saved report", async () => {
    const user = userEvent.setup();
    signedIn = true;
    window.history.replaceState({}, "", "/history");
    render(<App />);
    await screen.findByRole("heading", { name: "Interview history" });
    await user.click(await screen.findByRole("link", { name: /Report/ }));
    expect(await screen.findByRole("heading", { name: "Interview performance report" })).toBeTruthy();
    expect(await screen.findByText("Overall semantic score: 8.1/10")).toBeTruthy();
  });

  it("shows sanitized API failures instead of blank dashboard content", async () => {
    signedIn = true;
    fetchMock.mockImplementation(async (input) => {
      const path = new URL(String(input), window.location.origin).pathname.replace(/^\/api/, "");
      if (path === "/auth/csrf") return jsonResponse({ csrf_token: "csrf" });
      if (path === "/auth/me") return jsonResponse(currentUser);
      if (path === "/dashboard") return jsonResponse({ detail: "Dashboard temporarily unavailable." }, 503);
      return jsonResponse({}, 404);
    });
    window.history.replaceState({}, "", "/");
    render(<App />);
    expect((await screen.findByRole("alert")).textContent).toContain("Dashboard temporarily unavailable.");
  });
});
