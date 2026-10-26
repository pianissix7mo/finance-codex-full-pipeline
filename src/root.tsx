import React from 'react';
import {Composition, useCurrentFrame} from 'remotion';
import {FinanceVideo} from './video';
import {job} from './job';
import type {VideoJob} from './job';

const BackgroundMotionFinanceVideo: React.FC<VideoJob> = (props) => {
  // Caption-only PNGs must retain alpha for FFmpeg compositing.
  if (props.captionOnly) return <FinanceVideo {...props} />;
  const frame = useCurrentFrame();
  const activeScene = props.scenes.find(
    (scene) => frame >= scene.startFrame && frame < scene.startFrame + scene.durationInFrames,
  );

  const sceneProgress = activeScene
    ? Math.min(
        1,
        Math.max(
          0,
          (frame - activeScene.startFrame) / Math.max(1, activeScene.durationInFrames - 1),
        ),
      )
    : 0;

  // Long-only background motion: each scene slowly pushes from 1.00x to 1.06x.
  const backgroundScale = 1 + sceneProgress * 0.06;

  return (
    <div
      className="finance-background-motion"
      style={{position: 'absolute', inset: 0, overflow: 'hidden', background: '#000'}}
    >
      <style>{`
        .finance-background-motion img.finance-clean-background {
          transform: scale(${backgroundScale});
          transform-origin: 50% 50%;
          will-change: transform;
        }
      `}</style>
      <FinanceVideo {...props} />
    </div>
  );
};

export const Root: React.FC = () => {
  return (
    <Composition
      id="FinanceVideo"
      component={BackgroundMotionFinanceVideo}
      durationInFrames={job.durationInFrames}
      fps={30}
      width={1920}
      height={1080}
      defaultProps={job}
      calculateMetadata={({props}: {props: VideoJob}) => ({durationInFrames: props.durationInFrames})}
    />
  );
};
