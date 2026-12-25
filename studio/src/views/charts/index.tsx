import { lazy } from "react";
import { defineView } from "../../kit";

export default defineView({ id: "charts", title: "Charts", layer: "groups", kind: "open", order: 3, needs: ["charts.json"],
  when: (m, g) => m.entities.some((e) => e.id.startsWith("plot:") && (!e.group || e.group === (g?.key ?? ""))), component: lazy(() => import("./View")) });
