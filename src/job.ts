export type LayoutFamily = 'card_stack' | 'slideshow' | 'math_board' | 'math_board_v2';
export type LayoutVariant = 'long_stack' | 'full_screen';
export type MotionFamily = 'fish_reveal' | 'slow_zoom';
export type VisualThemeName = 'style1' | 'style2' | 'style3' | 'style4';


export type MathAction =
  | {type: 'add_text'; id: string; text: string}
  | {type: 'add_latex'; id: string; latex: string}
  | {type: 'add_svg'; id: string; data_ref: string; svg?: never}
  | {type: 'add_svg'; id: string; svg: string; data_ref?: never}
  | {type: 'highlight'; target_id: string}
  | {type: 'replace'; target_id: string; text?: string; latex?: string}
  | {type: 'new_page'};

export type MathBoardPage = {
  id: string;
  title: string;
};

export type InlineSvgNode = {tag: string; attrs: Record<string, string>; children: (InlineSvgNode | string)[]};

export type MathBoardItem = {
  id: string;
  kind: 'text' | 'latex' | 'svg';
  text?: string;
  latex?: string;
  data_ref?: string;
  svgTree?: InlineSvgNode;
};

export type MathBoardState = {
  page: number;
  title: string;
  left: MathBoardItem[];
  right: MathBoardItem[];
  activeIds: string[];
  revealFrame: number;
  // First beat of a new page: render content immediately, never fade from blank.
  pageEntry?: boolean;
  hasGraph: boolean;
  readingPrompt?: string;
  readingCountdownSeconds?: number;
  readingDurationSeconds?: number;
};

export type MathSvgElement = {
  type: 'line' | 'point' | 'circle' | 'rect' | 'polyline' | 'polygon' | 'path' | 'text';
  x?: number; y?: number; x1?: number; y1?: number; x2?: number; y2?: number;
  cx?: number; cy?: number; r?: number; width?: number; height?: number;
  points?: number[][];
  d?: string; text?: string; label?: string;
  stroke?: string; fill?: string; stroke_width?: number;
};
export type MathSvgData = {
  kind: 'svg_geometry';
  view_box?: [number, number, number, number];
  elements: MathSvgElement[];
};
export type MathBoardLayout = {title_height: number; left_ratio: number; right_ratio: number; hide_right_if_empty: true};
export type MathBeatTiming = {segment_id: string; page: number; actions: MathAction[]; startFrame: number; endFrame: number};
export type MathBoardV2Job = VideoJob & {
  mathMode: 'math_board_v2';
  mathLayout: MathBoardLayout;
  mathData: Record<string, MathSvgData>;
  mathBeats: MathBeatTiming[];
};

export type InfoBlock = {
  text: string;
  x: number;
  y: number;
  width: number;
  fontSize: number;
  height: number;
  enterFrame: number;
  textStartFrame: number;
  textEndFrame: number;
  spokenEndFrame: number;
  segmentId: string;
  emphasisTerms: string[];
  countUp: boolean;
};

export type Caption = {
  text: string;
  startFrame: number;
  endFrame: number;
};

export type Scene = {
  background: string;
  mediaType?: 'image' | 'video';
  videoFrames?: number;
  freezeImage?: string;
  mathLayers?: string[];
  mathRevealFrame?: number;
  mathBoard?: MathBoardState;
  startFrame: number;
  durationInFrames: number;
  blocks: InfoBlock[];
  layoutFamily: LayoutFamily;
  layoutVariant: LayoutVariant;
  motionFamily: MotionFamily;
};

export type VideoJob = {
  audio: string;
  captionOnly?: boolean;
  audioStartFrame?: number;
  visualTheme?: VisualThemeName;
  mathMode?: 'math_board_v2';
  mathLayout?: MathBoardLayout;
  mathData?: Record<string, MathSvgData>;
  mathBeats?: MathBeatTiming[];
  hook?: {file: string; durationInFrames: number};
  durationInFrames: number;
  scenes: Scene[];
  captions: Caption[];
};

// Studio defaults only. Production passes generated JSON with --props; no per-video source edits.
// Paths are relative to Remotion's public/ directory.
export const job: VideoJob = {
  audio: 'jobs/current/final-voice.m4a',
  durationInFrames: 300,
  scenes: [
    {
      background: 'jobs/current/scene-01.png',
      startFrame: 0,
      durationInFrames: 300,
      blocks: [],
      layoutFamily: 'card_stack',
      layoutVariant: 'long_stack',
      motionFamily: 'fish_reveal',
    },
  ],
  captions: [],
};
