import "@testing-library/jest-dom/vitest";

// jsdom has no ResizeObserver; charts need one to mount.
globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} };
// Radix Select calls these; jsdom lacks them.
Element.prototype.scrollIntoView ??= () => {};
Element.prototype.hasPointerCapture ??= () => false;
Element.prototype.releasePointerCapture ??= () => {};
