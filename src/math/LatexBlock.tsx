import React from 'react';
import katex from 'katex';
import 'katex/dist/katex.min.css';

export const LatexBlock: React.FC<{latex: string; fontSize?: number}> = ({latex, fontSize = 43}) => {
  // KaTeX parses on each rendered snapshot; no CDN or network request.
  // Fail closed: KaTeX must parse the authored expression. Never show raw
  // TeX or silently hide a malformed formula in a published math video.
  const markup = React.useMemo(() => katex.renderToString(latex, {
    displayMode: true, throwOnError: true, trust: false, strict: 'warn',
    maxExpand: 1000, output: 'html',
  }), [latex]);
  return <div style={{fontSize, lineHeight: 1.25, width: '100%', overflow: 'visible'}}
    dangerouslySetInnerHTML={{__html: markup}} />;
};
