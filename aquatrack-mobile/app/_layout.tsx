import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import * as SplashScreen from 'expo-splash-screen';
import { Stack } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, View } from 'react-native';
import 'react-native-reanimated';

import { AnimatedSplash } from '@/components/AnimatedSplash';
import { useColors } from '@/constants/theme';
import { useSessionStore } from '@/store/session';
import { useThemeStore } from '@/store/theme';

export {
  // Catch any errors thrown by the Layout component.
  ErrorBoundary,
} from 'expo-router';

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 30_000, retry: 1 } },
});

void SplashScreen.preventAutoHideAsync();

export default function RootLayout() {
  const colors = useColors();
  const hydrate = useSessionStore((state) => state.hydrate);
  const hydrated = useSessionStore((state) => state.hydrated);
  const hydrateTheme = useThemeStore((state) => state.hydrate);
  const themeHydrated = useThemeStore((state) => state.hydrated);
  const darkMode = useThemeStore((state) => state.darkMode);
  const [introFinished, setIntroFinished] = useState(false);

  useEffect(() => { void hydrate(); }, [hydrate]);
  useEffect(() => { void hydrateTheme(); }, [hydrateTheme]);
  useEffect(() => {
    if (hydrated && themeHydrated) void SplashScreen.hideAsync();
  }, [hydrated, themeHydrated]);
  const finishIntro = useCallback(() => setIntroFinished(true), []);

  return (
    <QueryClientProvider client={queryClient}>
      <StatusBar style={darkMode ? 'light' : 'dark'} />
      {(!hydrated || !themeHydrated) ? (
        <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.canvas }}>
          <ActivityIndicator color={colors.ocean} size="large" />
        </View>
      ) : !introFinished ? (
        <AnimatedSplash onFinish={finishIntro} />
      ) : (
        <Stack>
          <Stack.Screen name="index" options={{ headerShown: false }} />
          <Stack.Screen name="login" options={{ headerShown: false }} />
          <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
        </Stack>
      )}
    </QueryClientProvider>
  );
}
