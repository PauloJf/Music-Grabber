/** The rules of docs/ui.md that a machine can check. If one gets in the way, change the rule there first, then here. */
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const SRC = join(__dirname, "..");
const files = (readdirSync(SRC, { recursive: true }) as string[]).filter((f) => /\.tsx?$/.test(f) && !f.includes(".test.") && f !== "test-utils.tsx");
const bare = (s: string) => s.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$|\s\/\/ .*$/gm, "");
const code = files.map((f) => ({ f, s: bare(readFileSync(join(SRC, f), "utf8")) }));
const css = bare(readFileSync(join(__dirname, "design-system.css"), "utf8"));
const uses = (re: RegExp, except: string[] = []) => code.filter(({ f }) => !except.some((x) => f.endsWith(x)))
  .flatMap(({ f, s }) => s.split("\n").filter((l) => re.test(l)).map((l) => `${f}: ${l.trim().slice(0, 100)}`));

describe("the design system", () => {
  it("keeps colours in the tokens: only the Wrapped story has its own", () => {
    const own = css.split("}").filter((r) => /#[0-9a-f]{3,8}\b/i.test(r.split("{").pop()!) && !/:root|\.st\b|\.st-|\.story|mask-image/.test(r)).map((r) => r.trim().slice(0, 90));
    expect(own).toEqual([]);
    expect(uses(/["'`(\s:]#[0-9a-f]{3}([0-9a-f]{3})?\b["'`;)]/i, ["Me.tsx"])).toEqual([]);     // Me.tsx paints a photo's canvas
  });

  it("is written in sentence case, with no decoration standing in for structure", () => {
    expect(css).not.toMatch(/text-transform:\s*uppercase(?![^}]*\}\s*$)(?=[^}]*letter-spacing)/);
    expect(css.match(/text-transform:\s*uppercase/g) ?? []).toHaveLength(1);                    // the first letter of a language's name
    expect(uses(/·|→|←|✦|✨/)).toEqual([]);
  });

  it("says Download for getting music and play queue for what plays next, never just queue", () => {
    expect(uses(/>\s*(Queue|Queued|Inbox|Grab)\b|aria-label="(Queue|Inbox)|text: "Queued/)).toEqual([]);
  });

  it("styles through classes: the only fonts and shadows are the tokens'", () => {
    expect(uses(/fontFamily|boxShadow|textTransform|letterSpacing/)).toEqual([]);
    expect([...css.matchAll(/font-family:\s*([^;}]+)/g)].map((m) => m[1].trim()).filter((v) => !v.startsWith("var(") && v !== "inherit")).toEqual([]);
  });

  it("has a style for every class the markup names", () => {
    const defined = new Set([...css.matchAll(/\.([a-zA-Z][\w-]*)/g)].map((m) => m[1]));
    const named = new Set(code.flatMap(({ s }) => [...s.matchAll(/className="([^"]+)"/g)].flatMap((m) => m[1].split(/\s+/))));
    expect([...named].filter((c) => !defined.has(c)).sort()).toEqual([]);
  });
});
