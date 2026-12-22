import { render, screen } from "@testing-library/react";
import { Suspense } from "react";
import { expect, it } from "vitest";
import { lazyPage } from "./lazyPage";

it("shows the page once its code arrives", async () => {
  const Page = lazyPage(async () => ({ Thing: () => <p>here</p> }), (m) => m.Thing);
  render(<Suspense fallback={<p>loading</p>}><Page /></Suspense>);
  expect(screen.getByText("loading")).toBeTruthy();
  expect(await screen.findByText("here")).toBeTruthy();
});

it("offers a reload when the code can't be fetched, instead of a blank app", async () => {
  const Page = lazyPage(() => Promise.reject<{ default: () => null }>(new TypeError("Failed to fetch")), (m) => m.default);
  render(<Suspense fallback={null}><Page /></Suspense>);
  expect(await screen.findByRole("button", { name: "Reload" })).toBeTruthy();
});
