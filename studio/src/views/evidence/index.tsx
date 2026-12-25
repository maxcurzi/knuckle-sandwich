import { lazy } from "react";
import { defineView } from "../../kit";

export default defineView({ id: "evidence", title: "Evidence", layer: "groups", kind: "open", order: 4, needs: ["runs.json"],
  when: (m) => m.entities.some((e) => e.id.startsWith("run:")), component: lazy(() => import("./View")) });
