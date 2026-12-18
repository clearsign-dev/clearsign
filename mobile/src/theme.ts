import { useColorScheme } from 'react-native';

const light = {
  paper: '#EEF1F4',
  surface: '#FFFFFF',
  surfaceMuted: '#F4F6F7',
  ink: '#07101B',
  inkSoft: '#536068',
  inkFaint: '#52626C',
  line: '#D5DCE0',
  lineStrong: '#AEB8BF',
  accent: '#006C91',
  onAccent: '#FFFFFF',
  accentMuted: '#E3F1F4',
  critical: '#B6322C',
  criticalMuted: '#FFF0ED',
  warning: '#8A5A00',
  warningMuted: '#FFF5DC',
  clear: '#1D7248',
  clearMuted: '#EAF6EF',
  white: '#FFFFFF',
};

const dark: typeof light = {
  paper: '#06080B',
  surface: '#191D20',
  surfaceMuted: '#121619',
  ink: '#F5F8FC',
  inkSoft: '#B0B9BF',
  inkFaint: '#A3AFB9',
  line: '#2C3338',
  lineStrong: '#485159',
  accent: '#74DFFF',
  onAccent: '#07101B',
  accentMuted: '#14282E',
  critical: '#F2938C',
  criticalMuted: '#2B1512',
  warning: '#E0B562',
  warningMuted: '#2B2212',
  clear: '#78C997',
  clearMuted: '#12251A',
  white: '#FFFFFF',
};

export type Colors = typeof light;

export function useColors(): Colors {
  return useColorScheme() === 'dark' ? dark : light;
}
