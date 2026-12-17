import { useThemeStore } from '@/store/theme';

export const lightColors = {
  ocean: '#087da5',
  oceanDeep: '#075273',
  aqua: '#21b6be',
  aquaLight: '#e3f5f6',
  canvas: '#f3f9fa',
  surface: '#ffffff',
  surfaceAlt: '#f3f8f9',
  input: '#fbfefe',
  neutralLight: '#edf2f4',
  ink: '#153747',
  muted: '#68808a',
  line: '#d6e8ec',
  positive: '#18704e',
  positiveLight: '#e5f5ed',
  positiveBorder: '#cce8d8',
  warning: '#9b6200',
  warningLight: '#fff3d7',
  warningBorder: '#efdfb8',
  critical: '#b53435',
  criticalLight: '#fff0ed',
  criticalBorder: '#f0d0ca',
};

export const darkColors: typeof lightColors = {
  ocean: '#087da5',
  oceanDeep: '#81d7e8',
  aqua: '#45c2c8',
  aquaLight: '#183d43',
  canvas: '#0d1a20',
  surface: '#16272f',
  surfaceAlt: '#20343c',
  input: '#1b2e36',
  neutralLight: '#293d45',
  ink: '#e7f0f3',
  muted: '#a0b4bb',
  line: '#30464f',
  positive: '#78d8a7',
  positiveLight: '#1c3c30',
  positiveBorder: '#315f49',
  warning: '#f2c56b',
  warningLight: '#43371f',
  warningBorder: '#66552e',
  critical: '#ff8f88',
  criticalLight: '#452a2c',
  criticalBorder: '#6b3f42',
};

export const christmasLightColors: typeof lightColors = {
  ocean: '#186a43',
  oceanDeep: '#b82934',
  aqua: '#c8343f',
  aquaLight: '#fae9eb',
  canvas: '#faf6f3',
  surface: '#ffffff',
  surfaceAlt: '#f6f1ed',
  input: '#fffdfb',
  neutralLight: '#efe7e1',
  ink: '#1d3328',
  muted: '#6d7771',
  line: '#e3d8d1',
  positive: '#186a43',
  positiveLight: '#e5f4ec',
  positiveBorder: '#c5e4d2',
  warning: '#a16207',
  warningLight: '#fef3c7',
  warningBorder: '#f2d98b',
  critical: '#b82934',
  criticalLight: '#fdecee',
  criticalBorder: '#f1c7cb',
};

export const christmasDarkColors: typeof lightColors = {
  ocean: '#238254',
  oceanDeep: '#f28b92',
  aqua: '#e04f5a',
  aquaLight: '#3c1e22',
  canvas: '#0a1712',
  surface: '#13251e',
  surfaceAlt: '#1b3228',
  input: '#162b22',
  neutralLight: '#243c32',
  ink: '#edf4f0',
  muted: '#9eb5aa',
  line: '#2a4539',
  positive: '#7adba8',
  positiveLight: '#183829',
  positiveBorder: '#2b5e46',
  warning: '#f4c76b',
  warningLight: '#42351b',
  warningBorder: '#6b5528',
  critical: '#ff9096',
  criticalLight: '#452226',
  criticalBorder: '#6e343b',
};

export type AppColors = typeof lightColors;

export function useColors(): AppColors {
  const darkMode = useThemeStore((state) => state.darkMode);
  const christmasMode = useThemeStore((state) => state.christmasMode);
  if (christmasMode) return darkMode ? christmasDarkColors : christmasLightColors;
  return darkMode ? darkColors : lightColors;
}
