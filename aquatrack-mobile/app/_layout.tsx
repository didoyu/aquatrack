import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import * as SplashScreen from 'expo-splash-screen';
import { Stack } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, AppState, Text, View } from 'react-native';
import 'react-native-reanimated';

import { ConnectionScreen } from '@/components/ConnectionScreen';
import { checkConnection, connect, useConnection } from '@/store/connection';
import { AnimatedSplash } from '@/components/AnimatedSplash';
import { SnowfallOverlay } from '@/components/SnowfallOverlay';
import { ThemeTransitionOverlay } from '@/components/ThemeTransitionOverlay';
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
  const { status, editing, message } = useConnection();
  const [ready, setReady] = useState(false);
  useEffect(() => {
    if (!hydrated) return;
    const unsubscribe = useConnection.subscribe((next, previous) => {
      if (next.status !== 'connected' || next.editing) setReady(false);
      if (next.generation !== previous.generation) queryClient.clear();
      if (next.status === 'connected' && previous.status === 'disconnected')
        void queryClient.invalidateQueries();
    });
    void connect();
    const listener = AppState.addEventListener('change', state => {
      if (state === 'active') checkConnection();
    });
    const timer = setInterval(() => {
      if (AppState.currentState === 'active') checkConnection();
    }, 15000);
    return () => { unsubscribe(); listener.remove(); clearInterval(timer); };
  }, [hydrated]);
  const [introFinished, setIntroFinished] = useState(false);

  useEffect(() => { void hydrate(); }, [hydrate]);
  useEffect(() => { void hydrateTheme(); }, [hydrateTheme]);
  useEffect(() => {
    if (hydrated && themeHydrated) void SplashScreen.hideAsync();
  }, [hydrated, themeHydrated]);
  useEffect(() => {
    if (!introFinished || status !== 'connected' || editing) return;
    const timer = setTimeout(() => setReady(true), 650);
    return () => clearTimeout(timer);
  }, [introFinished, status, editing]);
  const finishIntro = useCallback(() => setIntroFinished(true), []);

  return (
    <QueryClientProvider client={queryClient}>
      <StatusBar style={darkMode ? 'light' : 'dark'} />
      {ready && status === 'connected' && !!message && (
        <Text accessibilityLiveRegion="polite" style={{ backgroundColor: colors.ocean, color: 'white', textAlign: 'center', padding: 8 }}>
          {message}
        </Text>
      )}
      {(!hydrated || !themeHydrated) ? (
        <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.canvas }}>
          <ActivityIndicator color={colors.ocean} size="large" />
        </View>
      ) : !introFinished ? (
        <AnimatedSplash onFinish={finishIntro} />
      ) : !ready || status !== 'connected' || editing ? (
        <ConnectionScreen />
      ) : (
        <Stack>
          <Stack.Screen name="index" options={{ headerShown: false }} />
          <Stack.Screen name="login" options={{ headerShown: false }} />
          <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
        </Stack>
      )}
      <SnowfallOverlay />
      <ThemeTransitionOverlay />
    </QueryClientProvider>
  );
}
