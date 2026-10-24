import React from 'react';

export const TextBlock: React.FC<{text: string; fontSize?: number}> = ({text, fontSize = 38}) => (
  <div style={{
    whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', fontSize, lineHeight: 1.38,
    fontWeight: 500, fontFamily: '"Noto Sans SC", sans-serif',
    color: '#edf6ff', width: '100%',
  }}>{text}</div>
);
