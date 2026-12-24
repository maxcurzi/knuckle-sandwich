/** Something on the bench is dead, noisy or hot. Start from what you notice, end with the screwdriver. Opened from the stack on every screen. */
import { lazy } from "react";
import { defineView } from "../define";

export default defineView({ id: "broke", title: "What broke?", layer: null, lead: "Start from what you see, hear or smell. You get the likely faults, how to tell them apart, and the swap.", component: lazy(() => import("./View")) });
