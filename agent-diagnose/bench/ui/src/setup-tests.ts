import "@testing-library/jest-dom/vitest";

// jsdom has no ResizeObserver; charts need one to mount.
globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} };
// Radix Select calls these; jsdom lacks them.
const stubs = { scrollIntoView: () => {}, hasPointerCapture: () => false, releasePointerCapture: () => {} };
for (const [name, value] of Object.entries(stubs)) {
  if (!(name in Element.prototype)) Object.defineProperty(Element.prototype, name, { value, configurable: true });
}
