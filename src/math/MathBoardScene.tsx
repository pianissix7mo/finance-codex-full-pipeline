import React from 'react';
import {useCurrentFrame} from 'remotion';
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
  const frame = useCurrentFrame();
  const availableWidth = BOARD_W - X * 2;
  const graphVisible = board.hasGraph;
  const leftWidth = graphVisible
    ? availableWidth * layout.left_ratio
    : availableWidth * 0.92;
  const mainHeight = BOARD_H - FOOTER;
  const active = new Set(board.activeIds);
  // The manually authored new_page action remains the explicit way to avoid
  // excessively dense boards. Smaller typography accommodates longer pages.
  const reading = board.page === 0;
  const countdownSeconds = board.readingCountdownSeconds ?? 0;
  const countdownStart = (15 - countdownSeconds) * 30;
  const countdown = reading && countdownSeconds > 0
    && frame >= countdownStart && frame < 450
    ? countdownSeconds - Math.floor((frame - countdownStart) / 30) : null;
  const textSize = reading ? (board.left[0]?.text?.length ?? 0) > 470 ? 41 : 49
    : Math.max(28, 43 - Math.max(0, board.left.length - 7) * 1.7);
  const rowGap = Math.max(12, 24 - Math.max(0, board.left.length - 9) * 1.2);
  return <div style={{
    width: BOARD_W, height: BOARD_H, position: 'relative', overflow: 'hidden',
    background: 'linear-gradient(135deg, #101b2c 0%, #0b1423 56%, #0a1526 100%)',
    fontFamily: '"Noto Sans SC", sans-serif', color: '#f2f7ff',
  }}>
    {/* No fixed heading strip: both the question and the derivation use the full board. */}
    <div style={{
      display: 'flex', marginLeft: X, marginRight: X, height: mainHeight,
      paddingTop: 23, boxSizing: 'border-box',
    }}>
      <div style={{
        width: reading ? '100%' : leftWidth, flexShrink: 0, boxSizing: 'border-box',
        padding: reading ? '36px 60px 100px' : '12px 35px 10px 7px',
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
    {countdown !== null && <div style={{
      position: 'absolute', top: 52, right: 78,
      width: 132, height: 132, borderRadius: '50%',
      border: '3px solid rgba(123,190,240,0.82)',
      background: 'rgba(29,75,112,0.56)',
      display: 'flex', alignItems: 'center', justifyContent: 'center',
      fontSize: 83, fontWeight: 800, color: '#f2f9ff',
      boxShadow: '0 0 26px rgba(80,165,240,0.16)',
    }}>{countdown}</div>}
    <div style={{
      position: 'absolute', height: FOOTER, bottom: 0, width: '100%',
      borderTop: '1px solid rgba(120,168,208,0.13)',
      background: 'linear-gradient(to bottom, rgba(9,19,32,0.06), #071422)',
    }}/>
  </div>;
};
