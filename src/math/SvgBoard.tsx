import React from 'react';
import type {MathSvgData, MathSvgElement, InlineSvgNode} from '../job';

const draw = (e: MathSvgElement, idx: number): React.ReactNode => {
  const stroke = e.stroke ?? '#79cdf2';
  const fill = e.fill ?? 'none';
  const strokeWidth = e.stroke_width ?? 3;
  const key = String(idx);
  switch (e.type) {
    case 'line':
      return <line key={key} x1={e.x1} y1={e.y1} x2={e.x2} y2={e.y2}
        stroke={stroke} strokeWidth={strokeWidth} />;
    case 'circle':
      return <circle key={key} cx={e.cx} cy={e.cy} r={e.r} stroke={stroke}
        strokeWidth={strokeWidth} fill={fill} />;
    case 'rect':
      return <rect key={key} x={e.x} y={e.y} width={e.width} height={e.height}
        stroke={stroke} strokeWidth={strokeWidth} fill={fill} />;
    case 'polyline':
    case 'polygon': {
      const points = (e.points ?? []).map((xy) => xy.join(',')).join(' ');
      return e.type === 'polygon'
        ? <polygon key={key} points={points} stroke={stroke} strokeWidth={strokeWidth} fill={fill}/>
        : <polyline key={key} points={points} stroke={stroke} strokeWidth={strokeWidth} fill={fill}/>;
    }
    case 'path':
      return <path key={key} d={e.d} stroke={stroke} strokeWidth={strokeWidth} fill={fill} />;
    case 'text':
      return <text key={key} x={e.x} y={e.y} fill={e.fill ?? '#eef7ff'} fontSize="28"
        fontFamily="'Noto Sans SC', sans-serif">{e.text}</text>;
    case 'point':
      return <g key={key}><circle cx={e.x} cy={e.y} r={7} fill={e.fill ?? '#ffca75'} />
        {e.label && <text x={(e.x ?? 0) + 14} y={(e.y ?? 0) - 12}
          fill="#f5faff" fontSize="27">{e.label}</text>}</g>;
    default:
      return null;
  }
};

// Python compiles the allowlisted SVG XML into inert nodes; no raw HTML injection.
const inlineNode = (node: InlineSvgNode, prefix: string, key: string, root = false): React.ReactNode => {
  const attrs = Object.fromEntries(Object.entries(node.attrs).map(([name, value]) => [
    name, name === 'id' ? prefix + value : value.replace(/^url\(#([^)]*)\)$/, (_, id: string) => 'url(#' + prefix + id + ')'),
  ]));
  return React.createElement(node.tag, {
    ...attrs, key,
    ...(root ? {width: '100%', height: '100%', preserveAspectRatio: 'xMidYMid meet',
      role: 'img', 'aria-label': 'Math diagram', style: {width: '100%', height: '100%', overflow: 'visible'}} : {}),
  }, ...node.children.map((child, i) => typeof child === 'string' ? child : inlineNode(child, prefix, key + '-' + i)));
};

export const SvgBoard: React.FC<{data?: MathSvgData; inline?: InlineSvgNode}> = ({data, inline}) => {
  const prefix = 'mathsvg-' + React.useId().replace(/[^a-zA-Z0-9_-]/g, '') + '-';
  if (inline) return <>{inlineNode(inline, prefix, 'inline', true)}</>;
  if (!data || data.kind !== 'svg_geometry') return null;
  return <svg viewBox={(data.view_box ?? [0, 0, 600, 650]).join(' ')}
    preserveAspectRatio="xMidYMid meet" role="img" aria-label="Math diagram"
    style={{width: '100%', height: '100%', overflow: 'visible'}}>
    {data.elements.map(draw)}
  </svg>;
};
