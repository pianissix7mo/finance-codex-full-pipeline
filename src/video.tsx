import React from 'react';
import '@fontsource/noto-sans-sc/400.css';
import '@fontsource/noto-sans-sc/600.css';
import '@fontsource/noto-sans-sc/700.css';
import '@fontsource/noto-sans-sc/800.css';
import {
  AbsoluteFill,
  Audio,
  Easing,
  Img,
  OffthreadVideo,
  Sequence,
  interpolate,
  staticFile,
  useCurrentFrame,
} from 'remotion';
import type {InfoBlock, Scene, VideoJob, VisualThemeName} from './job';
import {STYLE_2_THEME} from './visual-themes';
import {MathBoardScene} from './math/MathBoardScene';

// Bundle the Chinese font with the Remotion app so fresh sandboxes do not
// depend on OS-installed CJK fonts or runtime web-font downloads.
const CJK_FONT_FAMILY = '"Noto Sans SC", sans-serif';

const weightedTextUnits = (text: string): number =>
  Array.from(text).reduce((sum, ch) => {
    if (/\s/.test(ch)) return sum + 0.35;
    if (/[\x00-\x7F]/.test(ch)) return sum + 0.58;
    return sum + 1;
  }, 0);

type PanelStyle = {
  accent: string;
  tint: string;
  border: string;
};

type CountSpec = {
  start: number;
  length: number;
  target: number;
  decimals: number;
  forcePlus: boolean;
};

const NUMBER_TOKEN = /[+-]?\d[\d,]*(?:\.\d+)?/g;
const RATIO_LINE = /^\s*[+-]?\d[\d,]*(?:\.\d+)?\s*\/\s*\d[\d,]*(?:\.\d+)?(?:\s*位)?\s*$/;

const countSpecForLine = (line: string): CountSpec | null => {
  const trimmed = line.trim();
  if (!trimmed || /^(?:19|20)\d{2}$/.test(trimmed) || /(?:19|20)\d{2}\s*年/.test(trimmed)) return null;

  const matches = Array.from(line.matchAll(NUMBER_TOKEN));
  if (!matches.length) return null;
  if (matches.length > 1 && !RATIO_LINE.test(trimmed)) return null;

  const remainder = trimmed
    .replace(NUMBER_TOKEN, '')
    .replace(/[%％+\-–—/：:·×xX倍bBpPsSkKmMtT万亿兆位\s]/g, '');
  if (matches.length === 1 && weightedTextUnits(remainder) > 3) return null;

  const first = matches[0];
  if (first.index == null) return null;
  const raw = first[0];
  const target = Number(raw.replace(/,/g, ''));
  if (!Number.isFinite(target)) return null;

  const decimalPart = raw.replace(/[+-]/g, '').split('.')[1] ?? '';
  return {
    start: first.index,
    length: raw.length,
    target,
    decimals: decimalPart.length,
    forcePlus: raw.startsWith('+'),
  };
};

const formatAnimatedNumber = (
  value: number,
  decimals: number,
  forcePlus: boolean,
): string => {
  const rounded = Math.abs(value).toFixed(decimals);
  const [integerPart, decimalPart] = rounded.split('.');
  const grouped = integerPart.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  const sign = value < 0 ? '-' : forcePlus ? '+' : '';
  return `${sign}${grouped}${decimalPart == null ? '' : `.${decimalPart}`}`;
};

