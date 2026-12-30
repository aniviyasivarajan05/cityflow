import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { useRequest } from "./use-request";

const REFRESH_MS = 60_000;
const request = vi.fn<() => Promise<number>>();
const hidden = vi.spyOn(document, "hidden", "get");

const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

function setHidden(value: boolean) {
  hidden.mockReturnValue(value);
  return act(async () => {
    document.dispatchEvent(new Event("visibilitychange"));
  });
}

beforeEach(() => {
  vi.useFakeTimers();
  hidden.mockReturnValue(false);
  request.mockReset().mockResolvedValue(1);
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

test("refreshes at the interval and keeps the last value meanwhile", async () => {
  const { result } = renderHook(() => useRequest(request, REFRESH_MS));
  expect(result.current.state).toEqual({ status: "loading" });
  await wait(0);
  expect(result.current.state).toEqual({ status: "success", data: 1, stale: false });

  let resolve: (value: number) => void = () => {};
  request.mockReturnValue(new Promise((done) => (resolve = done)));
  await wait(REFRESH_MS - 1);
  expect(request).toHaveBeenCalledTimes(1);
  await wait(1);
  expect(request).toHaveBeenCalledTimes(2);
  expect(result.current.state).toEqual({ status: "success", data: 1, stale: false });

  await act(async () => resolve(2));
  expect(result.current.state).toEqual({ status: "success", data: 2, stale: false });
});

test("marks the last value as stale when a refresh fails, then recovers", async () => {
  const { result } = renderHook(() => useRequest(request, REFRESH_MS));
  await wait(0);

  request.mockRejectedValueOnce(new Error("offline"));
  await wait(REFRESH_MS);
  expect(result.current.state).toEqual({ status: "success", data: 1, stale: true });

  await wait(REFRESH_MS);
  expect(result.current.state).toEqual({ status: "success", data: 1, stale: false });
});

test("pauses while hidden and refreshes when visible again", async () => {
  renderHook(() => useRequest(request, REFRESH_MS));
  await wait(0);

  await setHidden(true);
  await wait(10 * REFRESH_MS);
  expect(request).toHaveBeenCalledTimes(1);

  await setHidden(false);
  expect(request).toHaveBeenCalledTimes(2);
  await wait(REFRESH_MS);
  expect(request).toHaveBeenCalledTimes(3);
});

test("does not schedule a refresh when hidden during a request", async () => {
  let resolve: (value: number) => void = () => {};
  request.mockReturnValue(new Promise((done) => (resolve = done)));
  renderHook(() => useRequest(request, REFRESH_MS));

  await setHidden(true);
  await act(async () => resolve(1));
  await wait(10 * REFRESH_MS);
  expect(request).toHaveBeenCalledTimes(1);
});

test("loads once without an interval and stops after unmounting", async () => {
  renderHook(() => useRequest(request));
  await wait(10 * REFRESH_MS);
  expect(request).toHaveBeenCalledTimes(1);

  const { unmount } = renderHook(() => useRequest(request, REFRESH_MS));
  await wait(0);
  unmount();
  await wait(10 * REFRESH_MS);
  expect(request).toHaveBeenCalledTimes(2);
});
