import { Badge } from "@uipath/apollo-wind";
import type { Status } from "./api";

const VARIANT = {
  passed: "success", failed: "error", "not verified": "warning", interrupted: "warning",
  running: "info", queued: "secondary", building: "info", done: "success", stopped: "error",
} as const;

export function StatusBadge({ status }: { status: Status | keyof typeof VARIANT }) {
  return <Badge variant={VARIANT[status] ?? "secondary"}>{status}</Badge>;
}
