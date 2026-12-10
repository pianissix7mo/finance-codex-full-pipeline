import React from 'react';
import {Easing, interpolate, useCurrentFrame} from 'remotion';
import type {MathBoardItem, MathSvgData} from '../job';
import {LatexBlock} from './LatexBlock';
import {SvgBoard} from './SvgBoard';
import {TextBlock} from './TextBlock';

export const ActionPlayer: React.FC<{
  item: MathBoardItem;
  active: boolean;
  revealFrame: number;
  mathData: Record<string, MathSvgData>;
  fontSize?: number;
  reading?: boolean;
  instant?: boolean;
}> = ({item, active, revealFrame, mathData, fontSize = 42, reading = false, instant = false}) => {
  const frame = useCurrentFrame();
  // A new board page must never start with an empty/near-black flash.
  const enter = active && !instant && item.kind !== 'svg'
    ? interpolate(frame, [revealFrame, revealFrame + 10], [0, 1], {
        easing: Easing.out(Easing.cubic),
        extrapolateLeft: 'clamp', extrapolateRight: 'clamp',
      })
    : 1;
  const diagram = item.kind === 'svg';
  const whyPrompt = item.kind === 'text' &&
    /^\s*(why\b|but why\b|how could\b|what if\b)/i.test(item.text ?? '');
  const focus = active && !reading && !diagram;
  return <div data-math-item={item.id} style={{
    opacity: enter,
    // Fade without translating ink outside the safe board at reveal boundaries.
    minWidth: 0, width: '100%', position: 'relative',
    height: diagram ? '100%' : undefined,
    boxSizing: 'border-box',
    padding: diagram || reading ? 0 : '8px 16px 9px 19px',
    borderLeft: focus ? '4px solid #8bdbf5' : diagram || reading
      ? '0 solid transparent' : '4px solid transparent',
    borderRadius: focus ? 11 : 0,
    background: focus
      ? 'linear-gradient(90deg, rgba(99,185,219,0.095), rgba(99,185,219,0.012) 82%)'
      : 'transparent',
    color: active ? '#f4faff' : '#dfebf8',
    boxShadow: focus ? 'inset 0 1px 0 rgba(164,223,242,0.055)' : 'none',
  }}>
    {whyPrompt && !reading && <div style={{
      fontSize: 17, letterSpacing: 2.2, fontWeight: 800,
      color: '#f5c979', marginBottom: 7,
    }}>WHY THIS APPROACH?</div>}
    {item.kind === 'latex' && <LatexBlock latex={item.latex ?? ''}
      fontSize={fontSize + (reading ? 4 : 2)} />}
    {item.kind === 'text' && <TextBlock text={item.text ?? ''} fontSize={fontSize} />}
    {diagram && <div style={{height: '100%', width: '100%', minHeight: 0, display: 'flex', alignItems: 'center', justifyContent: 'center'}}>
      <SvgBoard data={mathData[item.data_ref ?? '']} inline={item.svgTree} />
    </div>}
  </div>;
};
