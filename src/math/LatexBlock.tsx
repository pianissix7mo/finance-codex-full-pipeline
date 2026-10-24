import React from 'react';
import katex from 'katex';
import 'katex/dist/katex.min.css';

export const LatexBlock: React.FC<{latex: string; fontSize?: number}> = ({latex, fontSize = 43}) => {
  // KaTeX parses on each rendered snapshot; no CDN or network request.
  const markup = React.useMemo(() => {
    try {
      return katex.renderToString(latex, {
        displayMode: true, throwOnError: false, trust: false, strict: 'ignore',
        maxExpand: 1000, output: 'html',
      });
    } catch {
      return '';
    }
  }, [latex]);
  return markup
    ? <div style={{fontSize, lineHeight: 1.25, width: '100%', overflow: 'visible'}}
        dangerouslySetInnerHTML={{__html: markup}} />
    : <div style={{fontSize, color: '#f0f5ff'}}>{latex}</div>;
};
