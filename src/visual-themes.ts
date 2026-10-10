/** One renderer with two card skins; the V2 ZIP format is unchanged. */
export type CardPalette = {
  accent: string;
  tint: string;
  surface: string;
  edge: string;
  ink: string;
  secondaryInk: string;
};
export type CardTheme = {
  fontWeight: number;
  cornerRadius: number;
  palette: readonly CardPalette[];
};

/** Shared by BOTH psychology and food/fitness/health videos.
 * Style 1 remains the original Finance/Tech HUD renderer in video.tsx.
 * Style 2 changes only the appearance of Visual Cards; no paper screenshots,
 * narrations, new icons, motion families or prompt generation are added.
 */
export const STYLE_2_THEME: CardTheme = {
  fontWeight: 600,
  cornerRadius: 26,
  palette: [
    {accent:'#627A96',tint:'#E8EDF3',surface:'#F8F9FA',edge:'#C9D4DE',ink:'#25364A',secondaryInk:'#56708A'},
    {accent:'#598A70',tint:'#E8F4EC',surface:'#F8FBF7',edge:'#C9DDCF',ink:'#263D32',secondaryInk:'#54806B'},
    {accent:'#86789C',tint:'#F0ECF5',surface:'#FAF8FC',edge:'#D8CDE3',ink:'#352E44',secondaryInk:'#74668B'},
    {accent:'#B28D5E',tint:'#F6EFE3',surface:'#FFFBF5',edge:'#E5D8C2',ink:'#4B3928',secondaryInk:'#997950'},
  ],
};
