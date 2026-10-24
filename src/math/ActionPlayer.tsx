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
}> = ({item, active, revealFrame, mathData, fontSize = 42}) => {
  const frame = useCurrentFrame();
  const enter = active
    ? interpolate(frame, [revealFrame, revealFrame + 10], [0, 1], {
        easing: Easing.out(Easing.cubic),
        extrapolateLeft: 'clamp', extrapolateRight: 'clamp',
      })
    : 1;
  return <div style={{
    opacity: enter, transform: 'translateY(' + Math.round((1 - enter) * 12) + 'px)',
    minWidth: 0, width: '100%', position: 'relative',
    color: active ? '#f5fcff' : '#e3eefa',
    filter: active ? 'drop-shadow(0 0 10px rgba(77,167,255,0.20))' : 'none',
  }}>
    {item.kind === 'latex' && <LatexBlock latex={item.latex ?? ''} fontSize={fontSize + 2} />}
    {item.kind === 'text' && <TextBlock text={item.text ?? ''} fontSize={fontSize} />}
    {item.kind === 'svg' && <div style={{height: '100%', width: '100%', minHeight: 260}}>
      <SvgBoard data={mathData[item.data_ref ?? '']} />
    </div>}
  </div>;
};
