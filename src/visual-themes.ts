/** Visual-only profiles. Input ZIP schema, card text and Fish timing are unchanged. */
export type VisualThemeName = 'finance' | 'tech' | 'psychology' | 'health';
export type EditorialPalette = {
  accent: string;
  tint: string;
  surface: string;
  edge: string;
  ink: string;
  secondaryInk: string;
};
export type EditorialTheme = {
  family: 'research' | 'wellness';
  fontWeight: number;
  cornerRadius: number;
  iconStyle: 'research-outline' | 'wellness-outline';
  cardContentHint: 'phenomenon-mechanism-evidence-takeaway' | 'observation-mechanism-evidence-action';
  palette: readonly EditorialPalette[];
};

/**
 * Finance and tech deliberately use the existing news renderer unchanged.
 * Editorial palettes use opaque paper-like surfaces, not translucent HUD panels.
 */
export const EDITORIAL_THEMES: Record<'psychology' | 'health', EditorialTheme> = {
  psychology: {
    family: 'research',
    fontWeight: 600,
    cornerRadius: 26,
    iconStyle: 'research-outline',
    cardContentHint: 'phenomenon-mechanism-evidence-takeaway',
    palette: [
      {accent:'#627A96',tint:'#E8EDF3',surface:'#F8F9FA',edge:'#C9D4DE',ink:'#25364A',secondaryInk:'#56708A'},
      {accent:'#86789C',tint:'#F0ECF5',surface:'#FAF8FC',edge:'#D8CDE3',ink:'#352E44',secondaryInk:'#74668B'},
      {accent:'#577D80',tint:'#E8F2F0',surface:'#F8FBFA',edge:'#CDDEDA',ink:'#263C3D',secondaryInk:'#507878'},
      {accent:'#AD8A65',tint:'#F5EEE6',surface:'#FCFAF6',edge:'#E3D8C9',ink:'#4B3B2D',secondaryInk:'#A18262'},
    ],
  },
  health: {
    family: 'wellness',
    fontWeight: 600,
    cornerRadius: 26,
    iconStyle: 'wellness-outline',
    cardContentHint: 'observation-mechanism-evidence-action',
    palette: [
      {accent:'#598A70',tint:'#E8F4EC',surface:'#F8FBF7',edge:'#C9DDCF',ink:'#263D32',secondaryInk:'#54806B'},
      {accent:'#B28D5E',tint:'#F6EFE3',surface:'#FFFBF5',edge:'#E5D8C2',ink:'#4B3928',secondaryInk:'#997950'},
      {accent:'#668FA1',tint:'#E8F2F6',surface:'#F7FAFC',edge:'#CDDEE6',ink:'#283C47',secondaryInk:'#63899A'},
      {accent:'#A77E81',tint:'#F7ECEC',surface:'#FDF9F8',edge:'#E5D3D4',ink:'#483236',secondaryInk:'#9D7477'},
    ],
  },
};

export const isEditorialTheme = (profile?: string): profile is 'psychology' | 'health' =>
  profile === 'psychology' || profile === 'health';
