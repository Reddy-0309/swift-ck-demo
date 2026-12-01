import { describe, expect, it } from "vitest";
import { personName } from "../ui/kit";

describe("personName", () => {
  it("drops the role in brackets", () => {
    expect(personName("Asha Rao (Content author)")).toBe("Asha Rao");
  });
  it("keeps plain names and handles missing values", () => {
    expect(personName("Meera Nair")).toBe("Meera Nair");
    expect(personName(null)).toBe("—");
  });
});
