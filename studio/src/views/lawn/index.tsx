import { lazy } from "react";
import { defineView } from "../../kit";

export default defineView({ id: "lawn", kind: "robot", title: "Two hours", layer: "reducer", order: 1, needs: ["lawn.json", "replay.json"], component: lazy(() => import("./View")) });
