/** Everything a view may use, from one place: import { Commentable, LinePlot, useArtifact } from "../../kit". See studio/VIEWS.md. */
// data
export { act, fileUrl, hasFile, notify, useArtifact, useDesign, useManifest, useMode, useStore, useStudy, useThreads, startJob, READ_ONLY } from "./data/store";
export { api, ApiError } from "./data/api";
export { go, routeHref, useRoute } from "./data/route";
export { clock, delta, duration, num, pct, plural, unitText, value, withUnit } from "./data/format";
export { achieved, metricInfo, release } from "./data/metrics";
export { bands, layerById, layerOf, LAYERS, type Layer, type LayerId } from "./data/layers";
export type * from "./data/types";
export { CONFIDENCE_LABEL, REQUIREMENT_KEYS_LIST, sortChecks, STATUS_LABEL } from "./data/consts";
// pair engineering
export { entityIndex, hoverEntity, kindOf, nameOf, select, useEntity, useHovered, useKnockOn, useSelected, walk, type UseEntity } from "./pair/entity";
export { Commentable, TalkMark, useCommentable } from "./pair/Commentable";
export { ConfidenceMark, EntityLink, marginText, RichText, StatusIcon, StatusMark } from "./pair/bits";
export { CheckLine, Inspector } from "./pair/Panel";
export { Composer, NewThread, StudyView, ThreadView } from "./pair/Threads";
export { ChecksTable, MetricsTable } from "./pair/BeforeAfter";
export { KnockOnList, KnockOnMap, weakest } from "./pair/KnockOn";
// charts
export { DataTable, Figure, Pin, pinTo, seriesColor, SERIES, Tip, usePlotPins, useSize, linear, logScale, type TableData } from "./charts/core";
export { LineBody, LinePlot, type LinePlotProps, type LineSeries } from "./charts/LinePlot";
export { Scope, ScopeBuffer, type ScopeProps } from "./charts/Scope";
export { BodePair } from "./charts/BodePair";
export { paretoEdge, Scatter, type ScatterPoint } from "./charts/Scatter";
export { Bars, MarginBars, Radar, Share, type Bar, type MarginRow, type RadarAxis } from "./charts/Bars";
export { StudyPlot } from "./charts/StudyPlot";
// 3D
export { JointStage, Slider, type ExtraModel, type JointStageProps, type StageControl } from "./stage/JointStage";
export { JointScene, type PartNode, type Pick } from "./stage/JointScene";
export { outputAngle, readKinematics } from "./stage/kinematics";
// plugging in
export { defineView, type ViewDef } from "./views/define";
