import React from 'react';
import type {MathBoardState, MathSvgData, MathBoardLayout} from '../job';
import {ActionPlayer} from './ActionPlayer';

const BOARD_W = 1920;
const BOARD_H = 1080;
const X = 60;
const FOOTER = 104;

export const MathBoardScene: React.FC<{
  board: MathBoardState;
  layout: MathBoardLayout;
  data: Record<string, MathSvgData>;
}> = ({board, layout, data}) => {
  const titleHeight = layout.title_height;
  const availableWidth = BOARD_W - X * 2;
  const graphVisible = board.hasGraph;
  const leftWidth = graphVisible
    ? availableWidth * layout.left_ratio
    : availableWidth * 0.92;
  const mainHeight = BOARD_H - titleHeight - FOOTER;
  const active = new Set(board.activeIds);
  // The manually authored new_page action remains the explicit way to avoid
  // excessively dense boards. Smaller typography accommodates longer pages.
  const reading = Boolean(board.readingPrompt);
  const textSize = reading ? (board.left[0]?.text?.length ?? 0) > 470 ? 41 : 49
    : Math.max(28, 43 - Math.max(0, board.left.length - 7) * 1.7);
  const rowGap = Math.max(12, 24 - Math.max(0, board.left.length - 9) * 1.2);
  return <div style={{
    width: BOARD_W, height: BOARD_H, position: 'relative', overflow: 'hidden',
    background: 'linear-gradient(135deg, #101b2c 0%, #0b1423 56%, #0a1526 100%)',
    fontFamily: '"Noto Sans SC", sans-serif', color: '#f2f7ff',
  }}>
    <div style={{
      height: titleHeight, boxSizing: 'border-box', padding: '17px 65px',
      display: 'flex', alignItems: 'center', justifyContent: 'center',
      background: 'linear-gradient(100deg, #122d4a 0%, #172c46 100%)',
      borderBottom: '2px solid rgba(124,183,233,0.34)',
      textAlign: 'center', fontSize: board.title.length > 95 ? 33 : 41,
      lineHeight: 1.20, fontWeight: 700, whiteSpace: 'pre-wrap',
      overflowWrap: 'anywhere',
    }}>{board.title}</div>
    <div style={{
      display: 'flex', marginLeft: X, marginRight: X, height: mainHeight,
      paddingTop: 23, boxSizing: 'border-box',
    }}>
      <div style={{
        width: leftWidth, flexShrink: 0, boxSizing: 'border-box',
        padding: '12px 35px 10px 7px',
        display: 'flex', flexDirection: 'column', gap: rowGap,
        justifyContent: reading ? 'center' : 'flex-start', overflow: 'hidden',
      }}>
        {board.left.map((item) => <ActionPlayer key={item.id} item={item}
          active={active.has(item.id)} revealFrame={board.revealFrame}
          mathData={data} fontSize={textSize} />)}
      </div>
      {graphVisible && <>
        <div style={{width: 2, marginTop: 10, marginBottom: 12, background: 'rgba(156,188,216,0.25)'}}/>
        <div style={{
          flex: 1, display: 'flex', flexDirection: 'column',
          padding: '22px 8px 15px 24px', gap: 16, minWidth: 0,
        }}>
          {board.right.map((item) => <div key={item.id} style={{
            flex: 1, minHeight: 0,
            border: '1px solid rgba(125,165,197,0.23)',
            background: 'rgba(6,21,37,0.37)',
            borderRadius: 16, padding: 22,
          }}>
            <ActionPlayer item={item} active={active.has(item.id)}
              revealFrame={board.revealFrame} mathData={data} />
          </div>)}
        </div>
      </>}
    </div>
    {reading && <div style={{
      position: 'absolute', bottom: 124, left: 80, right: 80,
      textAlign: 'center', color: '#a6c6e2', fontSize: 27, fontWeight: 600,
    }}>{board.readingPrompt}</div>}
    <div style={{
      position: 'absolute', height: FOOTER, bottom: 0, width: '100%',
      borderTop: '1px solid rgba(120,168,208,0.13)',
      background: 'linear-gradient(to bottom, rgba(9,19,32,0.06), #071422)',
    }}/>
  </div>;
};
