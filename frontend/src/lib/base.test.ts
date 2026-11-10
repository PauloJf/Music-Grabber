import { describe, expect, it } from "vitest";
import { BASE, withBase } from "./base";

describe("base path", () => {
  it("is the root when the server set no prefix", () => {
    expect(BASE).toBe("");
    expect(withBase("/api/status")).toBe("/api/status");
  });

  it("prefixes this app's own paths only", () => {
    expect(withBase("/api/status", "/grabber")).toBe("/grabber/api/status");
    expect(withBase("/queue", "/grabber")).toBe("/grabber/queue");
    expect(withBase("https://cdn.example/x.jpg", "/grabber")).toBe("https://cdn.example/x.jpg");
    expect(withBase("//cdn.example/x.jpg", "/grabber")).toBe("//cdn.example/x.jpg");
  });
});
