import { describe, expect, it } from "vitest";
import { dueLabel, embedUrl, lessonProblem, minutesLabel, percent, quizProblem, sizeLabel, stepLabel, swapped } from "./lms";

describe("dueLabel", () => {
  const now = new Date("2026-12-12T10:00:00Z");
  it("describes the days left or past", () => {
    expect(dueLabel("2026-12-15T10:00:00Z", now)).toBe("Due in 3 days");
    expect(dueLabel("2026-12-13T10:00:00Z", now)).toBe("Due tomorrow");
    expect(dueLabel("2026-12-12T12:00:00Z", now)).toBe("Due today");
    expect(dueLabel("2026-12-09T10:00:00Z", now)).toBe("3 days overdue");
    expect(dueLabel(null, now)).toBeNull();
  });
});

describe("labels", () => {
  it("formats minutes and sizes", () => {
    expect(minutesLabel(20)).toBe("20 min");
    expect(minutesLabel(90)).toBe("1 h 30 min");
    expect(minutesLabel(120)).toBe("2 h");
    expect(sizeLabel(900)).toBe("900 B");
    expect(sizeLabel(2048)).toBe("2 KB");
    expect(sizeLabel(3 * 1024 * 1024)).toBe("3.0 MB");
  });
  it("names a step by its standard", () => {
    expect(stepLabel({ kind: "lesson", package: null })).toBe("Lesson");
    expect(stepLabel({ kind: "package", package: { id: "p", standard: "scorm2004", title: "", files: 1, size_bytes: 1 } })).toBe("SCORM 2004");
  });
  it("never divides by zero", () => {
    expect(percent(1, 0)).toBe(0);
    expect(percent(1, 3)).toBe(33);
  });
});

describe("quizProblem", () => {
  const q = (over = {}) => ({
    id: "q1",
    prompt: "Which?",
    options: [
      { id: "a", text: "One" },
      { id: "b", text: "Two" },
    ],
    correct: ["a"],
    ...over,
  });
  it("accepts a complete quiz", () => expect(quizProblem([q()])).toBeNull());
  it("explains what is missing", () => {
    expect(quizProblem([])).toMatch(/at least one question/);
    expect(quizProblem([q({ prompt: " " })])).toMatch(/Question 1 needs a prompt/);
    expect(quizProblem([q({ options: [{ id: "a", text: "Only" }] })])).toMatch(/at least two answers/);
    expect(quizProblem([q({ correct: [] })])).toMatch(/right answer for question 1/);
    expect(quizProblem([q(), q({ correct: ["zzz"] })])).toMatch(/question 2/);
  });
});

describe("lessonProblem", () => {
  it("needs some content", () => {
    expect(lessonProblem([{ type: "text", text: "  " }])).not.toBeNull();
    expect(lessonProblem([{ type: "list", items: ["", " "] }])).not.toBeNull();
    expect(lessonProblem([{ type: "text", text: "Hello" }])).toBeNull();
  });
});

describe("embedUrl", () => {
  it("embeds known video hosts and files, and leaves other links alone", () => {
    expect(embedUrl("https://youtu.be/abc123")?.src).toBe("https://www.youtube-nocookie.com/embed/abc123");
    expect(embedUrl("https://www.youtube.com/watch?v=xyz")?.src).toContain("/embed/xyz");
    expect(embedUrl("https://vimeo.com/12345")?.src).toBe("https://player.vimeo.com/video/12345");
    expect(embedUrl("https://example.org/clip.mp4")?.kind).toBe("video");
    expect(embedUrl("https://example.org/page")).toBeNull();
    expect(embedUrl("not a url")).toBeNull();
  });
});

describe("swapped", () => {
  it("swaps two entries without changing the original", () => {
    const a = [1, 2, 3];
    expect(swapped(a, 0, 1)).toEqual([2, 1, 3]);
    expect(a).toEqual([1, 2, 3]);
    expect(swapped(a, 0, 5)).toEqual([1, 2, 3]);
  });
});
