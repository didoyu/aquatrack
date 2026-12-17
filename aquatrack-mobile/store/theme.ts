import * as SecureStore from 'expo-secure-store';
import { create } from 'zustand';

export type ThemeTransitionKind = 'dark' | 'light' | 'christmas-on' | 'christmas-off';

type ThemeState = {
  darkMode: boolean;
  christmasMode: boolean;
  hydrated: boolean;
  transitionId: number;
  transitionKind: ThemeTransitionKind | null;
  hydrate: () => Promise<void>;
  setDarkMode: (darkMode: boolean) => Promise<void>;
  setChristmasMode: (christmasMode: boolean) => Promise<void>;
};

const THEME_KEY = 'aquatrack.preference.dark-mode';
const CHRISTMAS_KEY = 'aquatrack.preference.christmas-mode';

export const useThemeStore = create<ThemeState>((set) => ({
  darkMode: false,
  christmasMode: false,
  hydrated: false,
  transitionId: 0,
  transitionKind: null,
  hydrate: async () => {
    try {
      const [savedTheme, savedChristmas] = await Promise.all([
        SecureStore.getItemAsync(THEME_KEY),
        SecureStore.getItemAsync(CHRISTMAS_KEY),
      ]);
      set({
        darkMode: savedTheme === 'true',
        christmasMode: savedChristmas === 'true',
      });
    } catch (error) {
      console.warn('Could not load the saved appearance preference.', error);
    } finally {
      set({ hydrated: true });
    }
  },
  setDarkMode: async (darkMode) => {
    set((state) => ({
      darkMode,
      transitionId: state.transitionId + 1,
      transitionKind: darkMode ? 'dark' : 'light',
    }));
    await SecureStore.setItemAsync(THEME_KEY, String(darkMode));
  },
  setChristmasMode: async (christmasMode) => {
    set((state) => ({
      christmasMode,
      transitionId: state.transitionId + 1,
      transitionKind: christmasMode ? 'christmas-on' : 'christmas-off',
    }));
    await SecureStore.setItemAsync(CHRISTMAS_KEY, String(christmasMode));
  },
}));
