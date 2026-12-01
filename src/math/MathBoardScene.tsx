import React from 'react';
import {useCurrentFrame} from 'remotion';
import type {MathBoardState, MathSvgData, MathBoardLayout} from '../job';
import {ActionPlayer} from './ActionPlayer';

const W = 1920;
const H = 1080;
const MARGIN = 60;
// Math board has no burned-in subtitles. Leave a modest bottom visual margin
// rather than sacrificing 200px for a caption lane that is not rendered.
const MATH_CONTENT_BOTTOM_Y = 1000;
const FOOTER_H = H - MATH_CONTENT_BOTTOM_Y;
const INK = '#edf5ff';
const ACCENT = '#8bdbf5';

export const MathBoardScene: React.FC<{
  board: MathBoardState;
  layout: MathBoardLayout;
  data: Record<string, MathSvgData>;
}> = ({board, layout, data}) => {
  const frame = useCurrentFrame();
  const contentRef = React.useRef<HTMLDivElement>(null);
  const titleRef = React.useRef<HTMLDivElement>(null);
  const diagramRef = React.useRef<HTMLDivElement>(null);
  const reading = board.page === 0;
  const graphVisible = !reading && board.hasGraph;
  const titleHeight = Math.max(110, Math.min(260, layout.title_height || 150));
  // Every math block must fit above y=1000; the remaining 80px stays free.
  const mainHeight = MATH_CONTENT_BOTTOM_Y - titleHeight;
  const availableWidth = W - 2 * MARGIN;
  const leftWidth = graphVisible ? availableWidth * layout.left_ratio : availableWidth;
  const active = new Set(board.activeIds);
  // One focused diagram at a time: stacking tall SVG canvases caused clipped content.
  // Older diagrams remain visible during their earlier narration beats.
  const focusedDiagram = graphVisible ? board.right[board.right.length - 1] : undefined;
  const readingDurationSeconds = Math.max(1, board.readingDurationSeconds ?? 15);
  const readingFrames = readingDurationSeconds * 30;
  const countdownSeconds = board.readingCountdownSeconds ?? 0;
  const countdownStart = Math.max(0, (readingDurationSeconds - countdownSeconds) * 30);
  const countdown = reading && countdownSeconds > 0 &&
    frame >= countdownStart && frame < readingFrames
    ? countdownSeconds - Math.floor((frame - countdownStart) / 30) : null;
  const readingProgress = Math.max(0, Math.min(1, frame / readingFrames));
  const title = board.title || (reading ? 'Read the problem' : 'Mathematical reasoning');
  const titleFont = title.length > 95 ? 32 : title.length > 62 ? 39 : 47;
  const itemCount = board.left.length;
  const textSize = reading
    ? (board.left[0]?.text?.length ?? 0) > 470 ? 40 : 48
    : Math.max(28, 42 - Math.max(0, itemCount - 7) * 1.7);
  const rowGap = reading ? 26 : Math.max(9, 21 - Math.max(0, itemCount - 8) * 1.35);

  // The scrollWidth/scrollHeight of a clipped flex column can include anonymous
  // layout boxes and subpixel rounding even when all visible ink fits. This was
  // especially brittle for multi-frame Chromium rendering on Windows. Inspect
  // real painted element bounds instead; an oversized KaTeX expression still
  // fails, while invisible scroll bookkeeping does not reject valid pages.
  React.useLayoutEffect(() => {
    const element = contentRef.current;
    const header = titleRef.current;
    if (!element || !header) return;
    const tolerance = 2;
    const contentBox = element.getBoundingClientRect();
    const inkNodes = [
      ...Array.from(element.children),
      ...Array.from(element.querySelectorAll('.katex-html, .katex-html .base')),
    ];
    const over = {left: 0, right: 0, top: 0, bottom: 0};
    const offenders = new Set<string>();
    for (const inkNode of inkNodes) {
      const rect = inkNode.getBoundingClientRect();
      if (!rect.width && !rect.height) continue;
      if (Math.max(contentBox.left - rect.left, rect.right - contentBox.right,
          contentBox.top - rect.top, rect.bottom - contentBox.bottom) > tolerance) {
        offenders.add(inkNode.closest('[data-math-item]')?.getAttribute('data-math-item') ?? 'reading-header');
      }
      over.left = Math.max(over.left, contentBox.left - rect.left);
      over.right = Math.max(over.right, rect.right - contentBox.right);
      over.top = Math.max(over.top, contentBox.top - rect.top);
      over.bottom = Math.max(over.bottom, rect.bottom - contentBox.bottom);
    }
    if (Math.max(...Object.values(over)) > tolerance) {
      throw new Error(`MATH_BOARD_OVERFLOW: page ${board.page} exceeds safe y=${MATH_CONTENT_BOTTOM_Y} or the board width by ${JSON.stringify(over)} pixels; items=${[...offenders].join(',')}. Split the page or align the equation.`);
    }

    // A text Range measures the actual title ink, whereas scrollHeight on an
    // overflow:hidden title includes font-specific invisible line-box slack.
    const titleRange = document.createRange();
    titleRange.selectNodeContents(header);
    const titleInk = titleRange.getBoundingClientRect();
    const titleBox = header.getBoundingClientRect();
    // Title font glyphs can be 69px tall at fontSize 47 on Chromium even
    // though CSS line-height 1.16 creates only a 54.5px clip box. The title
    // uses line-height 1.6 above to contain real glyph ink. Keep measuring the
    // painted text (rather than relying on scrollHeight) at scene boundaries.
    if (titleInk.width > 0 && titleInk.height > 0 &&
        (titleInk.left < titleBox.left - tolerance ||
         titleInk.right > titleBox.right + tolerance ||
         titleInk.top < titleBox.top - tolerance ||
         titleInk.bottom > titleBox.bottom + tolerance)) {
      throw new Error(`MATH_TITLE_OVERFLOW: page ${board.page} title exceeds visible bounds (title=${titleInk.x.toFixed(1)},${titleInk.y.toFixed(1)},${titleInk.width.toFixed(1)},${titleInk.height.toFixed(1)}; box=${titleBox.x.toFixed(1)},${titleBox.y.toFixed(1)},${titleBox.width.toFixed(1)},${titleBox.height.toFixed(1)}).`);
    }

    const svg = diagramRef.current?.querySelector('svg[role="img"]');
    if (svg && typeof SVGSVGElement !== 'undefined' && svg instanceof SVGSVGElement) {
      const ink = svg.getBBox();
      const view = svg.viewBox.baseVal;
      if (ink.x < view.x - tolerance || ink.y < view.y - tolerance ||
          ink.x + ink.width > view.x + view.width + tolerance ||
          ink.y + ink.height > view.y + view.height + tolerance) {
        throw new Error(`MATH_SVG_OVERFLOW: page ${board.page} SVG ${focusedDiagram?.data_ref ?? ''} ink exceeds its viewBox. Expand the view_box or move labels.`);
      }
    }
  }, [board.page, board.left, board.right, board.title, graphVisible]);

  return <div className="hardmath-board" style={{
    width: W, height: H, position: 'relative', overflow: 'hidden',
    color: INK, fontFamily: '"Noto Sans SC", sans-serif',
    background: 'radial-gradient(ellipse 930px 710px at 92% 34%, rgba(33,85,116,0.24), transparent 76%), linear-gradient(130deg, #0b1524 0%, #101e2e 52%, #091420 100%)',
  }}>
    {/* KaTeX's default display margin is 1em above/below EVERY formula.
        Compact that whitespace, without reducing the mathematical font size,
        so worked equations fit without smaller fonts or unnecessary page changes. */}
    <style>{'.hardmath-board .katex-display { margin: 0.12em 0; }'}</style>

    {/* Deterministic, very faint graph-paper texture: visual only. */}
    <div aria-hidden="true" style={{
      position: 'absolute', inset: 0, pointerEvents: 'none',
      backgroundImage: 'linear-gradient(rgba(175,210,235,0.028) 1px, transparent 1px), linear-gradient(90deg, rgba(175,210,235,0.028) 1px, transparent 1px)',
      backgroundSize: '64px 64px',
      maskImage: 'linear-gradient(to right, transparent 4%, black 50%, black 95%)',
    }}/>

    {/* Use the authored title_height. Older Style 4 never drew board.title. */}
    <div style={{
      position: 'relative', height: titleHeight, boxSizing: 'border-box',
      padding: '19px 65px 18px', display: 'flex', flexDirection: 'column',
      justifyContent: 'center',
      background: 'linear-gradient(90deg, rgba(8,17,30,0.96), rgba(10,24,38,0.86))',
      borderBottom: '1px solid rgba(142,191,220,0.20)',
    }}>
      <div style={{display:'flex', alignItems:'center', gap:13, marginBottom:9}}>
        <div style={{height:6, width:29, borderRadius:4, background: ACCENT,
          boxShadow:'0 0 14px rgba(139,219,245,0.28)'}}/>
        <span style={{fontSize:17, fontWeight:800, letterSpacing:3.0,
          color: '#8ed1e8'}}>HARDMATHDECODED</span>
        <span style={{fontSize:16, letterSpacing:2, color: '#688aa4'}}>
          / {reading ? 'YOUR TURN' : 'THE REASONING'}
        </span>
        <div style={{flex:1}}/>
      </div>
      <div ref={titleRef} style={{
        fontSize: titleFont, fontWeight: 800, lineHeight: 1.6,
        color: '#f3f8ff', letterSpacing: -0.8, overflow: 'hidden',
        maxWidth: 1760,
      }}>{title}</div>
      {reading && <div style={{
        height: 3, position: 'absolute', bottom: 0, left: 0,
        width: (readingProgress * 100) + '%',
        background: 'linear-gradient(90deg, #78c4df, #bbebfb)',
      }}/>}
    </div>

    <div style={{
      position:'relative', display:'flex', marginLeft:MARGIN, marginRight:MARGIN,
      height: mainHeight, boxSizing:'border-box', paddingTop:reading ? 25 : 23,
      paddingBottom: 14,
    }}>
      <div ref={contentRef} style={{
        width: leftWidth, flexShrink:0, minWidth:0, boxSizing:'border-box',
        padding: reading ? '28px 82px 64px' : '9px 39px 7px 14px',
        display:'flex', flexDirection:'column', gap:rowGap,
        justifyContent: reading ? 'center' : 'flex-start',
        overflow:'hidden',
      }}>
        {reading && <div style={{
          fontSize:22, color:'#9bbad0', fontWeight:700, letterSpacing:2.4,
          textAlign:'center', marginBottom:15,
        }}>TRY THE PROBLEM BEFORE THE SOLUTION</div>}
        {board.left.map((item) => <ActionPlayer key={item.id} item={item}
          active={active.has(item.id)} revealFrame={board.revealFrame}
          mathData={data} fontSize={textSize} reading={reading}
          instant={board.pageEntry === true} />)}
      </div>

      {graphVisible && <>
        <div style={{
          width:1, marginTop:17, marginBottom:20,
          background:'linear-gradient(to bottom, transparent, rgba(131,193,220,0.32) 13%, rgba(131,193,220,0.25) 87%, transparent)',
        }}/>
        <div style={{
          flex:1, minWidth:0, display:'flex', flexDirection:'column',
          padding:'9px 8px 14px 26px', gap:14,
        }}>
          <div style={{
            color:'#8daec5', fontSize:19, fontWeight:700,
            letterSpacing:2.1, paddingLeft:8,
          }}>VISUAL EXPLANATION</div>
          {focusedDiagram && <div key={focusedDiagram.id} style={{
            flex:1, minHeight:0, position:'relative', overflow:'hidden',
            border:'1px solid rgba(133,190,220,0.28)',
            background:'linear-gradient(155deg, rgba(21,45,67,0.73), rgba(6,18,32,0.82))',
            borderRadius:18, padding:22,
            boxShadow:'0 12px 34px rgba(0,0,0,0.19), inset 0 1px 0 rgba(218,240,255,0.045)',
          }}>
            <div aria-hidden="true" style={{
              position:'absolute', inset:0, pointerEvents:'none',
              backgroundImage:'linear-gradient(rgba(130,188,218,0.055) 1px, transparent 1px), linear-gradient(90deg, rgba(130,188,218,0.055) 1px, transparent 1px)',
              backgroundSize:'38px 38px',
            }}/>
            <div ref={diagramRef} style={{height:'100%', position:'relative'}}>
              <ActionPlayer item={focusedDiagram} active={active.has(focusedDiagram.id)}
                revealFrame={board.revealFrame} mathData={data}
                instant={board.pageEntry === true} />
            </div>
          </div>}
        </div>
      </>}
    </div>

    {reading && <div style={{
      position:'absolute', bottom: 24, left:90, right:90,
      textAlign:'center', fontSize:25, color:'#a4c2d6',
      fontWeight:600,
    }}>{board.readingPrompt}</div>}
    {countdown !== null && <div style={{
      position:'absolute', right:87, top:titleHeight + 36,
      width:118, height:118, borderRadius:'50%',
      border:'2px solid rgba(151,216,243,0.85)',
      background:'linear-gradient(145deg, rgba(49,103,136,0.85), rgba(16,46,72,0.93))',
      display:'flex', alignItems:'center', justifyContent:'center',
      fontSize:74, fontWeight:800, color:'#f5fbff',
      boxShadow:'0 12px 44px rgba(0,0,0,0.21), 0 0 30px rgba(112,192,232,0.19)',
      fontVariantNumeric:'tabular-nums',
    }}>{countdown}</div>}

    {/* Small bottom design rail; no caption or math content belongs here. */}
    <div style={{
      position:'absolute', bottom:0, height:FOOTER_H, width:'100%',
      background:'linear-gradient(to bottom, rgba(7,15,25,0.11), rgba(5,13,23,0.91))',
      borderTop:'1px solid rgba(134,180,207,0.15)',
      pointerEvents:'none',
    }}>
      <div style={{position:'absolute', left:60, bottom:26,
        width:35, height:3, borderRadius:2, background:'#68aac6', opacity:0.7}}/>
    </div>
  </div>;
};
