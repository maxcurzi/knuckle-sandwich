/** Everything a view may use, from one place: import { Commentable, LinePlot, useArtifact } from "../../kit". See studio/VIEWS.md. */
// data
export { act, fileUrl, hasFile, notify, useArtifact, useDesign, useManifest, useMode, useStore, useStudy, useTalk, useThreads, startJob, READ_ONLY } from "./data/store";
export { api, ApiError } from "./data/api";
export { go, routeHref, useRoute } from "./data/route";
export { clock, delta, duration, hours, money, num, pct, plural, unitText, value, withUnit } from "./data/format";
export { plainly } from "./data/tidy";
export { achieved, counted, given, headline, metricInfo, metricValue, others, release, troubled } from "./data/metrics";
export { bands, KIND, layerById, layerOf, layersNamed, layersOf, LAYERS, type Kind, type Layer, type LayerId } from "./data/layers";
export { layerFacts, NOT_REAL_YET, type Fact } from "./data/facts";
export { useGroup, viewAt, type GroupHere } from "./data/group";
export type * from "./data/types";
export { beyond, CONFIDENCE_LABEL, isOver, REQUIREMENT_KEYS_LIST, sortChecks, STATUS_LABEL, statusText } from "./data/consts";
// robots: their own files, and the sums a slider may redo
export { useRobot, type Lawn, type LineKey, type Outing, type Plates, type Pull, type Pulls, type Replay, type Shopping } from "./data/robot/files";
export type { CrownRule, RobotData, RobotModel, Way } from "./data/robot/model";
export { cycle, CYCLE_S, Motion, screwed, STEPS, type MotionFile, type StepId, type Values } from "./data/robot/motion";
// pair engineering
export { entityIndex, hoverEntity, kindOf, nameOf, select, useEntity, useHovered, useKnockOn, useSelected, walk, type UseEntity } from "./pair/entity";
export { Commentable, TalkMark, useCommentable } from "./pair/Commentable";
export { ConfidenceMark, EntityLink, Explain, explain, limitText, Plain, RichText, room, roomText, StatusIcon, StatusMark } from "./pair/bits";
export { CheckLine, Inspector } from "./pair/Panel";
export { CheckMargins, LayerFails } from "./pair/CheckMargins";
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
// paper, lettering and the skin's cut-outs: see "Look" in studio/VIEWS.md
export { Plate, type PlateProps } from "./skins/Plate";
export { JointName, Word } from "./skins/Word";
export { calm, readToken, useLookKey } from "./skins/look";
export { LayerArt } from "./stage/LayerArt";
/** the whole screen for one thing to do, readable from a metre away */
export { Bench, thoughts, type BenchPage } from "./shell/Bench";
export { Jump } from "./shell/Jump";
// 3D
export { JointStage, Slider, type ExtraModel, type JointStageProps, type StageControl } from "./stage/JointStage";
export { JointScene, type PartNode, type Pick } from "./stage/JointScene";
export { readGlb } from "./stage/glb";
export { outputAngle, readKinematics } from "./stage/kinematics";
// plugging in
export { defineView, type ViewDef } from "./views/define";
