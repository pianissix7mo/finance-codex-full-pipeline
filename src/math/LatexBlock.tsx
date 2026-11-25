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
  const ref = React.useRef<HTMLDivElement>(null);
  React.useLayoutEffect(() => {
    const node = ref.current;
    if (!node) return;
    node.style.fontSize = fontSize + 'px';
    const ink = node.querySelector('.katex-html');
    if (!ink || node.clientWidth <= 0) return;
    const range = document.createRange();
    range.selectNodeContents(ink);
    const width = range.getBoundingClientRect().width;
    if (width > node.clientWidth - 4) {
      const minimum = Math.min(fontSize, Math.max(28, fontSize * 0.72));
      const fitted = Math.max(minimum, Math.floor(fontSize * (node.clientWidth - 4) / width));
      node.style.fontSize = fitted + 'px';
    }
  }, [markup, fontSize]);
  return <div ref={ref} style={{fontSize, lineHeight: 1.25, width: '100%', overflow: 'visible'}}
    dangerouslySetInnerHTML={{__html: markup}} />;
};