const animatedMetricText = (line: string, localFrame: number): string => {
  const spec = countSpecForLine(line);
  if (!spec) return line;

  const progress = interpolate(localFrame, [3, 29], [0, 1], {
    easing: Easing.out(Easing.cubic),
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const replacement = formatAnimatedNumber(spec.target * progress, spec.decimals, spec.forcePlus);
  return `${line.slice(0, spec.start)}${replacement}${line.slice(spec.start + spec.length)}`;
};

// Display-only formatting: source card JSON and Fish narration remain unchanged.
const formatCardNumbers = (text: string, preserveStandaloneYear = true): string =>
  text.replace(
    /(?<![A-Za-z0-9_.,])([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)(?![A-Za-z0-9_]|,\d)/g,
    (value, _number, offset: number, original: string) => {
      if (!/^[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?$/.test(value)) return value;
      const digits = value.replace(/^[+-]/, '').split('.')[0].replace(/,/g, '');
      const trailingText = original.slice(offset + value.length);
      if (/^(?:19|20)\d{2}$/.test(digits) &&
          (/^(?:年|年度|财年|Q[1-4])/.test(trailingText) || (preserveStandaloneYear && original.trim() === value))) {
        return value;
      }
      const sign = /^[+-]/.test(value) ? value[0] : '';
      const decimal = value.includes('.') ? '.' + value.split('.')[1] : '';
      return sign + digits.replace(/\B(?=(\d{3})+(?!\d))/g, ',') + decimal;
    },
  );

const CARD_STACK_STYLES: PanelStyle[] = [
  {accent: '#f4c65f', tint: 'rgba(244,198,95,0.105)', border: 'rgba(145,181,211,0.25)'},
  {accent: '#ff6b73', tint: 'rgba(255,107,115,0.10)', border: 'rgba(145,181,211,0.25)'},
  {accent: '#83dcff', tint: 'rgba(131,220,255,0.10)', border: 'rgba(145,181,211,0.25)'},
  {accent: '#7be0a2', tint: 'rgba(123,224,162,0.095)', border: 'rgba(145,181,211,0.25)'},
];

type StyledRun = {
  text: string;
  kind: 'normal' | 'emphasis' | 'number';
};

const CARD_NUMBER_TOKEN = /[+-]?\d[\d,]*(?:\.\d+)?(?:[%％]|bps|bp|万|亿|兆|倍|财年|年|美元|人民币|元)?/gi;

const styledRunsForLine = (line: string, emphasisTerms: string[]): StyledRun[] => {
  const numberRanges = Array.from(line.matchAll(CARD_NUMBER_TOKEN))
    .filter((match) => match.index != null)
    .map((match) => ({start: match.index as number, end: (match.index as number) + match[0].length}));
  const emphasisRanges: Array<{start: number; end: number}> = [];
  for (const term of emphasisTerms) {
    if (!term) continue;
    let from = 0;
    while (from < line.length) {
      const at = line.indexOf(term, from);
      if (at < 0) break;
      emphasisRanges.push({start: at, end: at + term.length});
      from = at + term.length;
    }
  }
  const kindAt = (index: number): StyledRun['kind'] => {
    if (numberRanges.some((range) => index >= range.start && index < range.end)) return 'number';
    if (emphasisRanges.some((range) => index >= range.start && index < range.end)) return 'emphasis';
    return 'normal';
  };
  const runs: StyledRun[] = [];
  for (let i = 0; i < line.length; i += 1) {
    const kind = kindAt(i);
    const last = runs[runs.length - 1];
    if (last?.kind === kind) last.text += line[i];
    else runs.push({text: line[i], kind});
  }
  return runs;
};

const styledLineUnits = (line: string, emphasisTerms: string[]): number =>
  styledRunsForLine(line, emphasisTerms).reduce((sum, run) => {
    const multiplier = run.kind === 'number' ? 1.28 : run.kind === 'emphasis' ? 1.18 : 1;
    return sum + weightedTextUnits(run.text) * multiplier;
  }, 0);

const fittedCardFontSize = (
  lines: string[],
  requested: number,
  width: number,
  height: number,
  emphasisTerms: string[],
): number => {
  let base = Math.max(24, requested);
  while (base >= 24) {
    const paddingX = Math.max(36, Math.round(base * 0.46));
    const paddingY = Math.max(22, Math.round(base * 0.32));
    const contentWidth = Math.max(1, width - paddingX * 2);
    const contentHeight = Math.max(1, height - paddingY * 2);
    const maxWidth = Math.max(...lines.map((line) => styledLineUnits(line, emphasisTerms) * base * 1.02));
    const lineHeight = base * 1.44;
    const neededHeight = lines.length * lineHeight + Math.max(0, lines.length - 1) * Math.max(6, base * 0.10);
    if (maxWidth <= contentWidth && neededHeight <= contentHeight) return base;
    base -= 2;
  }
  return 24;
};

const clampProgress = (frame: number, start: number, end: number): number =>
  interpolate(frame, [start, end], [0, 1], {
    easing: Easing.out(Easing.cubic),
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

const CardStackBlock: React.FC<{block: InfoBlock; index: number; theme: VisualThemeName}> = ({block, index, theme}) => {
  const frame = useCurrentFrame();
  const textStart = block.textStartFrame;
  const textEnd = Math.max(textStart + 1, block.textEndFrame);
  const enterProgress = clampProgress(frame, block.enterFrame, block.enterFrame + 10);
  const translateX = interpolate(enterProgress, [0, 1], [-120, 0], {
    easing: Easing.out(Easing.cubic),
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const revealProgress = interpolate(frame, [textStart, textEnd], [0, 1], {
    easing: Easing.out(Easing.cubic),
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const revealRight = Math.max(0, (1 - revealProgress) * 100);
  const textOpacity = interpolate(revealProgress, [0, 0.16, 1], [0, 1, 1], {
    easing: Easing.out(Easing.cubic),
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  // Follow the Fish beat; cached older jobs without timing stay visually unchanged.
  const spokenEndFrame = Number.isFinite(block.spokenEndFrame) ? block.spokenEndFrame : textStart - 1;
  const focusDuration = spokenEndFrame - textStart + 1;
  const focusFadeFrames = Math.min(5, Math.max(1, Math.floor(focusDuration / 3)));
  const focus = focusDuration <= 1 ? 0 : Math.min(
    clampProgress(frame, textStart, textStart + focusFadeFrames),
    1 - clampProgress(frame, spokenEndFrame - focusFadeFrames + 1, spokenEndFrame + 1),
  );
  const paper = theme === 'style2'
    ? STYLE_2_THEME.palette[index % STYLE_2_THEME.palette.length]
    : null;
  const panel = CARD_STACK_STYLES[index % CARD_STACK_STYLES.length];
  // Style 1 only: a dim, wide light pool makes a gentle elliptical sweep
  // well inside the card. Keeping its center away from the clipped top/bottom
  // edges prevents the bright horizontal stripe seen in actual renders.
  // Style 2 retains its unchanged still paper border.
  const glowAngle = (Math.max(0, frame - textStart) / (30 * 10)) * Math.PI * 2 - Math.PI / 2;
  const glowX = 50 + 34 * Math.cos(glowAngle);
  const glowY = 50 + 16 * Math.sin(glowAngle);
  const lines = block.text.split('\n').map((line) => formatCardNumbers(line.trim())).filter(Boolean);
  const visibleLines = lines.length ? lines : [formatCardNumbers(block.text)];
  const visibleEmphasisTerms = (block.emphasisTerms ?? []).map((term) => {
    const grouped = formatCardNumbers(term, false);
    return visibleLines.some((line) => line.includes(grouped)) ? grouped : formatCardNumbers(term);
  });
  const boxHeight = block.height;
  const baseFont = fittedCardFontSize(
    visibleLines,
    block.fontSize,
    block.width,
    boxHeight,
    visibleEmphasisTerms,
  );
  const paddingX = Math.max(36, Math.round(baseFont * 0.46));
  const paddingY = Math.max(22, Math.round(baseFont * 0.32));
  const totalChars = Math.max(1, visibleLines.reduce((sum, line) => sum + Array.from(line).length, 0));
  let globalOffset = 0;
  let countUpUsed = false;

  return (
    <div
      style={{
        position: 'absolute',
        left: block.x,
        top: block.y,
        width: block.width,
        height: boxHeight,
        boxSizing: 'border-box',
        padding: `${paddingY}px ${paddingX}px`,
        border: paper
          ? `1.5px solid ${focus > 0.08 ? paper.accent : paper.edge}`
          : `1.25px solid rgba(${Math.round(145 + 60 * focus)}, ${Math.round(181 + 42 * focus)}, ${Math.round(211 + 28 * focus)}, ${(0.25 + 0.49 * focus).toFixed(3)})`,
        borderRadius: paper ? STYLE_2_THEME.cornerRadius : 22,
        background: paper
          ? `linear-gradient(110deg, ${paper.tint} 0%, ${paper.surface} 38%, ${paper.surface} 100%)`
          // Deep blue-gray remains opaque over white Clean images so white labels stay readable.
          // The four accents still appear in the edge rail, key figures and subtle light wash.
          : `linear-gradient(112deg, rgba(32,53,72,0.97) 0%, rgba(18,37,56,0.98) 45%, rgba(7,19,35,0.99) 100%)`,
        boxShadow: paper
          ? `0 9px 24px rgba(33,39,44,0.12), inset 0 1px 0 rgba(255,255,255,0.94), 0 0 ${Math.round(13 * focus)}px ${paper.tint}`
          : `0 12px 30px rgba(0,0,0,0.30), inset 0 1px 0 rgba(255,255,255,${(0.028 + 0.16 * focus).toFixed(3)}), 0 0 ${Math.round(17 * focus)}px rgba(130,190,255,${(0.24 * focus).toFixed(3)})`,
        fontFamily: CJK_FONT_FAMILY,
        color: paper?.ink ?? 'white',
        textShadow: paper ? 'none' : '0 2px 10px rgba(0,0,0,0.58)',
        opacity: enterProgress,
        transform: `translateX(${translateX}px)`,
        fontVariantNumeric: 'tabular-nums',
        display: 'flex',
        flexDirection: 'column',
        justifyContent: 'center',
        alignItems: 'flex-start',
        overflow: 'hidden',
      }}
    >
      <div
        style={{
          position: 'absolute',
          left: -1.25,
          top: -1.25,
          bottom: -1.25,
          width: 8,
          borderRadius: paper ? '26px 0 0 26px' : '22px 0 0 22px',
          background: paper?.accent ?? panel.accent,
          filter: `brightness(${(1 + 0.42 * focus).toFixed(3)})`,
          boxShadow: paper ? 'none' : `0 0 12px ${panel.tint}, 0 0 ${Math.round(16 * focus)}px rgba(255,255,255,${(0.35 * focus).toFixed(3)})`,
        }}
      />
      {/* Style 1 only: a soft moving light wash, never a visible orbiting line. */}
      {!paper && <div
        aria-hidden="true"
        style={{
          position: 'absolute',
          inset: 0,
          zIndex: 0,
          pointerEvents: 'none',
          opacity: focus,
          mixBlendMode: 'screen',
          background: [
            `radial-gradient(ellipse 255px 115px at ${glowX.toFixed(2)}% ${glowY.toFixed(2)}%, ${panel.accent}1b 0%, ${panel.accent}0e 40%, transparent 100%)`,
            `radial-gradient(ellipse 330px 140px at ${glowX.toFixed(2)}% ${glowY.toFixed(2)}%, rgba(218,233,255,0.032) 0%, transparent 100%)`,
          ].join(', '),
        }}
      />}
      <div
        style={{
          width: '100%',
          position: 'relative',
          zIndex: 1,
          clipPath: `inset(0 ${revealRight}% 0 0)`,
          opacity: textOpacity,
          filter: `brightness(${(1 + (paper ? 0.09 : 0.08) * focus).toFixed(3)})`,
          textShadow: paper ? 'none' : `0 2px 10px rgba(0,0,0,0.58), 0 0 ${Math.round(5 * focus)}px rgba(255,255,255,${(0.12 * focus).toFixed(3)})`,
        }}
      >
      {visibleLines.map((line, lineIndex) => {
        const lineRuns = styledRunsForLine(line, visibleEmphasisTerms);
        let runOffset = globalOffset;
        const rendered = lineRuns.map((run, runIndex) => {
          const chars = Array.from(run.text);
          const startOffset = runOffset;
          runOffset += chars.length;
          const scale = run.kind === 'number' ? 1.28 : run.kind === 'emphasis' ? 1.18 : 1;
          const weight = run.kind === 'normal' ? 600 : (paper ? 700 : 800);
          const color = paper ? (run.kind === 'normal' ? paper.ink : paper.secondaryInk) : (run.kind === 'normal' ? 'rgba(250,252,255,0.98)' : panel.accent);
          if (block.countUp && run.kind === 'number' && !countUpUsed) {
            countUpUsed = true;
            const runStartProgress = startOffset / totalChars;
            const runEndProgress = Math.max(runStartProgress + 0.001, runOffset / totalChars);
            const countProgress = interpolate(revealProgress, [runStartProgress, runEndProgress], [0, 1], {
              easing: Easing.out(Easing.cubic),
              extrapolateLeft: 'clamp',
              extrapolateRight: 'clamp',
            });
            return (
              <span
                key={`${lineIndex}-${runIndex}-count`}
                style={{
                  opacity: 1,
                  fontSize: baseFont * scale,
                  fontWeight: weight,
                  color,
                  lineHeight: 1.08,
                }}
              >
                {animatedMetricText(run.text, countProgress * 29)}
              </span>
            );
          }
          return (
            <span
              key={`${lineIndex}-${runIndex}`}
              style={{
                display: 'inline-block',
                fontSize: baseFont * scale,
                fontWeight: weight,
                color,
                lineHeight: 1.08,
              }}
            >
              {run.text}
            </span>
          );
        });
        globalOffset = runOffset;
        return (
          <div
            key={`${lineIndex}-${line}`}
            style={{
              width: '100%',
              minHeight: baseFont * 1.36,
              marginTop: lineIndex === 0 ? 0 : Math.max(6, Math.round(baseFont * 0.10)),
              textAlign: 'left',
              whiteSpace: 'nowrap',
            }}
          >
            {rendered}
          </div>
        );
      })}
      </div>
    </div>
  );
};

const SceneVisual: React.FC<{scene: Scene; theme: VisualThemeName}> = ({scene, theme}) => {
  if (scene.layoutFamily !== 'card_stack' || scene.layoutVariant !== 'long_stack' || scene.motionFamily !== 'fish_reveal') {
    throw new Error('CARD_LAYOUT_FAMILY');
  }
  if (scene.blocks.length !== 4) throw new Error('CARD_COUNT');
  scene.blocks.forEach((block, index) => {
    if (block.x !== 60 || block.y !== [224, 392, 560, 728][index] || block.width !== 684 || block.height !== 148) {
      throw new Error('CARD_FIXED_GEOMETRY');
    }
  });
  return <>{scene.blocks.map((block, index) => <CardStackBlock key={index} block={block} index={index} theme={theme} />)}</>;
};

// Style 3: one entire-frame image or silent video, no four-card overlays.
// Video frames beyond the Fish segment are trimmed. A shorter video is
// followed by its separately decoded final frame rather than looping it.
const SlideshowVisual: React.FC<{scene: Scene}> = ({scene}) => {
  const frame = useCurrentFrame();
  if (scene.layoutFamily !== 'slideshow') throw new Error('SLIDESHOW_LAYOUT_FAMILY');
  if (scene.mediaType === 'video') {
    const playing = Math.min(scene.durationInFrames, Math.max(1, scene.videoFrames ?? 1));
    if (playing < scene.durationInFrames && !scene.freezeImage) {
      throw new Error('SLIDESHOW_FREEZE_MISSING');
    }
    return (
      <AbsoluteFill style={{backgroundColor:'#000'}}>
        <Sequence from={0} durationInFrames={playing}>
          <OffthreadVideo src={staticFile(scene.background)} muted
            style={{width:'100%',height:'100%',objectFit:'cover'}} />
        </Sequence>
        {playing < scene.durationInFrames && scene.freezeImage && <Sequence from={playing}
          durationInFrames={scene.durationInFrames - playing}>
          <Img src={staticFile(scene.freezeImage)}
            style={{width:'100%',height:'100%',objectFit:'cover'}} />
        </Sequence>}
      </AbsoluteFill>
    );
  }
  const progress = Math.max(0, Math.min(1, frame / Math.max(1, scene.durationInFrames - 1)));
  return <AbsoluteFill style={{backgroundColor:'#000', overflow:'hidden'}}>
    <Img src={staticFile(scene.background)} style={{
      width:'100%', height:'100%', objectFit:'cover',
      transform:`scale(${1 + 0.06 * progress})`,
      transformOrigin:'center center',
    }} />
  </AbsoluteFill>;
};

// Math images are deterministic transparent PNG overlays generated before the ZIP.
// Each Fish beat makes precisely one new layer visible; older layers remain on the board.
const MathBoardVisual: React.FC<{scene: Scene}> = ({scene}) => {
  const frame = useCurrentFrame();
  if (scene.layoutFamily !== 'math_board') throw new Error('MATH_LAYOUT_FAMILY');
  const layers = scene.mathLayers ?? [];
  if (!layers.length) throw new Error('MATH_LAYER_COUNT');
  const revealAt = scene.mathRevealFrame ?? 0;
  const opacity = interpolate(frame, [revealAt, revealAt + 10], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const imageStyle: React.CSSProperties = {
    width: '100%',
    height: '100%',
    objectFit: 'contain',
    position: 'absolute',
    inset: 0,
  };
  return (
    <AbsoluteFill style={{backgroundColor: '#101827', overflow: 'hidden'}}>
      <Img src={staticFile(scene.background)} style={imageStyle} />
      {layers.map((layer, index) => (
        <Img key={layer} src={staticFile(layer)} style={{
          ...imageStyle,
          opacity: index === layers.length - 1 ? opacity : 1,
        }} />
      ))}
    </AbsoluteFill>
  );
};

const CAPTION_MAX_CHARS = 40;
const CAPTION_BREAK = /[。！？!?；;，,、：:]/;

const splitCaption = (text: string, maxChars = CAPTION_MAX_CHARS): string[] => {
  let remaining = Array.from(text.trim());
  if (remaining.length <= maxChars) return [remaining.join('')];
  const chunks: string[] = [];
  while (remaining.length > maxChars) {
    let cut = maxChars;
    const preferredFloor = Math.max(1, Math.floor(maxChars * 0.55));
    for (let i = maxChars - 1; i >= preferredFloor - 1; i -= 1) {
      if (CAPTION_BREAK.test(remaining[i])) {
        cut = i + 1;
        break;
      }
    }
    if (cut === maxChars) {
      for (let i = maxChars - 1; i >= preferredFloor - 1; i -= 1) {
        if (/\s/.test(remaining[i])) {
          cut = i + 1;
          break;
        }
      }
    }
    const chunk = remaining.slice(0, cut).join('').trim();
    if (chunk) chunks.push(chunk);
    remaining = remaining.slice(cut);
    while (remaining.length && /\s/.test(remaining[0])) remaining = remaining.slice(1);
  }
  const tail = remaining.join('').trim();
  if (tail) chunks.push(tail);
  return chunks;
};

const captionChunkForFrame = (
  text: string,
  frame: number,
  startFrame: number,
  endFrame: number,
): string => {
  const chunks = splitCaption(text);
  if (chunks.length <= 1) return chunks[0] ?? '';
  const weights = chunks.map((chunk) => Math.max(1, Array.from(chunk).length));
  const total = weights.reduce((sum, value) => sum + value, 0);
  const duration = Math.max(1, endFrame - startFrame);
  const progress = Math.min(0.999999, Math.max(0, (frame - startFrame) / duration));
  const target = progress * total;
  let accumulated = 0;
  for (let i = 0; i < chunks.length; i += 1) {
    accumulated += weights[i];
    if (target < accumulated) return chunks[i];
  }
  return chunks[chunks.length - 1];
};

const CaptionLayer: React.FC<{captions: VideoJob['captions']}> = ({captions}) => {
  const frame = useCurrentFrame();
  const active = captions.find((c) => frame >= c.startFrame && frame < c.endFrame);
  if (!active) return null;
  const visibleText = captionChunkForFrame(active.text, frame, active.startFrame, active.endFrame);

  return (
    <div
      style={{
        position: 'absolute',
        left: 130,
        right: 130,
        bottom: 44,
        minHeight: 88,
        maxHeight: 116,
        overflow: 'hidden',
        display: 'flex',
        justifyContent: 'center',
        alignItems: 'center',
        textAlign: 'center',
        fontFamily: CJK_FONT_FAMILY,
        fontSize: 40,
        fontWeight: 600,
        lineHeight: 1.35,
        color: 'white',
        textShadow: '-2px -2px 2px #000, 2px -2px 2px #000, -2px 2px 2px #000, 2px 2px 2px #000',
      }}
    >
      {visibleText}
    </div>
  );
};

export const FinanceVideo: React.FC<VideoJob> = ({audio, audioStartFrame = 0, scenes, captions, hook, visualTheme = 'style3', mathMode, mathLayout, mathData, captionOnly = false}) => {
  // All Style 4 math videos are narration + authored board only: never burn in captions.
  const showCaptions = visualTheme !== 'style4';
  if (captionOnly) return <AbsoluteFill style={{backgroundColor: 'transparent'}}>{showCaptions && <CaptionLayer captions={captions} />}</AbsoluteFill>;
  return (
    <AbsoluteFill style={{backgroundColor: '#000'}}>
      {(audio || mathMode !== 'math_board_v2') && (audioStartFrame > 0
        ? <Sequence from={audioStartFrame}><Audio src={staticFile(audio)} /></Sequence>
        : <Audio src={staticFile(audio)} />)}
      {hook && <Sequence from={0} durationInFrames={hook.durationInFrames}>
        <AbsoluteFill><OffthreadVideo src={staticFile(hook.file)} muted style={{width:'100%',height:'100%',objectFit:'cover'}} /></AbsoluteFill>
      </Sequence>}
      {scenes.map((scene, index) => (
        <Sequence
          key={`${scene.background}-${index}`}
          from={scene.startFrame}
          durationInFrames={scene.durationInFrames}
        >
          <AbsoluteFill style={{backgroundColor: '#000'}}>
            {mathMode === 'math_board_v2' && visualTheme === 'style4' && scene.mathBoard && mathLayout
              ? <MathBoardScene board={scene.mathBoard} layout={mathLayout} data={mathData ?? {}} />
              : visualTheme === 'style3' ? <SlideshowVisual scene={scene} />
              : visualTheme === 'style4' ? <MathBoardVisual scene={scene} /> : <>
              <Img
                className="finance-clean-background"
                src={staticFile(scene.background)}
                style={{width: '100%', height: '100%', objectFit: 'contain'}}
              />
              <SceneVisual scene={scene} theme={visualTheme} />
            </>}
          </AbsoluteFill>
        </Sequence>
      ))}
      {showCaptions && <CaptionLayer captions={captions} />}
    </AbsoluteFill>
  );
};
