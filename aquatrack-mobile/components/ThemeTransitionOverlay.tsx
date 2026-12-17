import { useEffect } from 'react';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import { StyleSheet } from 'react-native';
import Animated, {
  Easing,
  useAnimatedStyle,
  useSharedValue,
  withSequence,
  withTiming,
} from 'react-native-reanimated';
import { useThemeStore } from '@/store/theme';

export function ThemeTransitionOverlay() {
  const transitionId = useThemeStore((state) => state.transitionId);
  const transitionKind = useThemeStore((state) => state.transitionKind);

  const backdropOpacity = useSharedValue(0);
  const badgeScale = useSharedValue(0.75);
  const badgeOpacity = useSharedValue(0);

  useEffect(() => {
    if (transitionId === 0 || !transitionKind) return;
    backdropOpacity.value = withSequence(
      withTiming(0.28, { duration: 130, easing: Easing.out(Easing.cubic) }),
      withTiming(0, { duration: 320, easing: Easing.inOut(Easing.cubic) }),
    );
    badgeOpacity.value = withSequence(
      withTiming(1, { duration: 120, easing: Easing.out(Easing.cubic) }),
      withTiming(1, { duration: 140 }),
      withTiming(0, { duration: 220, easing: Easing.in(Easing.cubic) }),
    );
    badgeScale.value = 0.72;
    badgeScale.value = withSequence(
      withTiming(1.06, { duration: 180, easing: Easing.out(Easing.back(1.8)) }),
      withTiming(0.92, { duration: 280, easing: Easing.in(Easing.cubic) }),
    );
  }, [transitionId, transitionKind, backdropOpacity, badgeOpacity, badgeScale]);

  const backdropStyle = useAnimatedStyle(() => ({
    opacity: backdropOpacity.value,
  }));

  const badgeStyle = useAnimatedStyle(() => ({
    opacity: badgeOpacity.value,
    transform: [{ scale: badgeScale.value }],
  }));

  if (!transitionKind) return null;

  const isDark = transitionKind === 'dark';
  const isChristmasOn = transitionKind === 'christmas-on';
  const backdropColor = isChristmasOn
    ? '#186a43'
    : isDark
      ? '#0a1419'
      : '#f3f9fa';
  const badgeBg = isChristmasOn
    ? '#b82934'
    : isDark
      ? '#16272f'
      : '#ffffff';
  const iconName = isChristmasOn
    ? 'pine-tree'
    : transitionKind === 'christmas-off'
      ? 'water-outline'
      : isDark
        ? 'weather-night'
        : 'white-balance-sunny';
  const iconColor = isChristmasOn
    ? '#ffffff'
    : isDark
      ? '#81d7e8'
      : '#d97706';

  return (
    <Animated.View pointerEvents="none" style={styles.root}>
      <Animated.View style={[styles.backdrop, { backgroundColor: backdropColor }, backdropStyle]} />
      <Animated.View style={[styles.badge, { backgroundColor: badgeBg }, badgeStyle]}>
        <MaterialCommunityIcons name={iconName} size={32} color={iconColor} />
      </Animated.View>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  root: {
    position: 'absolute',
    top: 0,
    right: 0,
    bottom: 0,
    left: 0,
    alignItems: 'center',
    justifyContent: 'center',
    zIndex: 60,
  },
  backdrop: {
    position: 'absolute',
    top: 0,
    right: 0,
    bottom: 0,
    left: 0,
  },
  badge: {
    width: 68,
    height: 68,
    borderRadius: 34,
    alignItems: 'center',
    justifyContent: 'center',
    elevation: 10,
    shadowColor: '#000000',
    shadowOffset: { width: 0, height: 6 },
    shadowOpacity: 0.25,
    shadowRadius: 12,
  },
});
