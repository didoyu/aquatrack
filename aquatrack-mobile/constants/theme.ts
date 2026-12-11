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

export type AppColors = typeof lightColors;

export function useColors(): AppColors {
  const darkMode = useThemeStore((state) => state.darkMode);
  return darkMode ? darkColors : lightColors;
}