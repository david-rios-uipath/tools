// Fails the test, rather than casting, when a value a test relies on is missing.
export function must<T>(value: T | null | undefined): T {
  if (value == null) throw new Error("Expected a value");
  return value;
}
