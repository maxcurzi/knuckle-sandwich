import { createElement, lazy } from "react";
import { defineView } from "../../kit";

/** The arm-and-payload layer: the same live joint as on Control, with the physics underneath instead of the loops. */
export default defineView({ id: "swing", title: "Live joint", layer: "load", order: 1, needs: ["plant.json"], component: lazy(() => import("../motion/View").then((m) => ({ default: () => createElement(m.default, { place: "world" }) }))) });
