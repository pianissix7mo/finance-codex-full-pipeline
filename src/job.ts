export type LayoutFamily = 'card_stack' | 'slideshow' | 'math_board';
export type LayoutVariant = 'long_stack' | 'full_screen';
export type MotionFamily = 'fish_reveal' | 'slow_zoom';
export type VisualThemeName = 'style1' | 'style2' | 'style3' | 'style4';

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
  startFrame: number;
  durationInFrames: number;
  blocks: InfoBlock[];
  layoutFamily: LayoutFamily;
  layoutVariant: LayoutVariant;
  motionFamily: MotionFamily;
};

export type VideoJob = {
  audio: string;
  visualTheme?: VisualThemeName;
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
