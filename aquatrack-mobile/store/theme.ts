import * as SecureStore from 'expo-secure-store';
import { create } from 'zustand';

type ThemeState = {
  darkMode: boolean;
  hydrated: boolean;
  hydrate: () => Promise<void>;
  setDarkMode: (darkMode: boolean) => Promise<void>;
};

const THEME_KEY = 'aquatrack.preference.dark-mode';

export const useThemeStore = create<ThemeState>((set) => ({
  darkMode: false,
  hydrated: false,
  hydrate: async () => {
    try {
      const savedTheme = await SecureStore.getItemAsync(THEME_KEY);
      set({ darkMode: savedTheme === 'true' });
    } catch (error) {
      console.warn('Could not load the saved appearance preference.', error);
    } finally {
      set({ hydrated: true });
    }
  },
  setDarkMode: async (darkMode) => {
    await SecureStore.setItemAsync(THEME_KEY, String(darkMode));
    set({ darkMode });
  },
}));
